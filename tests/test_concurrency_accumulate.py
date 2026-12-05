"""Concurrent accepts must not lose increments, and the ceiling must hold."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from app import service
from app.registry import MAX_QUOTA_PER_TEMPLATE

ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")
TPL = "tpl_signup_ok"


def _accept_once(session_factory, member, barrier, request_id):
    with session_factory() as s:
        barrier.wait(timeout=20)
        return service.record_callback(
            s,
            member_id=member,
            org_id=ORG,
            site_id=None,
            trigger="signup_submit",
            items=[(TPL, "accept")],
            always_rejected=False,
            request_id=request_id,
        )


def test_ten_concurrent_accepts_bank_ten_sends(session_factory, fresh_member):
    member = fresh_member
    workers = 10
    barrier = threading.Barrier(workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_accept_once, session_factory, member, barrier, str(uuid.uuid4()))
            for _ in range(workers)
        ]
        for future in futures:
            future.result()
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == workers, "an accept was lost under concurrency"
        assert int(grant.accept_count) == workers


def test_concurrent_accepts_never_exceed_the_ceiling(session_factory, fresh_member):
    member = fresh_member
    workers = MAX_QUOTA_PER_TEMPLATE + 8
    barrier = threading.Barrier(workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_accept_once, session_factory, member, barrier, str(uuid.uuid4()))
            for _ in range(workers)
        ]
        for future in futures:
            future.result()
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == MAX_QUOTA_PER_TEMPLATE
        assert int(grant.accept_count) == workers


def test_duplicate_replay_under_concurrency_banks_once(session_factory, fresh_member):
    member = fresh_member
    request_id = str(uuid.uuid4())
    workers = 6
    barrier = threading.Barrier(workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_accept_once, session_factory, member, barrier, request_id)
            for _ in range(workers)
        ]
        for future in futures:
            future.result()
    with session_factory() as check:
        grant = service.get_grant(check, member, TPL)
        assert int(grant.quota) == 1, "the same request_id banked more than one send"
        assert int(grant.accept_count) == 1

