"""Setup / daily task: Lakebase app schema, governed-rule seed, app SP identity + grants, synced serving tables.

    python src/setup/lakebase_setup.py --catalog <catalog> --warehouse-id <id> [--profile DEFAULT] \
        --lakebase-project erp-inventory-snapshot --app-name erp-inventory-snapshot [--mode install|refresh|status]

install (setup job), as the job identity (the deployer, owner of the Lakebase project):
  1. apply model/lakebase_app.sql with {schema} = erpinv_app (idempotent DDL);
  2. seed erpinv_app.nettable_rule + rule_version with UC ref_nettable_rule version 1 when both are empty;
  3. the app's service principal (``apps.get(app).service_principal_client_id``) gets a LAKEBASE_OAUTH_V1 identity
     role ``dbrx-apps-<client id>`` on branch production if it has none;
  4. every ``serve: true`` table of model/warehouse.yml is synced from erp_inv_gold into Postgres schema
     erp_inv_serving with the contract primary key — TRIGGERED (CDF) for the incrementally-changing tables
     (src/pipeline/ddl.TRIGGERED_SYNC), SNAPSHOT for tables rewritten on every build; existing tables get a full
     refresh; then poll until each is ONLINE (no FAIL), the update this run started COMPLETED and the synced
     source Delta version is >= the source's version when the sync was requested;
  5. Postgres grants to the app SP: USAGE + SELECT on erp_inv_serving, USAGE + SELECT/INSERT/UPDATE/DELETE on the
     erpinv_app tables, USAGE/SELECT/UPDATE on its sequences, ALTER DEFAULT PRIVILEGES for both schemas;
  6. Unity Catalog grants to the app SP: USE CATALOG; USE SCHEMA + SELECT on erp_inv_gold and erp_inv_serving;
  7. parity: Postgres row count = UC row count for every synced table; app_settings lakebase_endpoint_host.
refresh (daily job): step 4 with incremental TRIGGERED updates (SNAPSHOT tables re-snapshot) + step 7.
status: report only. Raises on any failure.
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
import re  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import WarehouseEngine  # noqa: E402

POLL_S = 15
SYNC_TIMEOUT_S = 50 * 60
SEED_ACTOR = "system (default nettable rules v1)"


# ----------------------------------------------------------------------------------------------- pure logic (tested)
def serve_tables(model: dict) -> list[tuple[str, list[str], str]]:
    """[(table, primary key, scheduling policy)] for every serve: true table, in contract order."""
    out = []
    for name, spec in model["tables"].items():
        if not spec.get("serve"):
            continue
        pk = list(spec.get("primary_key") or [])
        cols = {c["name"] for c in ddl.table_columns(model, name)}
        if not pk or any(k not in cols for k in pk):
            raise ValueError(f"{name}: serve: true needs a primary key made of its columns (got {pk})")
        out.append((name, pk, "TRIGGERED" if name in ddl.TRIGGERED_SYNC else "SNAPSHOT"))
    return out


def role_id_for(client_id: str) -> str:
    rid = f"dbrx-apps-{client_id}".lower()
    if not re.fullmatch(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?", rid):
        raise ValueError(f"role id {rid!r} does not match the Lakebase role id pattern")
    return rid


def render_app_sql(root: Path, schema: str) -> str:
    text = (Path(root) / "model" / "lakebase_app.sql").read_text(encoding="utf-8")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise ValueError(f"app schema {schema!r} is not a plain Postgres identifier")
    return text.replace("{schema}", schema)


def pg_grants(serving: str, app_schema: str, role: str) -> list[str]:
    s, a, r = _ident(serving), _ident(app_schema), _ident(role)
    return [
        f"GRANT USAGE ON SCHEMA {s} TO {r}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {s} TO {r}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT ON TABLES TO {r}",
        f"GRANT USAGE ON SCHEMA {a} TO {r}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {a} TO {r}",
        f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {a} TO {r}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {a} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {r}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {a} GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {r}",
    ]


def uc_grants(catalog: str, gold: str, serving: str, principal: str) -> list[str]:
    p = f"`{principal}`"
    return [f"GRANT USE CATALOG ON CATALOG {ddl.q(catalog)} TO {p}",
            f"GRANT USE SCHEMA, SELECT ON SCHEMA {ddl.q(catalog)}.{ddl.q(gold)} TO {p}",
            f"GRANT USE SCHEMA, SELECT ON SCHEMA {ddl.q(catalog)}.{ddl.q(serving)} TO {p}"]


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def parse_ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})(\.\d+)?(.*)$", s)
    if m:
        s = m.group(1) + (m.group(2) or "")[:7] + (m.group(3) or "")
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def sync_end(status: dict | None) -> str | None:
    return (((status or {}).get("last_sync") or {}).get("sync_end_time")) or None


def synced_version(status: dict | None) -> int | None:
    v = ((((status or {}).get("last_sync") or {}).get("delta_table_sync_info") or {}).get("delta_commit_version"))
    return None if v is None else int(v)


def assess(status: dict | None, target_version: int | None, update_state: str | None = None) -> tuple[str, str]:
    """('fresh' | 'waiting' | 'failed', reason) for one poll of a synced table.

    fresh  = state ONLINE (no FAIL) AND the source Delta version it last synced is >= ``target_version`` (the
             source table's version when the sync was requested) AND the pipeline update this run started (if any)
             COMPLETED. An incremental update over an unchanged table does not advance ``sync_end_time`` — the
             synced Delta version is the reliable gate. The idle state ..._ONLINE_NO_PENDING_UPDATE contains
             "PENDING", so "PENDING" is never a gate."""
    state = str((status or {}).get("detailed_state") or "")
    if "FAIL" in state.upper():
        return "failed", f"state {state}"
    if update_state in ("FAILED", "CANCELED"):
        return "failed", f"pipeline update {update_state}"
    ver = synced_version(status)
    if ver is None or (target_version is not None and ver < target_version):
        return "waiting", f"{state or 'NO_STATE'}: synced Delta version {ver} < source version {target_version}"
    if update_state not in (None, "COMPLETED"):
        return "waiting", f"pipeline update {update_state}"
    if "ONLINE" not in state.upper():
        return "waiting", f"synced version {ver} but state {state or 'NO_STATE'} is not ONLINE"
    return "fresh", f"{state} at source version {ver}, synced {sync_end(status)}"


# ----------------------------------------------------------------------------------------------- synced tables
def get_synced(w, sid: str) -> dict | None:
    try:
        return cm.retry(lambda: cm.api(w, "GET", f"/api/2.0/postgres/synced_tables/{sid}"), what=f"get {sid}",
                        retry_if=lambda e: cm.is_transient(e) and not cm.is_not_found(e))
    except Exception as exc:  # noqa: BLE001
        if cm.is_not_found(exc):
            return None
        raise


# Delta operations that change data. Maintenance commits (OPTIMIZE from auto-compaction, VACUUM, SET TBLPROPERTIES …)
# carry no data change and are never "synced", so the freshness target is the latest DATA commit.
DATA_OPERATIONS = ("WRITE", "MERGE", "DELETE", "UPDATE", "TRUNCATE", "STREAMING UPDATE", "COPY INTO", "RESTORE",
                   "CREATE TABLE", "REPLACE TABLE", "CREATE OR REPLACE TABLE", "CREATE TABLE AS SELECT",
                   "REPLACE TABLE AS SELECT", "CREATE OR REPLACE TABLE AS SELECT")


def source_version(eng, fq: str) -> int:
    """Latest data-changing Delta version of a source table."""
    ops = ", ".join(cm.sql_lit(o) for o in DATA_OPERATIONS)
    rows = eng.execute(f"SELECT max(version) AS v FROM (DESCRIBE HISTORY {fq}) WHERE operation IN ({ops})")
    return int(rows[0]["v"]) if rows and rows[0]["v"] is not None else 0


def pipeline_idle(w, pipeline_id: str, timeout_s: float = 30 * 60) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        p = cm.api(w, "GET", f"/api/2.0/pipelines/{pipeline_id}")
        latest = (p.get("latest_updates") or [{}])[0]
        if latest.get("state") in (None, "COMPLETED", "FAILED", "CANCELED") and p.get("state") != "RUNNING":
            return
        time.sleep(POLL_S)
    raise TimeoutError(f"pipeline {pipeline_id} still running after {timeout_s:.0f}s")


def start_update(w, pipeline_id: str, full_refresh: bool) -> str:
    """Start an update of the synced table's own pipeline; returns its update id."""
    for attempt in range(5):
        try:
            r = cm.api(w, "POST", f"/api/2.0/pipelines/{pipeline_id}/updates",
                       body={"full_refresh": full_refresh, "cause": "USER_ACTION"})
            return str(r.get("update_id") or "")
        except Exception as exc:  # noqa: BLE001
            text = str(exc).lower()
            if "active update" in text or "already" in text or "in progress" in text:
                cm.log("info", f"pipeline {pipeline_id} busy — waiting before starting the update")
                pipeline_idle(w, pipeline_id)
                continue
            if attempt < 4 and cm.is_transient(exc):
                time.sleep(5 * (attempt + 1))
                continue
            raise
    raise RuntimeError(f"could not start an update on pipeline {pipeline_id}")


def update_state(w, pipeline_id: str | None, update_id: str | None) -> str | None:
    if not pipeline_id or not update_id:
        return None
    r = cm.api(w, "GET", f"/api/2.0/pipelines/{pipeline_id}/updates/{update_id}")
    return ((r.get("update") or {}).get("state")) or None


def sync_one(w, eng, args, table: str, pk: list[str], policy: str, mode: str) -> dict[str, Any]:
    sid = f"{args.catalog}.{args.serving_schema}.{table}"
    row = {"table": table, "pk": ",".join(pk), "policy": policy, "action": "", "verdict": "", "reason": "",
           "sync_end": None, "state": "", "version": None}
    target = source_version(eng, ddl.fq(args.catalog, args.gold_schema, table))
    cur = get_synced(w, sid)
    pid = upd = None
    if mode == "status":
        st = (cur or {}).get("status") or {}
        verdict, reason = ("failed", "synced table does not exist") if cur is None else assess(st, target)
        row.update(action="none", verdict=verdict, reason=reason, sync_end=sync_end(st),
                   state=str(st.get("detailed_state") or ""), version=synced_version(st))
        return row
    if cur is None:
        body = {"spec": {"source_table_full_name": f"{args.catalog}.{args.gold_schema}.{table}",
                         "primary_key_columns": pk, "scheduling_policy": policy,
                         "branch": f"projects/{args.lakebase_project}/branches/{cm.BRANCH_ID}",
                         "postgres_database": cm.PG_DATABASE, "create_database_objects_if_missing": True}}
        cm.retry(lambda: cm.api(w, "POST", "/api/2.0/postgres/synced_tables", body=body,
                                query={"synced_table_id": sid}), what=f"create {sid}")
        row["action"] = f"created ({policy})"
    else:
        st = cur.get("status") or {}
        spec = cur.get("spec") or st
        have_pk = list(spec.get("primary_key_columns") or pk)
        if have_pk != pk:
            raise RuntimeError(f"{sid} exists with primary key {have_pk} but the contract says {pk} — delete the "
                               "synced table (and its Postgres table) and re-run")
        have = spec.get("scheduling_policy")
        if have and have != policy:
            raise RuntimeError(f"{sid} exists with scheduling policy {have}, expected {policy} — re-create it")
        pid = st.get("pipeline_id")
        if not pid:
            row["action"] = f"provisioning ({st.get('detailed_state')})"
        else:
            full = policy == "SNAPSHOT" or mode == "install"
            upd = start_update(w, pid, full_refresh=full)
            row["action"] = "full refresh" if full else "incremental update"

    t0 = time.monotonic()
    while True:
        st = (get_synced(w, sid) or {}).get("status") or {}
        verdict, reason = assess(st, target, update_state(w, pid, upd))
        if verdict in ("fresh", "failed"):
            break
        if time.monotonic() - t0 > SYNC_TIMEOUT_S:
            verdict = "timeout"
            break
        time.sleep(POLL_S)
    row.update(verdict=verdict, reason=reason, sync_end=sync_end(st), state=str(st.get("detailed_state") or ""),
               version=f"{synced_version(st)}/{target}")
    return row


# ----------------------------------------------------------------------------------------------- steps
def apply_app_schema(conn, root: Path, schema: str) -> None:
    with conn.cursor() as cur:
        cur.execute(render_app_sql(root, schema))


def seed_rules(conn, eng, args) -> str:
    a = _ident(args.app_schema)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {a}.nettable_rule")
        n_rules = cur.fetchone()[0]
        cur.execute(f"SELECT count(*) FROM {a}.rule_version")
        n_versions = cur.fetchone()[0]
    if n_rules and n_versions:
        return f"kept ({n_rules} rules, {n_versions} versions already present)"
    if n_rules or n_versions:
        raise RuntimeError(f"{args.app_schema}: nettable_rule has {n_rules} rows but rule_version has {n_versions} — "
                           "inconsistent governed-rule store, not seeding over it")
    fq = ddl.fq(args.catalog, args.gold_schema, "ref_nettable_rule")
    rows = eng.execute(f"SELECT source_system, holding_type, stock_status, is_nettable, rationale, approved_by, "
                       f"CAST(approved_at AS STRING) AS approved_at FROM {fq} WHERE rule_version = 1 "
                       "ORDER BY source_system, holding_type, stock_status")
    if not rows:
        raise RuntimeError(f"{fq} has no version 1 — run init_reference first")
    with conn.transaction(), conn.cursor() as cur:
        for r in rows:
            cur.execute(f"INSERT INTO {a}.nettable_rule (source_system, holding_type, stock_status, is_nettable, "
                        "rationale, rule_version, updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, 1, %s, %s::timestamptz)",
                        (r["source_system"], r["holding_type"], r["stock_status"], bool(r["is_nettable"]),
                         r["rationale"], r["approved_by"] or SEED_ACTOR, r["approved_at"]))
        cur.execute(f"INSERT INTO {a}.rule_version (rule_version, approved_by, approved_at, request_id, summary) "
                    "VALUES (1, %s, %s::timestamptz, NULL, %s)",
                    (rows[0]["approved_by"] or SEED_ACTOR, rows[0]["approved_at"],
                     "Version 1 — AVAILABLE is nettable for both holding types; every other status is not"))
    return f"seeded version 1 ({len(rows)} rules) from UC ref_nettable_rule"


def find_role(w, branch: str, client_id: str) -> dict | None:
    token = None
    while True:
        r = cm.api(w, "GET", f"/api/2.0/postgres/{branch}/roles", query={"page_token": token} if token else None)
        for role in r.get("roles") or []:
            pg = (role.get("status") or {}).get("postgres_role") or (role.get("spec") or {}).get("postgres_role")
            if pg == client_id:
                return role
        token = r.get("next_page_token")
        if not token:
            return None


def ensure_role(w, project: str, client_id: str) -> str:
    branch = f"projects/{project}/branches/{cm.BRANCH_ID}"
    existing = find_role(w, branch, client_id)
    if existing:
        auth = (existing.get("status") or {}).get("auth_method") or (existing.get("spec") or {}).get("auth_method")
        return f"exists {existing.get('name', '').rsplit('/', 1)[-1]} ({auth})"
    rid = role_id_for(client_id)
    cm.api(w, "POST", f"/api/2.0/postgres/{branch}/roles", query={"role_id": rid},
           body={"spec": {"identity_type": "SERVICE_PRINCIPAL", "postgres_role": client_id,
                          "auth_method": "LAKEBASE_OAUTH_V1"}})
    t0 = time.monotonic()
    while time.monotonic() - t0 < 300:
        if find_role(w, branch, client_id):
            return f"created {rid} (LAKEBASE_OAUTH_V1)"
        time.sleep(5)
    raise RuntimeError(f"role {rid} for {client_id} did not appear on {branch}")


def apply_pg_grants(conn, args, role: str) -> list[list[str]]:
    out = []
    with conn.cursor() as cur:
        for s in pg_grants(args.serving_schema, args.app_schema, role):
            cur.execute(s)
            out.append(["Postgres", s.split(" TO ")[0]])
        # tables the sync pipeline creates may be owned by another role: default privileges for that owner too
        cur.execute("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = %s AND tableowner <> current_user",
                    (args.serving_schema,))
        for (owner,) in cur.fetchall():
            try:
                cur.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {_ident(owner)} IN SCHEMA {_ident(args.serving_schema)} "
                            f"GRANT SELECT ON TABLES TO {_ident(role)}")
                out.append(["Postgres", f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} (serving tables)"])
            except Exception as exc:  # noqa: BLE001 - not a member of that owner role
                cm.log("warn", f"default privileges for tables owned by {owner}: {str(exc)[:160]}")
        cur.execute("SELECT count(*) FILTER (WHERE NOT has_table_privilege(%s, format('%%I.%%I', schemaname, tablename), "
                    "'SELECT')), count(*) FROM pg_tables WHERE schemaname = %s", (role, args.serving_schema))
        lacking, total = cur.fetchone()
        cur.execute("SELECT count(*) FILTER (WHERE NOT has_table_privilege(%s, format('%%I.%%I', schemaname, tablename), "
                    "'INSERT')), count(*) FROM pg_tables WHERE schemaname = %s", (role, args.app_schema))
        app_lacking, app_total = cur.fetchone()
    if lacking or app_lacking:
        raise RuntimeError(f"app role {role} still lacks SELECT on {lacking}/{total} serving tables or DML on "
                           f"{app_lacking}/{app_total} {args.app_schema} tables")
    out.append(["Postgres", f"verified: SELECT on {total} {args.serving_schema} tables, DML on {app_total} "
                            f"{args.app_schema} tables"])
    return out


def pg_counts(conn, schema: str, tables: list[str]) -> dict[str, int | None]:
    from psycopg import sql

    out: dict[str, int | None] = {}
    with conn.cursor() as cur:
        for t in tables:
            try:
                cur.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(t)))
                out[t] = int(cur.fetchone()[0])
            except Exception as exc:  # noqa: BLE001 - reported per table
                cm.log("warn", f"count {schema}.{t} failed: {str(exc)[:160]}")
                out[t] = None
    return out


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["install", "refresh", "status"], default="install")
    ap.add_argument("--workers", type=int, default=4, help="synced tables processed concurrently")
    args = cm.parse(ap, argv)
    if not args.warehouse_id:
        raise ValueError("--warehouse-id is required (UC reads, grants and parity counts)")
    w = cm.workspace_client(args.profile)
    eng = WarehouseEngine(w, args.warehouse_id)
    model = ddl.warehouse_model(args.root)
    tables = serve_tables(model)
    failures: list[str] = []
    steps: list[list[str]] = []
    project = cm.api(w, "GET", f"/api/2.0/postgres/projects/{args.lakebase_project}")
    ep = cm.endpoint_for(w, args.lakebase_project)
    host = ((ep.get("status") or {}).get("hosts") or {}).get("host")
    cm.log("lakebase", f"project {project.get('name')} endpoint {ep.get('name')} host {host}; mode {args.mode}")

    client_id = role = None
    if args.mode == "install":
        conn = cm.pg_connect(w, args.lakebase_project)
        with conn:
            apply_app_schema(conn, args.root, args.app_schema)
            steps.append(["Postgres", f"applied model/lakebase_app.sql as schema {args.app_schema}"])
            steps.append(["Postgres", seed_rules(conn, eng, args)])
        app = cm.api(w, "GET", f"/api/2.0/apps/{args.app_name}")
        client_id = app.get("service_principal_client_id")
        if not client_id:
            raise RuntimeError(f"app {args.app_name} has no service_principal_client_id yet")
        role = client_id
        steps.append(["App SP", f"{app.get('service_principal_name', '')} client id {client_id}"])
        steps.append(["Lakebase role", ensure_role(w, args.lakebase_project, client_id)])

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(sync_one, w, eng, args, t, pk, pol, args.mode) for t, pk, pol in tables]
        results = []
        for (t, pk, pol), f in zip(tables, futures):
            try:
                results.append(f.result())
            except Exception as exc:  # noqa: BLE001 - reported per table
                results.append({"table": t, "pk": ",".join(pk), "policy": pol, "action": "error", "verdict": "failed",
                                "reason": str(exc)[:300], "sync_end": None, "state": "", "version": None})
    sync_s = time.monotonic() - t0
    for r in results:
        if r["verdict"] != "fresh":
            failures.append(f"{r['table']}: {r['verdict']} — {r['reason']}")

    if args.mode == "install" and role:
        conn = cm.pg_connect(w, args.lakebase_project)
        with conn:
            steps.extend(apply_pg_grants(conn, args, role))
        for s in uc_grants(args.catalog, args.gold_schema, args.serving_schema, client_id):
            eng.execute(s)
            steps.append(["Unity Catalog", s.split(" TO ")[0]])

    uc = {}
    for t, _pk, _pol in tables:
        uc[t] = int(eng.execute(f"SELECT count(*) AS n FROM {ddl.fq(args.catalog, args.gold_schema, t)}")[0]["n"])
    conn = cm.pg_connect(w, args.lakebase_project)
    with conn:
        pg = pg_counts(conn, args.serving_schema, [t for t, _pk, _pol in tables])
    rows = []
    for r in results:
        t = r["table"]
        parity = "OK" if pg.get(t) is not None and pg[t] == uc[t] else "MISMATCH"
        if parity != "OK":
            failures.append(f"{t}: Postgres rows {pg.get(t)} != UC rows {uc[t]}")
        rows.append([f"{args.serving_schema}.{t}", r["policy"], r["pk"], r["action"],
                     r["state"].replace("SYNCED_TABLE_", ""), r["version"] or "", r["sync_end"] or "", uc[t], pg.get(t),
                     parity])
    if steps:
        cm.print_table(["area", "action"], steps, title=f"lakebase_setup {args.mode}")
    cm.print_table(["synced table (Postgres)", "mode", "primary key", "action", "state", "synced/source version",
                    "last sync end", "UC rows", "PG rows", "parity"], rows,
                   title=f"Lakebase serving {args.lakebase_project}/{cm.BRANCH_ID} — {len(tables)} synced tables, "
                         f"sync phase {sync_s:.0f}s")
    if host:
        from src.setup.init_reference import upsert_settings

        upsert_settings(eng, args.catalog, args.gold_schema,
                        {"lakebase_endpoint_host": host, "lakebase_project": args.lakebase_project})
    if failures:
        raise RuntimeError(f"{len(failures)} serving check(s) failed:\n  " + "\n  ".join(failures))
    cm.log("ok", f"{len(tables)} synced tables fresh; Postgres row counts equal UC")


if __name__ == "__main__":
    main()
