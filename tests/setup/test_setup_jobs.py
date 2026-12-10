"""resources/jobs.yml wiring: fixed names and parameters (contracts/api.md), task DAGs, environments, and every task's
arguments parse with its script's own argument parser."""
from __future__ import annotations

import importlib
import re
import shlex

import pytest
import yaml


@pytest.fixture(scope="module")
def jobs(root):
    with open(root / "resources" / "jobs.yml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)["resources"]["jobs"]


def deps(task) -> list[str]:
    return [d["task_key"] for d in task.get("depends_on") or []]


def test_job_keys_and_names(jobs):
    assert set(jobs) == {"erpinv_setup", "erpinv_daily"}
    assert jobs["erpinv_setup"]["name"] == "${var.app_name}-setup"
    assert jobs["erpinv_daily"]["name"] == "${var.app_name}-daily"
    for j in jobs.values():
        assert j["max_concurrent_runs"] == 1


def test_parameters_are_the_fixed_names(jobs):
    setup = {p["name"]: p["default"] for p in jobs["erpinv_setup"]["parameters"]}
    assert setup == {"history_start": "${var.history_start}", "history_end": "${var.history_end}"}
    daily = {p["name"]: p["default"] for p in jobs["erpinv_daily"]["parameters"]}
    assert daily == {"snapshot_date": "", "skip_landing": "false"}


def test_daily_schedule(jobs):
    s = jobs["erpinv_daily"]["schedule"]
    assert s == {"quartz_cron_expression": "0 0 6 * * ?", "timezone_id": "UTC",
                 "pause_status": "${var.daily_pause_status}"}


def test_setup_dag(jobs):
    t = {x["task_key"]: x for x in jobs["erpinv_setup"]["tasks"]}
    assert set(t) == {"init_reference", "land", "build_snapshot", "verify", "metric_view", "lakebase_setup"}
    assert deps(t["init_reference"]) == []
    assert deps(t["land"]) == ["init_reference"]
    assert deps(t["build_snapshot"]) == ["land"]
    assert deps(t["verify"]) == ["build_snapshot"]
    assert deps(t["metric_view"]) == ["verify"] and deps(t["lakebase_setup"]) == ["verify"]
    assert "history" in t["land"]["spark_python_task"]["parameters"]
    assert t["lakebase_setup"]["spark_python_task"]["parameters"][-1] == "install"


def test_daily_dag(jobs):
    t = {x["task_key"]: x for x in jobs["erpinv_daily"]["tasks"]}
    assert set(t) == {"check_landing", "land", "rules_sync", "build_snapshot", "lakebase_setup"}
    ct = t["check_landing"]["condition_task"]
    assert ct == {"op": "EQUAL_TO", "left": "{{job.parameters.skip_landing}}", "right": "false"}
    assert t["land"]["depends_on"] == [{"task_key": "check_landing", "outcome": "true"}]
    # if/else join: skip branch (check_landing outcome "false") or the landing branch
    assert t["rules_sync"]["depends_on"] == [{"task_key": "check_landing", "outcome": "false"}, {"task_key": "land"}]
    assert t["rules_sync"]["run_if"] == "AT_LEAST_ONE_SUCCESS"
    assert deps(t["build_snapshot"]) == ["rules_sync"]
    assert deps(t["lakebase_setup"]) == ["build_snapshot"]
    p = t["lakebase_setup"]["spark_python_task"]["parameters"]
    assert p[p.index("--mode") + 1] == "refresh"
    assert "daily" in t["land"]["spark_python_task"]["parameters"]


def test_environments(jobs):
    rest_tasks = {"metric_view", "lakebase_setup", "rules_sync"}
    for j in jobs.values():
        envs = {e["environment_key"]: e["spec"] for e in j["environments"]}
        assert set(envs) == {"spark", "rest"}
        assert all(e["environment_version"] == "5" for e in envs.values())
        assert not any("databricks-sdk" in d or "psycopg" in d for d in envs["spark"]["dependencies"])
        assert any(d.startswith("databricks-sdk>=0.81") for d in envs["rest"]["dependencies"])
        assert any(d.startswith("psycopg") for d in envs["rest"]["dependencies"])
        for t in j["tasks"]:
            if "spark_python_task" not in t:
                continue
            want = "rest" if t["task_key"] in rest_tasks else "spark"
            assert t["environment_key"] == want, t["task_key"]


def _resolve(arg: str) -> str:
    """Stand-in values for bundle variables / dynamic references so the arguments can be parsed."""
    arg = arg.replace("${workspace.file_path}", "/Workspace/x/files")
    arg = re.sub(r"\$\{var\.([a-z_]+)\}", lambda m: f"v_{m.group(1)}", arg)
    arg = re.sub(r"\$\{resources\.[^}]+\}", "123", arg)
    arg = arg.replace("{{job.parameters.history_start}}", "2026-09-11").replace("{{job.parameters.history_end}}", "2026-12-09")
    arg = arg.replace("{{job.parameters.snapshot_date}}", "").replace("{{job.start_time.iso_date}}", "2026-12-10")
    return arg.replace("{{job.run_id}}", "1").replace("{{job.id}}", "2")


def test_every_task_has_its_file_root_and_parsable_args(jobs, root, monkeypatch):
    for j in jobs.values():
        for t in j["tasks"]:
            if "spark_python_task" not in t:
                continue
            spt = t["spark_python_task"]
            rel = spt["python_file"].replace("../", "")
            assert (root / rel).is_file(), rel
            args = [_resolve(a) for a in spt["parameters"]]
            assert args[args.index("--root") + 1] == "/Workspace/x/files"
            mod = importlib.import_module("src.setup." + rel.rsplit("/", 1)[1][:-3])
            captured = {}

            def fake_parse(ap, argv=None, _c=captured):
                ns, unknown = ap.parse_known_args(argv)
                assert not unknown, f"{rel}: unknown args {unknown}"
                _c["ns"] = ns
                raise SystemExit(0)

            monkeypatch.setattr(mod.cm, "parse", fake_parse)
            with pytest.raises(SystemExit):
                mod.main(args)
            assert captured["ns"].catalog == "v_catalog", shlex.join(args)
