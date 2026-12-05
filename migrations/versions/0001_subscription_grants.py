"""subscription_grants and subscription_grant_events

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_grants",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.String(length=64), nullable=False),
        sa.Column("scene", sa.String(length=64), nullable=False),
        sa.Column("quota", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accept_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reject_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("always_rejected", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("member_id", "template_id", name="uq_subscription_grants_member_template"),
        sa.CheckConstraint("quota >= 0", name="ck_subscription_grants_quota_non_negative"),
        sa.CheckConstraint(
            "accept_count >= 0 AND reject_count >= 0",
            name="ck_subscription_grants_counters_non_negative",
        ),
    )
    op.create_index(
        "ix_subscription_grants_member_scene",
        "subscription_grants",
        ["member_id", "scene"],
    )

    op.create_table(
        "subscription_grant_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column(
            "grant_id",
            sa.Uuid(),
            sa.ForeignKey("subscription_grants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.String(length=64), nullable=False),
        sa.Column("scene", sa.String(length=64), nullable=False),
        sa.Column("trigger_point", sa.String(length=32), nullable=False),
        sa.Column("result", sa.String(length=16), nullable=False),
        sa.Column("quota_after", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.UniqueConstraint(
            "member_id", "request_id", "template_id",
            name="uq_subscription_grant_events_idempotency",
        ),
        sa.CheckConstraint(
            "result IN ('accept', 'reject', 'ban', 'filter')",
            name="ck_subscription_grant_events_result",
        ),
    )
    op.create_index(
        "ix_subscription_grant_events_trigger_created",
        "subscription_grant_events",
        ["trigger_point", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_subscription_grant_events_trigger_created", table_name="subscription_grant_events")
    op.drop_table("subscription_grant_events")
    op.drop_index("ix_subscription_grants_member_scene", table_name="subscription_grants")
    op.drop_table("subscription_grants")

