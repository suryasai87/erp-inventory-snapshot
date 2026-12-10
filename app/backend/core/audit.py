"""Audit trail (``<app_schema>.audit_event``): one row per governed action, written on the caller's connection so it
commits — or rolls back — in the same transaction as the change it describes. Rows are never updated or deleted.

Actions: ``rule.request`` · ``rule.approve`` · ``rule.reject`` · ``rule.withdraw`` · ``rule.stale`` ·
``admin.grant`` · ``admin.revoke`` · ``snapshot.refresh``.
"""
from __future__ import annotations

from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from backend.core import appstore
from backend.core.errors import ValidationFailed
from backend.core.jsonutil import clean


def record(conn, actor: str, action: str, target: str | None, detail: dict[str, Any] | None = None) -> int:
    """Insert one audit row and return its ``event_id``."""
    if not actor or not action:
        raise ValidationFailed("audit rows need an actor and an action")
    with conn.cursor() as cur:
        cur.execute(sql.SQL("INSERT INTO {} (event_ts, actor, action, target, detail) VALUES (now(), %s, %s, %s, %s) "
                            "RETURNING event_id").format(appstore.t("audit_event")),
                    (actor.lower(), action, target, Jsonb(clean(detail or {}))))
        return int(cur.fetchone()[0])


def recent(conn, limit: int = 100) -> list[dict]:
    """Newest first; ``limit`` clamped to 1…1000."""
    limit = max(1, min(int(limit or 100), 1000))
    with conn.cursor() as cur:
        cur.execute(sql.SQL("SELECT event_id, event_ts, actor, action, target, detail FROM {} "
                            "ORDER BY event_ts DESC, event_id DESC LIMIT {}").format(appstore.t("audit_event"),
                                                                                     sql.Literal(limit)))
        cols = [d.name for d in cur.description]
        return [clean(dict(zip(cols, r))) for r in cur.fetchall()]
