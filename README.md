# Mini-program subscription grants (one-shot message quota)

Subscription messages in a WeChat mini program can only be sent **once per accept**.
This service is the ledger for that: it accumulates a send budget when the member
accepts, spends it atomically when a notification is actually sent, and exposes the
per-scene budget so the mini program knows whether it is allowed to raise the
authorization dialog again.

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 in production and
SQLite for the local run. No third-party SDK, no outbound network call.

## 1. What is in here

```text
app/
  api.py        POST /api/mini/subscriptions/grants, GET the same path, POST .../consume
  service.py    record_callback, apply_accept/reject, consume_quota, authorization_rate
  models.py     subscription_grants, subscription_grant_events
  registry.py   template registry + trigger->scene map + the 20-send ceiling
  schemas.py    pydantic payloads (this is where an unknown template id becomes 422)
  db.py         engine/session helpers, SQLite pragmas, BEGIN IMMEDIATE
  main.py       app factory
migrations/     Alembic environment and 0001_subscription_grants
tests/          the acceptance suite (SQLite by default, PostgreSQL via env var)
scripts/        ac_demo.py, gen_evidence.py, reverse_controls.py
evidence/       real run logs (see section 6)
docs/checks/    per-AC logs and the machine readable ac-states rows
```

## 2. Data model

`subscription_grants` - one row per `(member_id, template_id)`, unique on that pair:

| column | type | note |
| --- | --- | --- |
| id, org_id, site_id | uuid | shared business columns required by the platform |
| member_id, template_id, scene | uuid / text | `scene` is the dialog group the template belongs to |
| quota | int, `CHECK quota >= 0` | sends still allowed for this template |
| accept_count, reject_count | int | every decision, not capped |
| always_rejected | bool | client-reported never-ask-again switch |
| last_accepted_at, last_rejected_at | timestamptz | |
| created_at, created_by, updated_at, deleted_at | | shared business columns, soft delete |

`subscription_grant_events` - append-only audit log, one row per callback element.
Its unique key `(member_id, request_id, template_id)` is the idempotency ledger: a
replayed callback violates the key before it can touch a counter.

## 3. Run it

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# local SQLite run
export DATABASE_URL="sqlite+pysqlite:///./mini_subscriptions.db"
python -m alembic -c alembic.ini upgrade head
python -m uvicorn app.main:app --port 8000        # or: python scripts/ac_demo.py
```

Against PostgreSQL set the DSN instead; `env.py` reads `DATABASE_URL` and nothing is
hardcoded:

```bash
export DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<database>"
python -m alembic -c alembic.ini upgrade head
```

## 4. Endpoints

### POST /api/mini/subscriptions/grants

Body is the `wx.requestSubscribeMessage` callback plus the trigger that raised it:

```json
{
  "trigger": "ticket_reminder",
  "results": [{"template_id": "tpl_ticket_remind", "result": "accept"}],
  "always_rejected": false,
  "member_id": null,
  "request_id": "client-generated-uuid"
}
```

* `accept` - `quota + 1` (hard ceiling 20 per template), `accept_count + 1`, `last_accepted_at`.
* `reject` - `reject_count + 1`, `last_rejected_at`; the quota does not move.
* `ban` / `filter` - audit log only; no counter, no row.
* `always_rejected: true` - stored on every template in the batch.
* unknown `template_id`, unknown `trigger`, unknown `result` token - **422** from request validation.
* same `(member_id, request_id, template_id)` again - the counters stay put and the
  response reports `duplicate_request: true` with the template listed in `ignored`.

Member identity comes from `member_id` in the body, else the `X-Member-Id` header
(the auth stub this ticket replaces), else a demo default.

### GET /api/mini/subscriptions/grants

`?trigger=...` or `?scene=...` narrows the list. Returns, per stored template:
`template_id`, `scene`, `quota`, `accept_count`, `reject_count`, `always_rejected`,
`last_accepted_at`, `last_rejected_at`, `updated_at`. That is everything the mini
program needs to decide whether to raise the dialog and what the notification
settings page should display.

### POST /api/mini/subscriptions/consume

Thin HTTP surface for the sending service: `{member_id, template_id}` ->
`{consumed, quota_after, reason}` where `reason` is `quota_exhausted` or
`grant_not_found`. The domain function behind it is `service.consume_quota`.

### GET /api/admin/subscriptions/stats

`[{trigger, accept_count, reject_count, total_decided, authorization_rate}]`,
rate = accept / (accept + reject). `ban` / `filter` never enter the denominator:
WeChat blocked the dialog, the member did not refuse anything.

## 5. Tests

```bash
python -m pytest                        # SQLite, 30 tests
TEST_DATABASE_URL="postgresql+psycopg://..." python -m pytest   # same suite on PG
```

| file | covers |
| --- | --- |
| `tests/test_ac1_quota_accumulate.py` | AC1: +1 per accept, ceiling 20, reject/ban/filter, idempotent replay |
| `tests/test_ac2_unknown_template.py` | AC2: unknown template/trigger/result -> 422, no row left behind |
| `tests/test_ac3_consume_concurrency.py` | AC3: quota 3 + 5 concurrent consumers -> exactly 3 wins |
| `tests/test_ac4_get_grants.py` | AC4: GET returns quota + always_rejected per scene |
| `tests/test_concurrency_accumulate.py` | concurrent accepts do not lose increments, ceiling holds, replay banks once |
| `tests/test_stats_and_headers.py` | authorization rate, shared business columns, header validation |

## 6. Evidence

| log | what it is |
| --- | --- |
| `evidence/alembic_upgrade_sqlite.log` | migration applied on SQLite |
| `evidence/alembic_upgrade_pg16.log` | the same migration on PostgreSQL 16.16 |
| `evidence/pytest_sqlite.log` | full suite, SQLite |
| `evidence/pytest_pg16.log` | full suite, PostgreSQL 16.16 |
| `evidence/ac_demo_sqlite.log` | live walkthrough of AC1-AC4, SQLite |
| `evidence/ac_demo_pg16.log` | live walkthrough of AC1-AC4, PostgreSQL |
| `docs/checks/ac-states.log` | machine readable rows: AC, check, expected, actual |
| `docs/checks/ac-states-pg16.log` | the same rows produced on PostgreSQL |
| `docs/checks/pytest_ac{1..4}_sqlite.log` | per-AC test run, SQLite |
| `docs/checks/pytest_ac{1..4}_pg16.log` | per-AC test run, PostgreSQL |
| `docs/checks/reverse-control-*.log` | five mutation controls, each expected to go red |

Regenerate everything with `python scripts/gen_evidence.py --label sqlite` (add
`TEST_DATABASE_URL` and `--label pg16` for PostgreSQL).

## 7. SQLite versus PostgreSQL

The tests run on both; the differences that matter in production:

1. **Uniqueness is the idempotency mechanism.** `uq_subscription_grant_events_idempotency`
   and `uq_subscription_grants_member_template` are real constraints in both engines,
   and the service treats a violation as "someone else already did this".
2. **`consume_quota` is one statement**: `UPDATE ... SET quota = quota - 1 WHERE ...
   AND quota > 0`. On PostgreSQL the row is locked and the predicate is re-checked
   against the updated version, so the losers match zero rows. No `SELECT`-then-`UPDATE`
   race, no advisory lock. A `RETURNING quota` variant is available if the caller wants
   the remaining budget in the same round trip.
3. **The 20-send ceiling** is `CASE WHEN quota < 20 THEN quota + 1 ELSE 20 END` inside
   that same `UPDATE`, so concurrent accepts cannot overshoot either.
4. **SQLite** is used for the local run only. It has no row-level locking, so the test
   engine opens write transactions with `BEGIN IMMEDIATE` (see `app/db.py`); without it
   a deferred transaction that upgrades from reader to writer returns "database is
   locked" rather than waiting. This is a test-harness concern, not a production one.
5. **Timestamps** are stored as `timestamptz` in PostgreSQL; the SQLite file stores
   naive datetimes. Nothing in the logic depends on the difference.

## 8. Integration points that are stubbed

* Member identity: `X-Member-Id` header / body field. Replace `_resolve_member` in
  `app/api.py` with the mini-program login session.
* Template registry: `app/registry.py` holds the seven template ids. Wire it to the
  WeChat template management table when that ticket lands.
* Sending: `consume_quota` is called by the notification sender. This ticket does not
  send anything; it only decides whether a send is allowed.
* `site_id` is accepted and stored but not used in any predicate yet.

## 9. Notes

* All test data is synthetic; no real member, company or template id is used.
* Configuration is read from environment variables only (`DATABASE_URL`,
  `MINI_DEFAULT_ORG_ID`, `MINI_DEMO_MEMBER_ID`).
* No outbound network calls, no telemetry, no third-party SDK.
