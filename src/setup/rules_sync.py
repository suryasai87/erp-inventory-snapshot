"""Daily task: governed nettable rules Lakebase → Unity Catalog (``rules_sync``, contract §5 step 2).

    python src/setup/rules_sync.py --catalog <catalog> --warehouse-id <id> --snapshot-date 2026-12-10 \
        [--profile DEFAULT] [--lakebase-project erp-inventory-snapshot --app-schema erpinv_app]

Reads, as the job identity, ``erpinv_app.rule_version`` (one row per approved version), ``erpinv_app.nettable_rule``
(the authoritative current rules) and the approved ``rule_change_request`` rows, and appends every version Lakebase
has but UC ``erp_inv_gold.ref_nettable_rule`` does not (history is never rewritten).

Semantics of ``effective_from`` for an appended version — "the next snapshot date to be built":
  * D = this daily run's snapshot date (job parameter, default the run's UTC date);
  * effective_from = max(D, latest effective_from already in UC); and when D is older than the latest snapshot
    already built (a back-fill of an old date) it is the latest built date instead — so a rebuild of an old date
    keeps the version it was built with (past snapshots are never re-stated), while a rebuild of the LATEST date
    (``skip_landing`` refresh from the app) applies the newly approved rules to that date.
  * Several versions approved since the last sync all get the same effective_from; the highest is in force.
    The latest version is written from ``nettable_rule`` (authoritative); an intermediate version is rebuilt from
    the previous version plus the change of the request that produced it (``resulting_rule_version``).
After the sync the latest UC version must equal Lakebase ``nettable_rule`` row for row (else the task fails:
rules changed in Lakebase without a version bump). A UC version unknown to Lakebase is reported, not removed.
"""
from __future__ import annotations

import os
import sys


def _root() -> str:
    for i, a in enumerate(sys.argv):
        if a == "--root" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--root="):
            return a.split("=", 1)[1]
    try:
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except NameError:  # pragma: no cover
        return os.getcwd()


if _root() not in sys.path:
    sys.path.insert(0, _root())

import datetime as dt  # noqa: E402
from typing import Any  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import WarehouseEngine  # noqa: E402

RuleKey = tuple[str, str, str]


def effective_from(run_date: dt.date, uc_max_effective: dt.date | None, latest_built: dt.date | None) -> dt.date:
    """The first snapshot date a newly synced version applies to (see module docstring)."""
    eff = run_date
    if uc_max_effective and uc_max_effective > eff:
        eff = uc_max_effective
    if latest_built and run_date < latest_built and latest_built > eff:
        eff = latest_built
    return eff


def plan_versions(lb_versions: dict[int, dict], lb_current: dict[RuleKey, dict], requests: dict[int, dict],
                  uc_rules: dict[int, dict[RuleKey, dict]]) -> list[tuple[int, dict[RuleKey, dict]]]:
    """[(version, full rule set)] for every Lakebase version missing in UC, ascending."""
    missing = sorted(v for v in lb_versions if v not in uc_rules)
    if not missing:
        return []
    latest = max(lb_versions)
    out = []
    known = {v: dict(r) for v, r in uc_rules.items()}
    for v in missing:
        if v == latest:
            rules = {k: dict(r) for k, r in lb_current.items()}
        else:
            prev = max((p for p in known if p < v), default=None)
            req = requests.get(v)
            if prev is None or req is None:
                raise RuntimeError(f"cannot rebuild intermediate rule version {v}: "
                                   f"{'no earlier version' if prev is None else 'no approved request produced it'}")
            rules = {k: dict(r) for k, r in known[prev].items()}
            key = (req["source_system"], req["holding_type"], req["stock_status"])
            rules[key] = {"is_nettable": bool(req["proposed_is_nettable"]), "rationale": req["reason"]}
        known[v] = rules
        out.append((v, rules))
    return out


def same_rules(a: dict[RuleKey, dict], b: dict[RuleKey, dict]) -> list[str]:
    keys = sorted(set(a) | set(b))
    return [f"{k}: {a.get(k, {}).get('is_nettable')} vs {b.get(k, {}).get('is_nettable')}" for k in keys
            if bool(a.get(k, {}).get("is_nettable")) != bool(b.get(k, {}).get("is_nettable")) or (k in a) != (k in b)]


def read_lakebase(conn, schema: str) -> tuple[dict[int, dict], dict[RuleKey, dict], dict[int, dict]]:
    s = '"' + schema.replace('"', '""') + '"'
    with conn.cursor() as cur:
        cur.execute(f"SELECT rule_version, approved_by, approved_at, request_id, summary FROM {s}.rule_version")
        versions = {int(r[0]): {"approved_by": r[1], "approved_at": r[2], "request_id": r[3], "summary": r[4]}
                    for r in cur.fetchall()}
        cur.execute(f"SELECT source_system, holding_type, stock_status, is_nettable, rationale, rule_version "
                    f"FROM {s}.nettable_rule")
        current = {(r[0], r[1], r[2]): {"is_nettable": bool(r[3]), "rationale": r[4], "rule_version": int(r[5])}
                   for r in cur.fetchall()}
        cur.execute(f"SELECT resulting_rule_version, source_system, holding_type, stock_status, proposed_is_nettable, "
                    f"reason FROM {s}.rule_change_request WHERE status = 'APPROVED' AND resulting_rule_version IS NOT NULL")
        requests = {int(r[0]): {"source_system": r[1], "holding_type": r[2], "stock_status": r[3],
                                "proposed_is_nettable": r[4], "reason": r[5]} for r in cur.fetchall()}
    return versions, current, requests


def read_uc(eng, catalog: str, gold: str) -> tuple[dict[int, dict[RuleKey, dict]], dt.date | None, dt.date | None]:
    rows = eng.execute(f"SELECT rule_version, source_system, holding_type, stock_status, is_nettable, rationale, "
                       f"effective_from FROM {ddl.fq(catalog, gold, 'ref_nettable_rule')}")
    rules: dict[int, dict[RuleKey, dict]] = {}
    max_eff = None
    for r in rows:
        rules.setdefault(int(r["rule_version"]), {})[(r["source_system"], r["holding_type"], r["stock_status"])] = {
            "is_nettable": bool(r["is_nettable"]), "rationale": r["rationale"]}
        e = r["effective_from"]
        e = e if isinstance(e, dt.date) else dt.date.fromisoformat(str(e))
        max_eff = e if max_eff is None or e > max_eff else max_eff
    built = eng.execute(f"SELECT max(snapshot_date) AS d FROM {ddl.fq(catalog, gold, 'fact_inventory_snapshot_daily')}")
    latest = built[0]["d"] if built else None
    if latest is not None and not isinstance(latest, dt.date):
        latest = dt.date.fromisoformat(str(latest))
    return rules, max_eff, latest


def insert_version(eng, catalog: str, gold: str, version: int, rules: dict[RuleKey, dict], meta: dict[str, Any],
                   eff: dt.date) -> None:
    approved_at = meta.get("approved_at")
    ts = approved_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if isinstance(approved_at, dt.datetime) \
        else str(approved_at)
    vals = ",\n".join(
        f"({version}, {cm.sql_lit(k[0])}, {cm.sql_lit(k[1])}, {cm.sql_lit(k[2])}, {cm.sql_lit(bool(r['is_nettable']))}, "
        f"{cm.sql_lit(r.get('rationale'))}, {cm.sql_lit(meta.get('approved_by'))}, TIMESTAMP'{ts}', DATE'{eff.isoformat()}')"
        for k, r in sorted(rules.items()))
    eng.execute(f"INSERT INTO {ddl.fq(catalog, gold, 'ref_nettable_rule')} (rule_version, source_system, holding_type, "
                f"stock_status, is_nettable, rationale, approved_by, approved_at, effective_from) VALUES\n{vals}")


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument("--run-date", default=None)
    args = cm.parse(ap, argv)
    if not args.warehouse_id:
        raise ValueError("--warehouse-id is required")
    run_date = cm.resolve_snapshot_date(args.snapshot_date, args.run_date)
    w = cm.workspace_client(args.profile)
    eng = WarehouseEngine(w, args.warehouse_id)
    conn = cm.pg_connect(w, args.lakebase_project)
    with conn:
        lb_versions, lb_current, requests = read_lakebase(conn, args.app_schema)
    if not lb_versions or not lb_current:
        raise RuntimeError(f"Lakebase {args.app_schema} has no governed rules — run the setup job (lakebase_setup)")
    uc_rules, uc_max_eff, latest_built = read_uc(eng, args.catalog, args.gold_schema)
    plan = plan_versions(lb_versions, lb_current, requests, uc_rules)
    eff = effective_from(run_date, uc_max_eff, latest_built)
    rows = []
    for v, rules in plan:
        insert_version(eng, args.catalog, args.gold_schema, v, rules, lb_versions[v], eff)
        rows.append([v, len(rules), sum(r["is_nettable"] for r in rules.values()), lb_versions[v]["approved_by"],
                     eff, "appended"])
    for v in sorted(uc_rules):
        rows.append([v, len(uc_rules[v]), sum(r["is_nettable"] for r in uc_rules[v].values()), "", "",
                     "in UC" + ("" if v in lb_versions else " (unknown to Lakebase)")])
    cm.print_table(["rule_version", "rules", "nettable", "approved_by", "effective_from", "result"],
                   sorted(rows, key=lambda r: (r[0], r[5])),
                   title=f"rules_sync for snapshot {run_date} (latest built {latest_built}, UC max effective "
                         f"{uc_max_eff})")
    final, _e, _l = read_uc(eng, args.catalog, args.gold_schema)
    top = max(final)
    drift = same_rules({k: v for k, v in lb_current.items()}, final[top])
    if top != max(lb_versions) or drift:
        raise RuntimeError(f"UC latest version {top} != Lakebase current rules (Lakebase version {max(lb_versions)}): "
                           + "; ".join(drift[:10]))
    cm.log("ok", f"UC ref_nettable_rule in sync with Lakebase: version {top} "
                 f"({'appended ' + ', '.join(str(v) for v, _r in plan) if plan else 'nothing new'})")


if __name__ == "__main__":
    main()
