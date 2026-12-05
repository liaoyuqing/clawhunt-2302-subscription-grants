"""Authorization-rate statistic and the shared business columns."""
from __future__ import annotations

import uuid

from app import service

ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")


def test_rate_is_accept_over_accept_plus_reject(session, fresh_member):
    member = fresh_member
    for result, count in (("accept", 3), ("reject", 1)):
        for _ in range(count):
            service.record_callback(
                session,
                member_id=member,
                org_id=ORG,
                site_id=None,
                trigger="handoff_submit",
                items=[("tpl_handoff_ok", result)],
                always_rejected=False,
            )
    rows = service.authorization_rate(session, org_id=ORG)
    row = [r for r in rows if r["trigger"] == "handoff_submit"][0]
    assert row["accept_count"] >= 3
    assert row["reject_count"] >= 1
    assert row["authorization_rate"] == round(row["accept_count"] / (row["accept_count"] + row["reject_count"]), 4)


def test_ban_and_filter_do_not_enter_the_denominator(session, fresh_member):
    member = fresh_member
    before = {r["trigger"]: (r["accept_count"], r["reject_count"]) for r in service.authorization_rate(session)}
    for result in ("ban", "filter"):
        service.record_callback(
            session, member_id=member, org_id=ORG, site_id=None,
            trigger="settings", items=[("tpl_settings_ack", result)], always_rejected=False,
        )
    after = {r["trigger"]: (r["accept_count"], r["reject_count"]) for r in service.authorization_rate(session)}
    assert after == before, "ban / filter must not move any accept or reject counter"


def test_grant_row_has_all_shared_columns(session, fresh_member):
    service.record_callback(
        session, member_id=fresh_member, org_id=ORG, site_id=None,
        trigger="signup_submit", items=[("tpl_signup_ok", "accept")], always_rejected=False,
    )
    grant = service.get_grant(session, fresh_member, "tpl_signup_ok")
    for column in (
        "id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at",
        "member_id", "template_id", "scene", "quota",
        "accept_count", "reject_count", "always_rejected",
        "last_accepted_at", "last_rejected_at",
    ):
        assert hasattr(grant, column), column
    assert grant.deleted_at is None
    assert grant.created_at is not None
    assert grant.updated_at is not None


def test_bad_member_header_is_400(client):
    resp = client.get("/api/mini/subscriptions/grants", headers={"X-Member-Id": "not-a-uuid"})
    assert resp.status_code == 400


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}

