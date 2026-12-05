"""Request and response payloads for the two mini-program endpoints."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .registry import CALLBACK_RESULTS, TRIGGERS, is_registered


class CallbackItem(BaseModel):
    """One element of the wx.requestSubscribeMessage callback array."""

    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(min_length=1, max_length=64)
    result: str = Field(min_length=1, max_length=16)

    @field_validator("result")
    @classmethod
    def _known_result(cls, value: str) -> str:
        if value not in CALLBACK_RESULTS:
            raise ValueError("result must be one of " + ", ".join(CALLBACK_RESULTS))
        return value

    @field_validator("template_id")
    @classmethod
    def _registered(cls, value: str) -> str:
        if not is_registered(value):
            raise ValueError("template_id is not in the template registry: " + value)
        return value


class GrantUpsertRequest(BaseModel):
    """Body of POST /api/mini/subscriptions/grants."""

    model_config = ConfigDict(extra="forbid")

    trigger: str = Field(min_length=1, max_length=32)
    results: list[CallbackItem] = Field(min_length=0, max_length=20)
    always_rejected: bool = False
    member_id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    request_id: str | None = Field(default=None, max_length=64)
    client_reported_at: datetime | None = None

    @field_validator("trigger")
    @classmethod
    def _known_trigger(cls, value: str) -> str:
        if value not in TRIGGERS:
            raise ValueError("trigger must be one of " + ", ".join(TRIGGERS))
        return value


class GrantView(BaseModel):
    """Per-template state as the mini program needs it to decide whether to ask again."""

    model_config = ConfigDict(from_attributes=True)

    template_id: str
    scene: str
    quota: int
    accept_count: int
    reject_count: int
    always_rejected: bool
    last_accepted_at: datetime | None
    last_rejected_at: datetime | None
    updated_at: datetime


class GrantUpsertApplied(BaseModel):
    template_id: str
    scene: str
    result: str
    quota_before: int
    quota_after: int
    capped: bool
    duplicate: bool


class GrantUpsertResponse(BaseModel):
    member_id: uuid.UUID
    trigger: str
    applied: list[GrantUpsertApplied]
    ignored: list[str]
    duplicate_request: bool


class GrantListResponse(BaseModel):
    member_id: uuid.UUID
    trigger: str | None = None
    scene: str | None = None
    items: list[GrantView]


class ConsumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member_id: uuid.UUID
    template_id: str = Field(min_length=1, max_length=64)


class ConsumeResponse(BaseModel):
    consumed: bool
    quota_after: int | None = None
    reason: str | None = None

