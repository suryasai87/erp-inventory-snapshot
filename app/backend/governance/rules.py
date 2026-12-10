"""Governed nettable rules — business-authored in Lakebase ``erpinv_app``, changed only by propose → exact impact
preview → admin approve / reject.

* ``nettable_rule`` holds the authoritative current rule per (source_system, holding_type, stock_status);
  ``rule_version`` one row per approved version; ``rule_change_request`` the proposals; ``audit_event`` every action.
* A proposal records ``base_rule_version`` (the version it was made against) and its impact on the latest snapshot.
  Approving bumps the version in ONE transaction (``SELECT … FOR UPDATE`` on the request and the rule row, an
  advisory lock serialising version numbers): update the rule, insert the version, mark the request, audit.
  If the current version moved since the proposal, the request becomes ``STALE`` (committed) and the call answers 409.
* ``ERPINV_REQUIRE_SECOND_APPROVER=true``: the requester cannot approve their own request (403).
* The impact is computed exactly from ``inv_position_latest`` (the latest snapshot's atomic positions): every
  position of that source × holding type × stock status flips nettability, so the nettable delta is ± Σ qty / value.
* The app never writes Unity Catalog: the daily job's ``rules_sync`` copies approved versions to ``ref_nettable_rule``
  and the next snapshot applies them. Past snapshots are never re-stated.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from backend.core import admins, appstore, audit, catalog, lakebase, reader
from backend.core.config import get_settings
from backend.core.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed, classify_store_error
from backend.core.identity import Actor
from backend.core.jsonutil import clean, coerce, now_iso, number, today_utc
from backend.core.reader import Tier, ViewUnavailable

log = logging.getLogger("erpinv.rules")

STATUSES = ("PENDING", "APPROVED", "REJECTED", "STALE", "WITHDRAWN")
MIN_REASON = 10
MAX_TEXT = 2000
RULE_COLUMNS = ("source_system", "holding_type", "stock_status", "is_nettable", "rationale", "rule_version",
                "updated_by", "updated_at")


def _request_columns() -> list[str]:
    return list(catalog.app_tables()["rule_change_request"].columns)


def _lock_key() -> int:
    digest = hashlib.sha256(f"erpinv-rules:{get_settings().app_schema}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _sort_rules(rows: list[dict]) -> list[dict]:
    src = {s: i for i, s in enumerate(catalog.SOURCE_SYSTEMS)}
    prec = catalog.status_precedence()
    return sorted(rows, key=lambda r: (src.get(r.get("source_system"), 99), r.get("source_system") or "",
                                       r.get("holding_type") or "", prec.get(r.get("stock_status"), 99)))


def _request_out(row: dict) -> dict[str, Any]:
    types = catalog.app_tables()["rule_change_request"].columns
    out: dict[str, Any] = {c: coerce(row.get(c), types[c], c) for c in _request_columns()}
    out["impact"] = out.get("impact_json")          # alias: the preview recorded at request time
    return out


def _rule_out(row: dict) -> dict[str, Any]:
    types = catalog.app_tables()["nettable_rule"].columns
    return {c: coerce(row.get(c), types[c], c) for c in RULE_COLUMNS}


def _lakebase_source(what: str) -> dict[str, Any]:
    s = get_settings()
    return {"tier": "lakebase", "detail": f"Lakebase {s.lakebase_project}/{s.lakebase_branch} · schema {s.app_schema} "
                                          f"({what})", "as_of": today_utc()}


def _degraded(exc: BaseException) -> str:
    return f"Lakebase app store unavailable ({type(exc).__name__}: {' '.join(str(getattr(exc, 'message', exc)).split())[:160]})"


# --------------------------------------------------------------------------------------------- reads

def current_version(conn) -> int:
    row = conn.execute(sql.SQL("SELECT COALESCE(MAX(rule_version), 0) FROM {}").format(appstore.t("rule_version"))).fetchone()
    return int(row[0] or 0)


def _fetch(conn, query, params=None) -> list[dict]:
    return lakebase.fetch_all(conn, query, params)


def _requests(conn, status: str | None = None, limit: int = 200) -> list[dict]:
    where = sql.SQL(" WHERE status = %s") if status else sql.SQL("")
    q = sql.SQL("SELECT {} FROM {}{} ORDER BY requested_at DESC, request_id DESC LIMIT {}").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns()), appstore.t("rule_change_request"), where,
        sql.Literal(int(limit)))
    return [_request_out(r) for r in _fetch(conn, q, (status,) if status else None)]


def _uc_rules(t: Tier) -> dict[str, Any]:
    rows = t.query("SELECT r.rule_version, r.source_system, r.holding_type, r.stock_status, r.is_nettable, r.rationale, "
                   "r.approved_by, r.approved_at FROM {ref_nettable_rule} r "
                   "WHERE r.rule_version = (SELECT MAX(r2.rule_version) FROM {ref_nettable_rule} r2)")
    rules = [{"source_system": r["source_system"], "holding_type": r["holding_type"], "stock_status": r["stock_status"],
              "is_nettable": r["is_nettable"], "rationale": r["rationale"], "rule_version": r["rule_version"],
              "updated_by": r["approved_by"], "updated_at": r["approved_at"]} for r in rows]
    version = max((r["rule_version"] or 0 for r in rows), default=0)
    return {"rule_version": int(version), "rules": _sort_rules(rules)}


def rules_view() -> dict[str, Any]:
    """``GET /api/rules`` — authoritative from Lakebase; if the app store is down, the latest UC version read-only."""
    try:
        def q(conn):
            rules = _fetch(conn, sql.SQL("SELECT {} FROM {}").format(
                sql.SQL(", ").join(sql.Identifier(c) for c in RULE_COLUMNS), appstore.t("nettable_rule")))
            return {"rule_version": current_version(conn), "rules": _sort_rules([_rule_out(r) for r in rules]),
                    "pending": _requests(conn, "PENDING")}

        data = appstore.read(q)
        return {**data, "store": "lakebase", "source": _lakebase_source("authoritative governed rules")}
    except Exception as exc:  # noqa: BLE001 — reads degrade
        why = _degraded(exc)
    try:
        data, src = reader.run("rules.uc", _uc_rules, cache=False)
    except ViewUnavailable as exc:
        data, src = {"rule_version": 0, "rules": []}, reader.empty_source(exc.reasons)
    src = dict(src)
    src["detail"] = f"{why}; showing the latest approved version synced to Unity Catalog (read-only) — {src['detail']}"
    return {**data, "pending": [], "store": "unavailable", "source": src}


def requests_view(status: str | None) -> dict[str, Any]:
    if status is not None and status not in STATUSES:
        raise ValidationFailed(f"status must be one of {', '.join(STATUSES)}", code="invalid_status")
    try:
        rows = appstore.read(lambda conn: _requests(conn, status, limit=500))
        return {"rows": rows, "store": "lakebase", "source": _lakebase_source("rule change requests")}
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "store": "unavailable",
                "source": {"tier": "snapshot", "detail": f"{_degraded(exc)} — no requests can be shown", "as_of": today_utc()}}


def _uc_history(t: Tier) -> dict[str, Any]:
    rows = t.query("SELECT r.rule_version, MAX(r.approved_by) AS approved_by, MAX(r.approved_at) AS approved_at "
                   "FROM {ref_nettable_rule} r GROUP BY r.rule_version ORDER BY r.rule_version DESC")
    return {"versions": [{**r, "summary": None, "request_id": None} for r in rows]}


def history_view() -> dict[str, Any]:
    try:
        rows = appstore.read(lambda conn: _fetch(conn, sql.SQL(
            "SELECT rule_version, approved_by, approved_at, summary, request_id FROM {} ORDER BY rule_version DESC")
            .format(appstore.t("rule_version"))))
        types = catalog.app_tables()["rule_version"].columns
        versions = [{c: coerce(r.get(c), types[c], c) for c in ("rule_version", "approved_by", "approved_at", "summary",
                                                                 "request_id")} for r in rows]
        return {"versions": versions, "store": "lakebase", "source": _lakebase_source("rule versions")}
    except Exception as exc:  # noqa: BLE001
        why = _degraded(exc)
    try:
        data, src = reader.run("rules.history.uc", _uc_history, cache=False)
    except ViewUnavailable as exc:
        data, src = {"versions": []}, reader.empty_source(exc.reasons)
    src = dict(src)
    src["detail"] = f"{why}; versions from Unity Catalog ref_nettable_rule — {src['detail']}"
    return {**data, "store": "unavailable", "source": src}


# --------------------------------------------------------------------------------------------- impact

def _impact_view(source_system: str, holding_type: str, stock_status: str):
    def view(t: Tier) -> dict[str, Any]:
        p = {"s": source_system, "h": holding_type, "st": stock_status}
        where = " WHERE p.source_system = :s AND p.holding_type = :h AND p.stock_status = :st"
        res = t.many({
            "totals": ("SELECT COALESCE(SUM(p.qty), 0) AS qty, COALESCE(SUM(p.value_usd), 0) AS value_usd, "
                       "COUNT(*) AS positions, "
                       "COUNT(DISTINCT p.customer_key || '#' || p.item_key || '#' || p.inventory_category) AS affected_rows, "
                       "COUNT(DISTINCT p.customer_key) AS affected_customers, COUNT(DISTINCT p.item_key) AS affected_items "
                       "FROM {inv_position_latest} p" + where, p,
                       {"positions": "BIGINT", "affected_rows": "BIGINT", "affected_customers": "BIGINT",
                        "affected_items": "BIGINT"}),
            "by_category": ("SELECT p.inventory_category AS category, COALESCE(SUM(p.qty), 0) AS qty, "
                            "COALESCE(SUM(p.value_usd), 0) AS value_usd, "
                            "COUNT(DISTINCT p.customer_key || '#' || p.item_key) AS affected_rows "
                            "FROM {inv_position_latest} p" + where + " GROUP BY p.inventory_category", p,
                            {"affected_rows": "BIGINT"}),
            "date": ("SELECT MAX(p.snapshot_date) AS snap_date FROM {inv_position_latest} p", None, {"snap_date": "DATE"}),
        })
        return {"totals": (res["totals"] or [{}])[0], "by_category": res["by_category"],
                "snapshot_date": (res["date"] or [{}])[0].get("snap_date")}

    return view


def compute_impact(source_system: str, holding_type: str, stock_status: str, current: bool,
                   proposed: bool) -> dict[str, Any]:
    """Exact change of nettable inventory on the latest snapshot if (source, holding, status) flips to ``proposed``."""
    try:
        raw, src = reader.run("rules.impact", _impact_view(source_system, holding_type, stock_status),
                              key=(source_system, holding_type, stock_status), cache=False)
    except ViewUnavailable as exc:
        raw, src = {"totals": {}, "by_category": [], "snapshot_date": None}, reader.empty_source(exc.reasons)
    sign = 0 if current == proposed else (1 if proposed else -1)
    tot = raw["totals"]
    order = {c: i for i, c in enumerate(catalog.categories())}
    by_cat = sorted(raw["by_category"], key=lambda r: order.get(r.get("category"), 9))
    return {
        "snapshot_date": raw["snapshot_date"],
        "delta_nettable_qty": number(sign * (number(tot.get("qty")) or 0.0), "delta_nettable_qty"),
        "delta_nettable_value_usd": number(sign * (number(tot.get("value_usd")) or 0.0), "delta_nettable_value_usd"),
        "affected_rows": int(tot.get("affected_rows") or 0),
        "affected_customers": int(tot.get("affected_customers") or 0),
        "affected_items": int(tot.get("affected_items") or 0),
        "positions": int(tot.get("positions") or 0),
        "by_category": [{"category": r["category"], "delta_qty": number(sign * (number(r.get("qty")) or 0.0), "delta_qty"),
                         "delta_value_usd": number(sign * (number(r.get("value_usd")) or 0.0), "delta_value_usd"),
                         "affected_rows": int(r.get("affected_rows") or 0)} for r in by_cat],
        "current_is_nettable": current, "proposed_is_nettable": proposed,
        "direction": "none" if sign == 0 else ("becomes_nettable" if sign > 0 else "becomes_non_nettable"),
        "computed_at": now_iso(), "source": src,
    }


# --------------------------------------------------------------------------------------------- validation

def _reason(value: Any, field: str = "reason", minimum: int = MIN_REASON) -> str:
    if not isinstance(value, str) or len(value.strip()) < minimum:
        raise ValidationFailed(f"{field} must be at least {minimum} characters", code=f"invalid_{field}")
    if len(value) > MAX_TEXT:
        raise ValidationFailed(f"{field} must be at most {MAX_TEXT} characters", code=f"invalid_{field}")
    return value.strip()


def _comment(value: Any, required: bool) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValidationFailed("a comment is required", code="invalid_comment")
        return None
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ValidationFailed(f"comment must be a string of at most {MAX_TEXT} characters", code="invalid_comment")
    return value.strip()


def validate_proposal(body: dict[str, Any]) -> tuple[str, str, str, bool, str]:
    src, hold, st = body.get("source_system"), body.get("holding_type"), body.get("stock_status")
    if src not in catalog.SOURCE_SYSTEMS:
        raise ValidationFailed(f"source_system must be one of {', '.join(catalog.SOURCE_SYSTEMS)}", code="invalid_source_system")
    if hold not in catalog.holding_types():
        raise ValidationFailed(f"holding_type must be one of {', '.join(catalog.holding_types())}", code="invalid_holding_type")
    if st not in catalog.status_codes():
        raise ValidationFailed(f"stock_status must be one of {', '.join(catalog.status_codes())}", code="invalid_stock_status")
    proposed = body.get("proposed_is_nettable")
    if not isinstance(proposed, bool):
        raise ValidationFailed("proposed_is_nettable must be true or false", code="invalid_proposed_is_nettable")
    return src, hold, st, proposed, _reason(body.get("reason"))


def _key_label(src: str, hold: str, st: str) -> str:
    return f"{src} · {hold} · {st}"


# --------------------------------------------------------------------------------------------- writes

def _rule_row(conn, src: str, hold: str, st: str, lock: bool) -> dict | None:
    q = sql.SQL("SELECT {} FROM {} WHERE source_system = %s AND holding_type = %s AND stock_status = %s{}").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in RULE_COLUMNS), appstore.t("nettable_rule"),
        sql.SQL(" FOR UPDATE") if lock else sql.SQL(""))
    rows = _fetch(conn, q, (src, hold, st))
    return rows[0] if rows else None


def _pending_for(conn, src: str, hold: str, st: str) -> dict | None:
    rows = _fetch(conn, sql.SQL("SELECT request_id, requested_by, proposed_is_nettable FROM {} WHERE source_system = %s "
                                "AND holding_type = %s AND stock_status = %s AND status = 'PENDING'").format(
        appstore.t("rule_change_request")), (src, hold, st))
    return rows[0] if rows else None


def _precheck(conn, src: str, hold: str, st: str, proposed: bool) -> tuple[dict, int]:
    rule = _rule_row(conn, src, hold, st, lock=False)
    if rule is None:
        raise ValidationFailed(f"no governed rule exists for {_key_label(src, hold, st)}", code="unknown_rule")
    pend = _pending_for(conn, src, hold, st)
    if pend is not None:
        raise Conflict(f"request #{pend['request_id']} for {_key_label(src, hold, st)} is already pending "
                       f"(by {pend['requested_by']})", code="duplicate_pending",
                       extra={"request_id": int(pend["request_id"])})
    if bool(rule["is_nettable"]) == proposed:
        raise Conflict(f"{_key_label(src, hold, st)} is already {'nettable' if proposed else 'not nettable'} "
                       f"(rule version {rule['rule_version']})", code="no_change")
    return rule, current_version(conn)


def create_request(actor: Actor, body: dict[str, Any]) -> dict[str, Any]:
    src, hold, st, proposed, reason = validate_proposal(body)               # 400
    appstore.require_writable()                                             # 503 kiosk
    appstore.require_ready()                                                # 503 store / not provisioned
    if actor.anonymous:                                                      # 403
        raise Forbidden("sign in to propose a rule change", code="sign_in_required")
    try:                                                                    # quick 400/409 before the impact read
        rule, _ = appstore.read(lambda conn: _precheck(conn, src, hold, st, proposed))
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise classify_store_error(exc) from exc
    impact = compute_impact(src, hold, st, bool(rule["is_nettable"]), proposed)
    with appstore.transaction() as conn:
        rule = _rule_row(conn, src, hold, st, lock=True)
        if rule is None:
            raise ValidationFailed(f"no governed rule exists for {_key_label(src, hold, st)}", code="unknown_rule")
        _, base = _precheck(conn, src, hold, st, proposed)                  # 409 re-checked under the row lock
        cols = ["source_system", "holding_type", "stock_status", "proposed_is_nettable", "current_is_nettable",
                "base_rule_version", "reason", "status", "requested_by", "requested_at", "impact_json"]
        row = _fetch(conn, sql.SQL("INSERT INTO {} ({}) VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDING', %s, now(), %s) "
                                   "RETURNING {}").format(
            appstore.t("rule_change_request"), sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns())),
            (src, hold, st, proposed, bool(rule["is_nettable"]), base, reason, actor.email, Jsonb(clean(impact))))[0]
        out = _request_out(row)
        audit.record(conn, actor.email, "rule.request", f"rule_change_request:{out['request_id']}",
                     {"key": {"source_system": src, "holding_type": hold, "stock_status": st},
                      "current_is_nettable": bool(rule["is_nettable"]), "proposed_is_nettable": proposed,
                      "base_rule_version": base, "reason": reason,
                      "impact": {k: impact[k] for k in ("snapshot_date", "delta_nettable_qty", "delta_nettable_value_usd",
                                                        "affected_rows")}})
    return {"request": out, "impact": impact}


def _load_request(conn, request_id: int, lock: bool) -> dict:
    q = sql.SQL("SELECT {} FROM {} WHERE request_id = %s{}").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns()), appstore.t("rule_change_request"),
        sql.SQL(" FOR UPDATE") if lock else sql.SQL(""))
    rows = _fetch(conn, q, (int(request_id),))
    if not rows:
        raise NotFound(f"rule change request #{request_id} does not exist", code="request_not_found")
    return rows[0]


def approve(actor: Actor, request_id: int, comment: Any) -> dict[str, Any]:
    note = _comment(comment, required=False)                                 # 400
    stale: dict[str, Any] | None = None
    with appstore.transaction() as conn:                                     # 503
        admins.require_admin(actor)                                          # 403
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_lock_key(),))
        req = _load_request(conn, request_id, lock=True)                     # 404
        if get_settings().require_second_approver and str(req["requested_by"]).lower() == actor.email:
            raise Forbidden("a second approver is required: the requester cannot approve their own request",
                            code="second_approver_required")                 # 403
        if req["status"] != "PENDING":
            raise Conflict(f"request #{request_id} is {req['status']}, not PENDING", code="not_pending")   # 409
        current = current_version(conn)
        src, hold, st = req["source_system"], req["holding_type"], req["stock_status"]
        rule = _rule_row(conn, src, hold, st, lock=True)
        if int(req["base_rule_version"]) != current or rule is None or \
                bool(rule["is_nettable"]) != bool(req["current_is_nettable"]):
            why = (f"the rules moved from version {req['base_rule_version']} to {current} since this request was made"
                   if int(req["base_rule_version"]) != current else "the rule changed since this request was made")
            row = _fetch(conn, sql.SQL("UPDATE {} SET status = 'STALE', decided_by = %s, decided_at = now(), "
                                       "decision_comment = %s WHERE request_id = %s RETURNING {}").format(
                appstore.t("rule_change_request"), sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns())),
                (actor.email, f"stale: {why}", int(request_id)))[0]
            audit.record(conn, actor.email, "rule.stale", f"rule_change_request:{request_id}",
                         {"base_rule_version": req["base_rule_version"], "current_rule_version": current, "reason": why})
            stale = {"request": _request_out(row), "why": why}
        else:
            new_version = current + 1
            summary = (f"{_key_label(src, hold, st)}: {'not nettable → nettable' if req['proposed_is_nettable'] else 'nettable → not nettable'}"
                       f" (request #{request_id} by {req['requested_by']})")
            conn.execute(sql.SQL("UPDATE {} SET is_nettable = %s, rationale = %s, rule_version = %s, updated_by = %s, "
                                 "updated_at = now() WHERE source_system = %s AND holding_type = %s AND stock_status = %s")
                         .format(appstore.t("nettable_rule")),
                         (bool(req["proposed_is_nettable"]), req["reason"], new_version, actor.email, src, hold, st))
            conn.execute(sql.SQL("INSERT INTO {} (rule_version, approved_by, approved_at, request_id, summary) "
                                 "VALUES (%s, %s, now(), %s, %s)").format(appstore.t("rule_version")),
                         (new_version, actor.email, int(request_id), summary))
            row = _fetch(conn, sql.SQL("UPDATE {} SET status = 'APPROVED', decided_by = %s, decided_at = now(), "
                                       "decision_comment = %s, resulting_rule_version = %s WHERE request_id = %s "
                                       "RETURNING {}").format(
                appstore.t("rule_change_request"), sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns())),
                (actor.email, note, new_version, int(request_id)))[0]
            audit.record(conn, actor.email, "rule.approve", f"rule_change_request:{request_id}",
                         {"key": {"source_system": src, "holding_type": hold, "stock_status": st},
                          "from_is_nettable": bool(req["current_is_nettable"]),
                          "to_is_nettable": bool(req["proposed_is_nettable"]), "rule_version": new_version,
                          "comment": note})
    if stale is not None:
        raise Conflict(f"request #{request_id} is stale — {stale['why']}; propose it again against the current rules",
                       code="stale", extra={"request": stale["request"]})
    reader.invalidate()
    return {"request": _request_out(row), "rule_version": new_version}


def reject(actor: Actor, request_id: int, comment: Any) -> dict[str, Any]:
    note = _comment(comment, required=True)                                  # 400
    with appstore.transaction() as conn:                                     # 503
        admins.require_admin(actor)                                          # 403
        req = _load_request(conn, request_id, lock=True)                     # 404
        if req["status"] != "PENDING":
            raise Conflict(f"request #{request_id} is {req['status']}, not PENDING", code="not_pending")   # 409
        row = _fetch(conn, sql.SQL("UPDATE {} SET status = 'REJECTED', decided_by = %s, decided_at = now(), "
                                   "decision_comment = %s WHERE request_id = %s RETURNING {}").format(
            appstore.t("rule_change_request"), sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns())),
            (actor.email, note, int(request_id)))[0]
        audit.record(conn, actor.email, "rule.reject", f"rule_change_request:{request_id}",
                     {"key": {"source_system": req["source_system"], "holding_type": req["holding_type"],
                              "stock_status": req["stock_status"]}, "comment": note})
    return {"request": _request_out(row)}


def withdraw(actor: Actor, request_id: int) -> dict[str, Any]:
    with appstore.transaction() as conn:                                     # 503
        if actor.anonymous:
            raise Forbidden("sign in to withdraw a request", code="sign_in_required")
        req = _load_request(conn, request_id, lock=True)                     # 404
        if str(req["requested_by"]).lower() != actor.email:
            raise Forbidden("only the requester can withdraw a request", code="requester_only")   # 403
        if req["status"] != "PENDING":
            raise Conflict(f"request #{request_id} is {req['status']}, not PENDING", code="not_pending")   # 409
        row = _fetch(conn, sql.SQL("UPDATE {} SET status = 'WITHDRAWN', decided_by = %s, decided_at = now(), "
                                   "decision_comment = %s WHERE request_id = %s RETURNING {}").format(
            appstore.t("rule_change_request"), sql.SQL(", ").join(sql.Identifier(c) for c in _request_columns())),
            (actor.email, "withdrawn by the requester", int(request_id)))[0]
        audit.record(conn, actor.email, "rule.withdraw", f"rule_change_request:{request_id}",
                     {"key": {"source_system": req["source_system"], "holding_type": req["holding_type"],
                              "stock_status": req["stock_status"]}})
    return {"request": _request_out(row)}


def preview(request_id: int) -> dict[str, Any]:
    """``GET …/preview`` — the impact recomputed now from the latest snapshot (read: never 5xx)."""
    try:
        def q(conn):
            req = _load_request(conn, request_id, lock=False)
            rule = _rule_row(conn, req["source_system"], req["holding_type"], req["stock_status"], lock=False)
            return req, rule

        req, rule = appstore.read(q)
    except NotFound:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"request_id": int(request_id), "impact": None,
                "source": {"tier": "snapshot", "detail": f"{_degraded(exc)} — the request cannot be read",
                           "as_of": today_utc()}}
    current = bool(rule["is_nettable"]) if rule is not None else bool(req["current_is_nettable"])
    impact = compute_impact(req["source_system"], req["holding_type"], req["stock_status"], current,
                            bool(req["proposed_is_nettable"]))
    return {"request_id": int(request_id), "status": req["status"], "impact": impact, "source": impact["source"]}
