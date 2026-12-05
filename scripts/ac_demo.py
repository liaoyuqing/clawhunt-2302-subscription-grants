"""Live walkthrough of the four acceptance criteria against the configured database.

Writes docs/checks/ac-states.log (machine readable, one row per check) and exits
non-zero if any expected value differs from what the database actually returned.
Set TEST_DATABASE_URL to run it on PostgreSQL instead of the local SQLite file.
"""
from __future__ import annotations

import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import service  # noqa: E402
from app.db import get_db, make_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402
from app.registry import MAX_QUOTA_PER_TEMPLATE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LOG_NAME = "ac-states.log"


def _log_path() -> Path:
    return ROOT / "docs" / "checks" / LOG_NAME
ORG = "11111111-1111-4111-8111-111111111111"
TPL = "tpl_ticket_remind"

rows: list[tuple[str, str, str, str, str]] = []
failures: list[str] = []


def check(ac: str, item: str, expected, actual, evidence: str) -> None:
    expected_s = str(expected)
    actual_s = str(actual)
    rows.append((ac, item, expected_s, actual_s, evidence))
    if expected_s != actual_s:
        failures.append(f"{ac} {item}: expected {expected_s}, got {actual_s}")


def main() -> int:
    global LOG_NAME
    if "--label" in sys.argv:
        label = sys.argv[sys.argv.index("--label") + 1]
    else:
        label = ""
    if label and label != "sqlite":
        LOG_NAME = f"ac-states-{label}.log"
    url = os.environ.get("TEST_DATABASE_URL", "").strip() or (
        "sqlite+pysqlite:///" + str((ROOT / "demo.db")).replace("\\", "/")
    )
    backend = "postgresql" if url.startswith("postgresql") else "sqlite"
    engine = make_engine(url)
    if backend == "postgresql":
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    app = create_app()

    def _override():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    print(f"backend={backend}")
    print(f"max_quota_per_template={MAX_QUOTA_PER_TEMPLATE}")

    with TestClient(app) as client:
        # ---- AC1: accept accumulates, ceiling 20 -----------------------------
        member1 = str(uuid.uuid4())
        quotas = []
        for _ in range(MAX_QUOTA_PER_TEMPLATE + 3):
            resp = client.post(
                "/api/mini/subscriptions/grants",
                json={"trigger": "ticket_reminder",
                      "results": [{"template_id": TPL, "result": "accept"}]},
                headers={"X-Member-Id": member1},
            )
            assert resp.status_code == 200, resp.text
            quotas.append(resp.json()["applied"][0]["quota_after"])
        print("ac1 quota series:", quotas)
        check("AC1", "quota after first accept", 1, quotas[0], LOG_NAME)
        check("AC1", "quota after second accept", 2, quotas[1], LOG_NAME)
        check("AC1", "quota at the 19th accept", 19, quotas[18], LOG_NAME)
        check("AC1", "quota at the 20th accept", 20, quotas[19], LOG_NAME)
        check("AC1", "quota after the 23rd accept (ceiling holds)", 20, quotas[22], LOG_NAME)
        with factory() as s:
            grant = service.get_grant(s, uuid.UUID(member1), TPL)
            check("AC1", "persisted quota equals ceiling", 20, int(grant.quota), LOG_NAME)
            check(
                "AC1", "persisted accept_count still counts every accept",
                MAX_QUOTA_PER_TEMPLATE + 3, int(grant.accept_count), LOG_NAME,
            )
            check("AC1", "last_accepted_at is set", True, grant.last_accepted_at is not None, LOG_NAME)

        # ---- AC2: unknown template id is 422 --------------------------------
        member2 = str(uuid.uuid4())
        bad = client.post(
            "/api/mini/subscriptions/grants",
            json={"trigger": "ticket_reminder",
                  "results": [{"template_id": "tpl_not_registered", "result": "accept"}]},
            headers={"X-Member-Id": member2},
        )
        good = client.post(
            "/api/mini/subscriptions/grants",
            json={"trigger": "ticket_reminder",
                  "results": [{"template_id": TPL, "result": "accept"}]},
            headers={"X-Member-Id": member2},
        )
        print("ac2 unknown template status:", bad.status_code)
        check("AC2", "unknown template_id status", 422, bad.status_code, LOG_NAME)
        check("AC2", "known template_id status", 200, good.status_code, LOG_NAME)
        with factory() as s:
            check(
                "AC2", "rows created by the rejected request", 0,
                len(service.list_grants(s, uuid.UUID(member2))) - 1, LOG_NAME,
            )

        # ---- AC3: quota=3, five concurrent consumers, three wins ------------
        member3 = str(uuid.uuid4())
        with factory() as s:
            service.seed_grant(
                s, member_id=uuid.UUID(member3), template_id=TPL, quota=3,
                org_id=uuid.UUID(ORG),
            )
        barrier = threading.Barrier(5)
        order: list[str] = []
        lock = threading.Lock()

        def consume(idx: int) -> bool:
            with factory() as s:
                barrier.wait(timeout=10)
                ok = service.consume_quota(s, uuid.UUID(member3), TPL)
                with lock:
                    order.append(f"{idx}:{'ok' if ok else 'denied'}")
                return ok

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(consume, range(5)))
        print("ac3 consume results:", order)
        check("AC3", "successful consumes", 3, results.count(True), LOG_NAME)
        check("AC3", "refused consumes", 2, results.count(False), LOG_NAME)
        with factory() as s:
            grant = service.get_grant(s, uuid.UUID(member3), TPL)
            check("AC3", "remaining quota", 0, int(grant.quota), LOG_NAME)
            check("AC3", "never negative", True, int(grant.quota) >= 0, LOG_NAME)

        # ---- AC4: GET exposes quota + always_rejected per scene -------------
        member4 = str(uuid.uuid4())
        client.post(
            "/api/mini/subscriptions/grants",
            json={"trigger": "ticket_reminder",
                  "results": [{"template_id": TPL, "result": "accept"}]},
            headers={"X-Member-Id": member4},
        )
        client.post(
            "/api/mini/subscriptions/grants",
            json={"trigger": "post_publish",
                  "results": [{"template_id": "tpl_post_audit", "result": "reject"}],
                  "always_rejected": True},
            headers={"X-Member-Id": member4},
        )
        listing = client.get(
            "/api/mini/subscriptions/grants", headers={"X-Member-Id": member4}
        )
        items = {row["template_id"]: row for row in listing.json()["items"]}
        print("ac4 scenes:", {k: (v["quota"], v["always_rejected"]) for k, v in items.items()})
        check("AC4", "GET status", 200, listing.status_code, LOG_NAME)
        check("AC4", "ticket scene quota", 1, items[TPL]["quota"], LOG_NAME)
        check("AC4", "ticket scene always_rejected", False, items[TPL]["always_rejected"], LOG_NAME)
        check("AC4", "post scene quota", 0, items["tpl_post_audit"]["quota"], LOG_NAME)
        check("AC4", "post scene reject_count", 1, items["tpl_post_audit"]["reject_count"], LOG_NAME)
        check("AC4", "post scene always_rejected", True, items["tpl_post_audit"]["always_rejected"], LOG_NAME)
        check("AC4", "scene label of ticket template", "ticket", items[TPL]["scene"], LOG_NAME)

    log_path = _log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with log_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("# AC | check item | expected | actual | evidence file\n")
        fh.write(f"# generated {stamp} backend={backend}\n")
        for ac, item, expected, actual, evidence in rows:
            fh.write(f"{ac}|{item}|{expected}|{actual}|{evidence}\n")
    print(f"wrote {log_path.relative_to(ROOT)} rows={len(rows)} backend={backend} stamp={stamp}")
    if failures:
        for failure in failures:
            print("MISMATCH", failure)
        return 1
    print("AC DEMO OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
