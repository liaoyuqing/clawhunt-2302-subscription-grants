"""AC1: accept adds one send; the per-template bank stops growing at 20."""
from __future__ import annotations

import uuid

import pytest

from app import service
from app.registry import MAX_QUOTA_PER_TEMPLATE

TPL = "tpl_ticket_remind"


def _accept(session, member_id, request_id=None):
    return service.record_callback(
        session,
        member_id=member_id,
        org_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        site_id=None,
        trigger="ticket_reminder",
        items=[(TPL, "accept")],
        always_rejected=False,
        request_id=request_id,
    )


def test_accept_adds_exactly_one_send(session, fresh_member):
    for expected in (1, 2, 3):
        _accept(session, fresh_member)
        grant = service.get_grant(session, fresh_member, TPL)
        assert grant is not None
        assert int(grant.quota) == expected
        assert int(grant.accept_count) == expected
        assert grant.last_accepted_at is not None


def test_quota_stops_at_twenty(session, fresh_member):
    observed = []
    for _ in range(MAX_QUOTA_PER_TEMPLATE + 5):
        _accept(session, fresh_member)
        grant = service.get_grant(session, fresh_member, TPL)
        observed.append(int(grant.quota))
    assert observed[:20] == list(range(1, 21))
    assert observed[19:] == [20] * 6, observed[19:]
    grant = service.get_grant(session, fresh_member, TPL)
    assert int(grant.quota) == MAX_QUOTA_PER_TEMPLATE
    assert int(grant.accept_count) == MAX_QUOTA_PER_TEMPLATE + 5


def test_cap_boundary_is_exactly_twenty(session, fresh_member):
    for _ in range(19):
        _accept(session, fresh_member)
    grant = service.get_grant(session, fresh_member, TPL)
    assert int(grant.quota) == 19
    result = _accept(session, fresh_member)
    assert result["applied"][0]["quota_after"] == 20
    assert result["applied"][0]["capped"] is False
    result = _accept(session, fresh_member)
    assert result["applied"][0]["quota_after"] == 20
    assert result["applied"][0]["capped"] is True


def test_reject_does_not_change_quota(session, fresh_member):
    _accept(session, fresh_member)
    service.record_callback(
        session,
        member_id=fresh_member,
        org_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        site_id=None,
        trigger="ticket_reminder",
        items=[(TPL, "reject")],
        always_rejected=False,
    )
    grant = service.get_grant(session, fresh_member, TPL)
    assert int(grant.quota) == 1
    assert int(grant.accept_count) == 1
    assert int(grant.reject_count) == 1
    assert grant.last_rejected_at is not None


def test_ban_and_filter_are_log_only(session, fresh_member):
    for result in ("ban", "filter"):
        service.record_callback(
            session,
            member_id=fresh_member,
            org_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
            site_id=None,
            trigger="ticket_reminder",
            items=[(TPL, result)],
            always_rejected=False,
        )
    grant = service.get_grant(session, fresh_member, TPL)
    assert grant is None, "ban/filter must not create a grant row"


def test_replay_of_same_request_id_is_idempotent(session, fresh_member):
    request_id = str(uuid.uuid4())
    first = _accept(session, fresh_member, request_id)
    second = _accept(session, fresh_member, request_id)
    assert first["duplicate_request"] is False
    assert second["duplicate_request"] is True
    assert second["applied"] == []
    grant = service.get_grant(session, fresh_member, TPL)
    assert int(grant.quota) == 1, "a replayed callback must not bank a second send"
    assert int(grant.accept_count) == 1


def test_batch_with_mixed_results_applies_only_decisions(session, fresh_member):
    result = service.record_callback(
        session,
        member_id=fresh_member,
        org_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        site_id=None,
        trigger="settings",
        items=[
            ("tpl_settings_ack", "accept"),
            ("tpl_butler_reply", "reject"),
            ("tpl_post_audit", "ban"),
        ],
        always_rejected=False,
    )
    assert [row["template_id"] for row in result["applied"]] == [
        "tpl_settings_ack",
        "tpl_butler_reply",
    ]
    assert result["ignored"] == ["tpl_post_audit"]

