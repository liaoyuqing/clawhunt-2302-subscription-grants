"""Domain functions: grant upsert, atomic quota consumption, authorization stats."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import SubscriptionGrant, SubscriptionGrantEvent
from .registry import MAX_QUOTA_PER_TEMPLATE, scene_of, scene_for_trigger

log = logging.getLogger("mini.subscriptions")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _grant_stmt(member_id: uuid.UUID, template_id: str):
    return select(SubscriptionGrant).where(
        SubscriptionGrant.member_id == member_id,
        SubscriptionGrant.template_id == template_id,
        SubscriptionGrant.deleted_at.is_(None),
    )


def get_grant(session: Session, member_id: uuid.UUID, template_id: str) -> SubscriptionGrant | None:
    return session.execute(_grant_stmt(member_id, template_id)).scalar_one_or_none()


def _ensure_grant(
    session: Session,
    *,
    member_id: uuid.UUID,
    template_id: str,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    scene: str,
    created_by: uuid.UUID | None,
) -> SubscriptionGrant:
    """Return the member/template grant row, creating it on first sight.

    Two requests may race on the insert; the loser hits the unique constraint
    and re-reads the row the winner committed.
    """
    grant = get_grant(session, member_id, template_id)
    if grant is not None:
        return grant
    grant = SubscriptionGrant(
        member_id=member_id,
        template_id=template_id,
        org_id=org_id,
        site_id=site_id,
        scene=scene,
        quota=0,
        accept_count=0,
        reject_count=0,
        always_rejected=False,
        created_by=created_by,
        updated_at=_now(),
    )
    savepoint = session.begin_nested()
    try:
        session.add(grant)
        session.flush()
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        grant = get_grant(session, member_id, template_id)
        if grant is None:
            raise
    return grant


def apply_accept(
    session: Session,
    grant: SubscriptionGrant,
    *,
    trigger: str,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    request_id: str | None,
    created_by: uuid.UUID | None,
) -> tuple[int, int, bool]:
    """Bank one send for an accepted template. Returns (before, after, capped).

    The increment is a single UPDATE with ``least(quota + 1, 20)`` so the
    20-send ceiling cannot be exceeded even if accepts arrive concurrently.
    """
    now = _now()
    before = int(grant.quota)
    stmt = (
        update(SubscriptionGrant)
        .where(SubscriptionGrant.id == grant.id)
        .values(
            quota=case(
                (SubscriptionGrant.quota < MAX_QUOTA_PER_TEMPLATE, SubscriptionGrant.quota + 1),
                else_=MAX_QUOTA_PER_TEMPLATE,
            ),
            accept_count=SubscriptionGrant.accept_count + 1,
            last_accepted_at=now,
            updated_at=now,
        )
        .returning(SubscriptionGrant.quota)
    )
    after = int(session.execute(stmt).scalar_one())
    session.add(
        SubscriptionGrantEvent(
            org_id=org_id,
            site_id=site_id,
            grant_id=grant.id,
            member_id=grant.member_id,
            template_id=grant.template_id,
            scene=grant.scene,
            trigger_point=trigger,
            result="accept",
            quota_after=after,
            request_id=request_id,
            created_by=created_by,
        )
    )
    session.flush()
    session.expire(grant)
    return before, after, after == before


def apply_reject(
    session: Session,
    grant: SubscriptionGrant,
    *,
    trigger: str,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    request_id: str | None,
    created_by: uuid.UUID | None,
) -> None:
    now = _now()
    quota_now = int(grant.quota)
    session.execute(
        update(SubscriptionGrant)
        .where(SubscriptionGrant.id == grant.id)
        .values(
            reject_count=SubscriptionGrant.reject_count + 1,
            last_rejected_at=now,
            updated_at=now,
        )
    )
    session.add(
        SubscriptionGrantEvent(
            org_id=org_id,
            site_id=site_id,
            grant_id=grant.id,
            member_id=grant.member_id,
            template_id=grant.template_id,
            scene=grant.scene,
            trigger_point=trigger,
            result="reject",
            quota_after=quota_now,
            request_id=request_id,
            created_by=created_by,
        )
    )
    session.flush()
    session.expire(grant)


def mark_always_rejected(session: Session, grant: SubscriptionGrant, flag: bool = True) -> None:
    """The client reports ``always_rejected`` (the never-ask-again switch)."""
    session.execute(
        update(SubscriptionGrant)
        .where(SubscriptionGrant.id == grant.id)
        .values(always_rejected=flag, updated_at=_now())
    )
    session.expire(grant)


def _event_exists(session: Session, member_id: uuid.UUID, request_id: str | None, template_id: str) -> bool:
    if not request_id:
        return False
    found = session.execute(
        select(SubscriptionGrantEvent.id).where(
            SubscriptionGrantEvent.member_id == member_id,
            SubscriptionGrantEvent.request_id == request_id,
            SubscriptionGrantEvent.template_id == template_id,
        )
    ).first()
    return found is not None


def _apply_item(
    session: Session,
    *,
    member_id: uuid.UUID,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    trigger: str,
    template_id: str,
    result: str,
    request_id: str | None,
    created_by: uuid.UUID | None,
) -> dict | None:
    """Apply one callback element inside a savepoint.

    Returns the summary row, or ``None`` when this element lost an idempotency
    race against a concurrent replay of the same request id. The savepoint keeps
    the failure from poisoning the rest of the batch.
    """
    for attempt in (0, 1):
        savepoint = session.begin_nested()
        try:
            if attempt == 1 and _event_exists(session, member_id, request_id, template_id):
                savepoint.rollback()
                return None
            grant = _ensure_grant(
                session,
                member_id=member_id,
                template_id=template_id,
                org_id=org_id,
                site_id=site_id,
                scene=scene_of(template_id),
                created_by=created_by,
            )
            scene = grant.scene
            quota_before: int | None = None
            quota_after: int | None = None
            capped = False
            if result == "accept":
                quota_before, quota_after, capped = apply_accept(
                    session,
                    grant,
                    trigger=trigger,
                    org_id=org_id,
                    site_id=site_id,
                    request_id=request_id,
                    created_by=created_by,
                )
            else:
                apply_reject(
                    session,
                    grant,
                    trigger=trigger,
                    org_id=org_id,
                    site_id=site_id,
                    request_id=request_id,
                    created_by=created_by,
                )
                quota_after = int(grant.quota)
                quota_before = quota_after
            savepoint.commit()
            return {
                "template_id": template_id,
                "scene": scene,
                "result": result,
                "quota_before": quota_before,
                "quota_after": quota_after,
                "capped": capped,
                "duplicate": False,
            }
        except IntegrityError:
            savepoint.rollback()
            log.warning(
                "subscription callback race member=%s template=%s request=%s attempt=%s",
                member_id, template_id, request_id, attempt,
            )
    return None


def record_callback(
    session: Session,
    *,
    member_id: uuid.UUID,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    trigger: str,
    items: Sequence[tuple[str, str]],
    always_rejected: bool,
    request_id: str | None = None,
    created_by: uuid.UUID | None = None,
) -> dict:
    """Apply one requestSubscribeMessage callback batch.

    Idempotent per ``(member_id, request_id, template_id)``: replaying the same
    callback (wx re-delivers, the client retries, two devices flush at once)
    leaves the counters untouched. ``ban`` / ``filter`` are audit-log only -
    WeChat blocked the dialog, the member did not decide anything, so no
    counter moves and no grant row is created.
    """
    applied: list[dict] = []
    ignored: list[str] = []
    duplicates: list[str] = []

    for template_id, result in items:
        if _event_exists(session, member_id, request_id, template_id):
            duplicates.append(template_id)
            ignored.append(template_id)
            log.info(
                "subscription callback duplicate member=%s template=%s request=%s",
                member_id, template_id, request_id,
            )
            continue

        if result in ("ban", "filter"):
            log.info(
                "subscription callback %s member=%s template=%s trigger=%s request=%s",
                result, member_id, template_id, trigger, request_id,
            )
            ignored.append(template_id)
            continue

        row = _apply_item(
            session,
            member_id=member_id,
            org_id=org_id,
            site_id=site_id,
            trigger=trigger,
            template_id=template_id,
            result=result,
            request_id=request_id,
            created_by=created_by,
        )
        if row is None:
            duplicates.append(template_id)
            ignored.append(template_id)
        else:
            applied.append(row)

    if always_rejected:
        for template_id, _result in items:
            grant = get_grant(session, member_id, template_id)
            if grant is not None:
                mark_always_rejected(session, grant, True)

    session.commit()

    return {
        "member_id": member_id,
        "trigger": trigger,
        "applied": applied,
        "ignored": ignored,
        "duplicate_request": bool(duplicates),
    }


def list_grants(
    session: Session,
    member_id: uuid.UUID,
    *,
    trigger: str | None = None,
    scene: str | None = None,
) -> list[SubscriptionGrant]:
    stmt = select(SubscriptionGrant).where(
        SubscriptionGrant.member_id == member_id,
        SubscriptionGrant.deleted_at.is_(None),
    )
    if scene is not None:
        stmt = stmt.where(SubscriptionGrant.scene == scene)
    elif trigger is not None:
        stmt = stmt.where(SubscriptionGrant.scene == scene_for_trigger(trigger))
    stmt = stmt.order_by(SubscriptionGrant.scene, SubscriptionGrant.template_id)
    return list(session.execute(stmt).scalars().all())


def consume_quota(session: Session, member_id: uuid.UUID, template_id: str) -> bool:
    """Atomically spend one banked send; returns whether it succeeded.

    The whole decision is one statement - ``UPDATE subscription_grants SET
    quota = quota - 1 WHERE member_id = ... AND template_id = ... AND quota > 0``
    - so N concurrent callers can never drive the row below zero: exactly as
    many callers as the quota allows see rowcount 1. PostgreSQL evaluates that
    predicate under a row lock (READ COMMITTED re-checks the updated row), so
    the losers match 0 rows on the re-checked version.
    """
    result = session.execute(
        update(SubscriptionGrant)
        .where(
            SubscriptionGrant.member_id == member_id,
            SubscriptionGrant.template_id == template_id,
            SubscriptionGrant.quota > 0,
            SubscriptionGrant.deleted_at.is_(None),
        )
        .values(quota=SubscriptionGrant.quota - 1, updated_at=_now())
    )
    if result.rowcount != 1:
        session.rollback()
        return False
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        log.warning("consume_quota commit conflict member=%s template=%s", member_id, template_id)
        return False
    return True


def consume_quota_with_reason(
    session: Session, member_id: uuid.UUID, template_id: str
) -> tuple[bool, int | None, str | None]:
    """Same as :func:`consume_quota` but explains a refusal to the HTTP layer."""
    grant = get_grant(session, member_id, template_id)
    if grant is None:
        return False, None, "grant_not_found"
    if int(grant.quota) <= 0:
        session.rollback()
        return False, 0, "quota_exhausted"
    ok = consume_quota(session, member_id, template_id)
    if not ok:
        remaining = get_grant(session, member_id, template_id)
        return False, (int(remaining.quota) if remaining else None), "quota_exhausted"
    after = get_grant(session, member_id, template_id)
    return True, (int(after.quota) if after else None), None


def authorization_rate(session: Session, *, org_id: uuid.UUID | None = None) -> list[dict]:
    """Management statistic: accept / (accept + reject) per trigger point.

    ``ban`` / ``filter`` never reach the counters, so they stay out of the
    denominator - WeChat blocked the dialog, the member did not refuse.
    """
    accept_flag = case((SubscriptionGrantEvent.result == "accept", 1), else_=0)
    reject_flag = case((SubscriptionGrantEvent.result == "reject", 1), else_=0)
    stmt = (
        select(
            SubscriptionGrantEvent.trigger_point,
            func.coalesce(func.sum(accept_flag), 0),
            func.coalesce(func.sum(reject_flag), 0),
        )
        .where(SubscriptionGrantEvent.result.in_(("accept", "reject")))
        .group_by(SubscriptionGrantEvent.trigger_point)
    )
    rows = session.execute(stmt).all()
    out: list[dict] = []
    for trigger, accepts, rejects in rows:
        accepts = int(accepts or 0)
        rejects = int(rejects or 0)
        total = accepts + rejects
        out.append(
            {
                "trigger": trigger,
                "accept_count": accepts,
                "reject_count": rejects,
                "total_decided": total,
                "authorization_rate": round(accepts / total, 4) if total else None,
            }
        )
    out.sort(key=lambda item: item["trigger"])
    return out


def seed_grant(
    session: Session,
    *,
    member_id: uuid.UUID,
    template_id: str,
    quota: int,
    org_id: uuid.UUID,
    scene: str | None = None,
) -> SubscriptionGrant:
    """Test/fixture helper: force the quota of one member/template pair."""
    grant = _ensure_grant(
        session,
        member_id=member_id,
        template_id=template_id,
        org_id=org_id,
        site_id=None,
        scene=scene or scene_of(template_id),
        created_by=None,
    )
    session.execute(
        update(SubscriptionGrant)
        .where(SubscriptionGrant.id == grant.id)
        .values(quota=quota, updated_at=_now())
    )
    session.commit()
    session.expire_all()
    refreshed = get_grant(session, member_id, template_id)
    assert refreshed is not None
    return refreshed