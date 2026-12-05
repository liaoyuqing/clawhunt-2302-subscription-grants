"""HTTP layer for the mini-program subscription grant endpoints."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from . import config, service
from .db import get_db
from .registry import MAX_QUOTA_PER_TEMPLATE, TEMPLATES, TRIGGERS
from .schemas import (
    ConsumeRequest,
    ConsumeResponse,
    GrantListResponse,
    GrantUpsertRequest,
    GrantUpsertResponse,
    GrantView,
)

router = APIRouter(prefix="/api/mini/subscriptions", tags=["mini-subscriptions"])
admin_router = APIRouter(prefix="/api/admin/subscriptions", tags=["mini-subscriptions-admin"])


def _resolve_member(body_member: uuid.UUID | None, header_member: str | None) -> uuid.UUID:
    """Member identity: body > auth stub header > demo default.

    Production replaces the header with the mini-program login session; the
    header exists so the composition test can drive several members at once.
    """
    if body_member is not None:
        return body_member
    if header_member:
        try:
            return uuid.UUID(header_member)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="malformed member header") from exc
    return uuid.UUID(config.default_member_id())


@router.post("/grants", response_model=GrantUpsertResponse, status_code=status.HTTP_200_OK)
def record_grants(
    payload: GrantUpsertRequest,
    x_member_id: str | None = Header(default=None, alias="X-Member-Id"),
    db: Session = Depends(get_db),
) -> GrantUpsertResponse:
    """Accumulate the one-shot send quota reported by wx.requestSubscribeMessage.

    An unknown template id or trigger is rejected by request validation before
    this function runs (HTTP 422).
    """
    member_id = _resolve_member(payload.member_id, x_member_id)
    org_id = payload.org_id or uuid.UUID(config.default_org_id())
    result = service.record_callback(
        db,
        member_id=member_id,
        org_id=org_id,
        site_id=payload.site_id,
        trigger=payload.trigger,
        items=[(item.template_id, item.result) for item in payload.results],
        always_rejected=payload.always_rejected,
        request_id=payload.request_id,
        created_by=member_id,
    )
    return GrantUpsertResponse(**result)


@router.get("/grants", response_model=GrantListResponse)
def read_grants(
    trigger: str | None = Query(default=None),
    scene: str | None = Query(default=None),
    x_member_id: str | None = Header(default=None, alias="X-Member-Id"),
    db: Session = Depends(get_db),
) -> GrantListResponse:
    """Current quota and always_rejected per scene, for the dialog / settings page."""
    if trigger is not None and trigger not in TRIGGERS:
        raise HTTPException(status_code=422, detail=f"unknown trigger: {trigger}")
    member_id = _resolve_member(None, x_member_id)
    rows = service.list_grants(db, member_id, trigger=trigger, scene=scene)
    return GrantListResponse(
        member_id=member_id,
        trigger=trigger,
        scene=scene,
        items=[GrantView.model_validate(row) for row in rows],
    )


@router.post("/consume", response_model=ConsumeResponse)
def consume(
    payload: ConsumeRequest,
    db: Session = Depends(get_db),
) -> ConsumeResponse:
    """Send-service entry point: spend one banked send, or say why not."""
    ok, quota_after, reason = service.consume_quota_with_reason(
        db, payload.member_id, payload.template_id
    )
    return ConsumeResponse(consumed=ok, quota_after=quota_after, reason=reason)


@router.get("/templates")
def list_templates() -> dict:
    return {
        "max_quota_per_template": MAX_QUOTA_PER_TEMPLATE,
        "templates": [
            {"template_id": t.template_id, "scene": t.scene, "title": t.title}
            for t in TEMPLATES
        ],
        "triggers": sorted(TRIGGERS),
    }


@admin_router.get("/stats")
def stats(
    db: Session = Depends(get_db),
) -> dict:
    """Management report: authorization rate per trigger point."""
    return {"rows": service.authorization_rate(db)}

