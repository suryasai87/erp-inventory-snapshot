"""Deployment ids recorded by the setup job in UC ``<catalog>.<gold_schema>.app_settings (key, value, updated_at)``.

Keys (contracts/api.md): ``setup_job_id``, ``daily_job_id``, ``lakebase_project``, ``lakebase_endpoint_host``,
``metric_view``, ``history_start``, ``history_end``. The table is warehouse-only (not synced), so it is loaded in the
background (cached 10 min, 1 min after a failure); a caller waits at most ``wait_s`` and otherwise gets what is
cached. Environment values always win over the table. Never raises.
"""
from __future__ import annotations

import logging
import threading
import time

from backend.core.config import get_settings

log = logging.getLogger("erpinv.app_settings")
TTL_OK_S = 600.0
TTL_FAIL_S = 60.0

_lock = threading.Lock()
_state: dict = {"at": 0.0, "ok": False, "values": {}, "error": None, "loading": None}


def _load() -> None:
    from backend.core import warehouse

    s = get_settings()
    try:
        rows = warehouse.query(f"SELECT `key`, `value` FROM {s.uc_table('app_settings')}", timeout_s=30)
        values = {str(r["key"]): str(r["value"]) for r in rows if r.get("key") and r.get("value") is not None}
        ok, err = True, None
    except Exception as exc:  # noqa: BLE001
        values, ok, err = None, False, f"{type(exc).__name__}: {str(exc)[:160]}"
        log.info("app_settings unavailable: %s", err)
    with _lock:
        if values is not None:
            _state["values"] = values
        _state.update(at=time.time(), ok=ok, error=err)
        ev, _state["loading"] = _state["loading"], None
    if ev is not None:
        ev.set()


def get_all(wait_s: float = 3.0) -> dict[str, str]:
    s = get_settings()
    if not s.warehouse_id or not s.catalog:
        return {}
    with _lock:
        fresh = time.time() - _state["at"] < (TTL_OK_S if _state["ok"] else TTL_FAIL_S)
        if fresh:
            return dict(_state["values"])
        ev = _state["loading"]
        if ev is None:
            ev = threading.Event()
            _state["loading"] = ev
            threading.Thread(target=_load, name="erpinv-app-settings", daemon=True).start()
    ev.wait(timeout=max(0.0, wait_s))
    with _lock:
        return dict(_state["values"])


def reset() -> None:
    with _lock:
        _state.update(at=0.0, ok=False, values={}, error=None, loading=None)
