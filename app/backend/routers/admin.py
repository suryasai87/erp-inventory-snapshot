"""Admin: in-app admin delegation, workspace-user picker, audit trail, daily-job refresh and runs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from backend.core.errors import ValidationFailed
from backend.core.identity import Actor, current_actor
from backend.governance import access, jobs

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _body(body: Any) -> dict[str, Any]:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise ValidationFailed("the request body must be a JSON object", code="invalid_body")
    return body


@router.get("/admins")
def list_admins(actor: Actor = Depends(current_actor)) -> dict:
    return access.list_admins(actor)


@router.get("/workspace-users")
def workspace_users(q: str | None = None, actor: Actor = Depends(current_actor)) -> dict:
    return access.search_users(actor, q)


@router.post("/admins", status_code=201)
def grant_admin(body: Any = Body(None), actor: Actor = Depends(current_actor)) -> JSONResponse:
    b = _body(body)
    return JSONResponse(access.grant(actor, b.get("email"), b.get("reason")), status_code=201)


@router.delete("/admins/{email:path}")
def revoke_admin(email: str, body: Any = Body(None), reason: str | None = None,
                 actor: Actor = Depends(current_actor)) -> dict:
    b = _body(body)
    return access.revoke(actor, email, b.get("reason", reason))


@router.get("/audit")
def audit(limit: str | None = None, actor: Actor = Depends(current_actor)) -> dict:
    return access.audit_view(actor, limit)


@router.post("/refresh", status_code=202)
def refresh(body: Any = Body(None), actor: Actor = Depends(current_actor)) -> JSONResponse:
    return JSONResponse(jobs.refresh(actor, _body(body)), status_code=202)


@router.get("/runs")
def runs(actor: Actor = Depends(current_actor)) -> dict:
    return jobs.runs_view(actor)
