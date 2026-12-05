"""AC3: quota=3, five concurrent consume_quota calls, exactly three win."""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import service

ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")
TPL = "tpl_butler_reply"


def test_five_concurrent_consumers_on_quota_three(engine, session_factory, fresh_member):
    member = fresh_member
    with session_factory() as setup:
        service.seed_grant(
            setup, member_id=member, template_id=TPL, quota=3, org_id=ORG
        )
    barrier = threading.Barrier(5)

    def worker() -> bool:
        with session_factory() as s:
            barrier.wait(timeout=10)
            return service.consume_quota(s, member, TPL)

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _i: worker(), range(5)))

    assert results.count(True) == 3, results
    assert results.count(False) == 2, results
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == 0


def test_quota_never_goes_negative(session_factory, fresh_member):
    member = fresh_member
    with session_factory() as setup:
        service.seed_grant(
            setup, member_id=member, template_id=TPL, quota=2, org_id=ORG
        )
    barrier = threading.Barrier(8)

    def worker() -> bool:
        with session_factory() as s:
            barrier.wait(timeout=10)
            return service.consume_quota(s, member, TPL)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _i: worker(), range(8)))
    assert results.count(True) == 2, results
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == 0


def test_consume_on_empty_quota_returns_false(session_factory, fresh_member):
    member = fresh_member
    with session_factory() as setup:
        service.seed_grant(
            setup, member_id=member, template_id=TPL, quota=0, org_id=ORG
        )
    with session_factory() as s:
        assert service.consume_quota(s, member, TPL) is False
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == 0


def test_consume_unknown_pair_returns_false(session_factory, fresh_member):
    with session_factory() as s:
        assert service.consume_quota(s, fresh_member, TPL) is False


def test_consume_then_get_shows_decrement(client, session, fresh_member):
    member = str(fresh_member)
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "butler_chat", "results": [{"template_id": TPL, "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 200
    assert resp.json()["applied"][0]["quota_after"] == 1
    ok = client.post(
        "/api/mini/subscriptions/consume",
        json={"member_id": member, "template_id": TPL},
    )
    assert ok.status_code == 200
    assert ok.json() == {"consumed": True, "quota_after": 0, "reason": None}
    again = client.post(
        "/api/mini/subscriptions/consume",
        json={"member_id": member, "template_id": TPL},
    )
    assert again.json()["consumed"] is False
    assert again.json()["reason"] == "quota_exhausted"

