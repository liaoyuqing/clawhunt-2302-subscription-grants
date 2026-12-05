"""ORM models for the subscription grant ledger."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class SubscriptionGrant(Base):
    """One row per (member, template): the remaining send budget of that template."""

    __tablename__ = "subscription_grants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    scene: Mapped[str] = mapped_column(String(64), nullable=False)
    quota: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    accept_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reject_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    always_rejected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    last_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("member_id", "template_id", name="uq_subscription_grants_member_template"),
        CheckConstraint("quota >= 0", name="ck_subscription_grants_quota_non_negative"),
        CheckConstraint(
            "accept_count >= 0 AND reject_count >= 0",
            name="ck_subscription_grants_counters_non_negative",
        ),
        Index("ix_subscription_grants_member_scene", "member_id", "scene"),
    )


class SubscriptionGrantEvent(Base):
    """Append-only log of every callback item; also the idempotency ledger."""

    __tablename__ = "subscription_grant_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    grant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("subscription_grants.id", ondelete="CASCADE"), nullable=False
    )
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    scene: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_point: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    quota_after: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "member_id", "request_id", "template_id",
            name="uq_subscription_grant_events_idempotency",
        ),
        Index("ix_subscription_grant_events_trigger_created", "trigger_point", "created_at"),
        CheckConstraint(
            "result IN ('accept', 'reject', 'ban', 'filter')",
            name="ck_subscription_grant_events_result",
        ),
    )

