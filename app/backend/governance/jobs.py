"""The bundle jobs the app triggers / inspects (the app SP holds CAN_MANAGE_RUN on both).

* ``POST /api/admin/refresh`` re-snapshots one date with the current rules: ``jobs.run_now`` on the daily job with
  ``job_parameters {snapshot_date, skip_landing: "true"}`` and an idempotency token, so a double click (or a retried
  request) never starts a second run. Admin only; 409 while a run of the daily job is active; audited.
* ``GET /api/admin/runs`` lists the last 10 runs of the daily job (never 5xx).

REST through the SDK ``api_client`` keeps this independent of the installed SDK version.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import time
from typing import Any

from backend.core import admins, appstore, audit, reader
from backend.core.config import get_settings, workspace_client, workspace_host
from backend.core.errors import Conflict, StoreUnavailable, ValidationFailed
from backend.core.identity import Actor
from backend.core.jsonutil import iso_ts, today_utc

MIN_REASON = 10
IDEMPOTENCY_WINDOW_S = 300


def job_ids() -> dict[str, str | None]:
    s = get_settings()
    return {"daily": s.daily_job_id, "setup": s.setup_job_id}


def job_url(job_id: Any, run_id: Any = None) -> str | None:
    host = workspace_host()
    if not host or not job_id or not str(job_id).isdigit():
        return None
    return f"{host}/jobs/{job_id}" + (f"/runs/{run_id}" if run_id else "")


def _ms_iso(ms: Any) -> str | None:
    try:
        v = int(ms)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    return iso_ts(dt.datetime.fromtimestamp(v / 1000.0, tz=dt.timezone.utc))


def _run_out(job_id: str, r: dict) -> dict[str, Any]:
    status = r.get("status") or {}
    state = r.get("state") or {}
    params = {p.get("name"): (p.get("value") if p.get("value") is not None else p.get("default"))
              for p in (r.get("job_parameters") or []) if isinstance(p, dict)}
    return {"run_id": r.get("run_id"),
            "state": status.get("state") or state.get("life_cycle_state"),
            "result": state.get("result_state") or (status.get("termination_details") or {}).get("code"),
            "start_time": _ms_iso(r.get("start_time")), "end_time": _ms_iso(r.get("end_time")),
            "run_url": r.get("run_page_url") or job_url(job_id, r.get("run_id")),
            "snapshot_date": params.get("snapshot_date") or None,
            "skip_landing": params.get("skip_landing")}


def _list_runs(job_id: str, limit: int, active_only: bool = False) -> list[dict]:
    query: dict[str, Any] = {"job_id": int(job_id), "limit": int(limit)}
    if active_only:
        query["active_only"] = "true"
    res = workspace_client().api_client.do("GET", "/api/2.2/jobs/runs/list", query=query)
    return list((res or {}).get("runs") or []) if isinstance(res, dict) else []


def runs_view(actor: Actor) -> dict[str, Any]:
    admins.require_admin(actor)
    job_id = get_settings().daily_job_id
    if not job_id or not str(job_id).isdigit():
        return {"runs": [], "job_id": None, "job_url": None, "reason": "the daily job is not configured (ERPINV_DAILY_JOB_ID)"}
    try:
        runs = [_run_out(job_id, r) for r in _list_runs(job_id, 10)]
        return {"runs": runs, "job_id": job_id, "job_url": job_url(job_id)}
    except Exception as exc:  # noqa: BLE001 — never 5xx
        return {"runs": [], "job_id": job_id, "job_url": job_url(job_id),
                "reason": f"the Jobs API is unavailable ({type(exc).__name__}: {str(exc)[:160]})"}


def _validate(body: dict[str, Any]) -> tuple[str | None, str]:
    reason = body.get("reason")
    if not isinstance(reason, str) or len(reason.strip()) < MIN_REASON:
        raise ValidationFailed(f"a reason of at least {MIN_REASON} characters is required", code="invalid_reason")
    raw = body.get("snapshot_date")
    if raw in (None, ""):
        return None, reason.strip()
    if not isinstance(raw, str):
        raise ValidationFailed("snapshot_date must be YYYY-MM-DD", code="invalid_date")
    try:
        d = dt.date.fromisoformat(raw)
    except ValueError:
        raise ValidationFailed("snapshot_date must be YYYY-MM-DD", code="invalid_date") from None
    tomorrow = dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1)
    if d > tomorrow:
        raise ValidationFailed("snapshot_date cannot be in the future", code="invalid_date")
    return d.isoformat(), reason.strip()


def _latest_snapshot_date() -> str | None:
    try:
        data, _ = reader.run("jobs.latest", lambda t: t.latest_date(), cache=True)
        return data
    except Exception:  # noqa: BLE001
        return None


def refresh(actor: Actor, body: dict[str, Any]) -> dict[str, Any]:
    snapshot_date, reason = _validate(body)                                    # 400
    appstore.require_writable()                                                # 503 kiosk
    job_id = get_settings().daily_job_id
    if not job_id or not str(job_id).isdigit():
        raise StoreUnavailable("the daily job is not configured for this deployment (ERPINV_DAILY_JOB_ID)",
                               code="job_not_configured")                     # 503
    snapshot_date = snapshot_date or _latest_snapshot_date() or today_utc()
    with appstore.transaction() as conn:                                       # 503 (the audit row needs the store)
        admins.require_admin(actor)                                            # 403
        try:
            active = _list_runs(job_id, 5, active_only=True)
        except Exception:  # noqa: BLE001 — if the list fails, the idempotency token still prevents duplicates
            active = []
        if active:
            run = active[0]
            raise Conflict(f"a daily run is already in progress (run {run.get('run_id')})", code="run_in_progress",
                           extra={"run_id": run.get("run_id"), "run_url": run.get("run_page_url") or
                                  job_url(job_id, run.get("run_id"))})            # 409
        window = int(time.time() // IDEMPOTENCY_WINDOW_S)
        token = hashlib.sha256(f"{job_id}|{snapshot_date}|{actor.email}|{window}".encode()).hexdigest()[:48]
        body_ = {"job_id": int(job_id), "idempotency_token": token,
                 "job_parameters": {"snapshot_date": snapshot_date, "skip_landing": "true"}}
        try:
            res = workspace_client().api_client.do("POST", "/api/2.2/jobs/run-now", body=body_)
        except Exception as exc:  # noqa: BLE001
            raise StoreUnavailable(f"could not trigger the daily job: {type(exc).__name__}: {str(exc)[:200]}",
                                   code="job_trigger_failed") from exc
        run_id = (res or {}).get("run_id") if isinstance(res, dict) else None
        audit.record(conn, actor.email, "snapshot.refresh", f"job:{job_id}",
                     {"run_id": run_id, "snapshot_date": snapshot_date, "skip_landing": True, "reason": reason,
                      "idempotency_token": token})
    return {"run_id": run_id, "run_url": job_url(job_id, run_id), "snapshot_date": snapshot_date,
            "idempotency_token": token}
