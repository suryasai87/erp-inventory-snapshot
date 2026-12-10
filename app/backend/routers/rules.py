"""Governed nettable rules: list, propose (with exact impact), preview, approve / reject / withdraw, history."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from backend.core.errors import ValidationFailed
from backend.core.identity import Actor, current_actor
from backend.governance import rules

router = APIRouter(prefix="/api/rules", tags=["rules"])


def _body(body: Any) -> dict[str, Any]:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise ValidationFailed("the request body must be a JSON object", code="invalid_body")
    return body


def _rid(request_id: str) -> int:
    try:
        v = int(request_id)
    except (TypeError, ValueError):
        raise ValidationFailed("request id must be an integer", code="invalid_request_id") from None
    if v < 1:
        raise ValidationFailed("request id must be positive", code="invalid_request_id")
    return v


@router.get("")
def list_rules() -> dict:
    return rules.rules_view()


@router.post("/requests", status_code=201)
def create_request(body: Any = Body(None), actor: Actor = Depends(current_actor)) -> JSONResponse:
    return JSONResponse(rules.create_request(actor, _body(body)), status_code=201)


@router.get("/requests")
def list_requests(status: str | None = None) -> dict:
    return rules.requests_view((status or "").strip().upper() or None)


@router.get("/requests/{request_id}/preview")
def preview(request_id: str) -> dict:
    return rules.preview(_rid(request_id))


@router.post("/requests/{request_id}/approve")
def approve(request_id: str, body: Any = Body(None), actor: Actor = Depends(current_actor)) -> dict:
    rid, b = _rid(request_id), _body(body)
    return rules.approve(actor, rid, b.get("comment"))


@router.post("/requests/{request_id}/reject")
def reject(request_id: str, body: Any = Body(None), actor: Actor = Depends(current_actor)) -> dict:
    rid, b = _rid(request_id), _body(body)
    return rules.reject(actor, rid, b.get("comment"))


@router.post("/requests/{request_id}/withdraw")
def withdraw(request_id: str, actor: Actor = Depends(current_actor)) -> dict:
    return rules.withdraw(actor, _rid(request_id))


@router.get("/history")
def history() -> dict:
    return rules.history_view()
