"""Runtime configuration. Every value comes from an environment variable."""
from __future__ import annotations

import os

DEFAULT_DATABASE_URL = "sqlite+pysqlite:///./mini_subscriptions.db"
DEFAULT_ORG_ID = "11111111-1111-4111-8111-111111111111"
DEFAULT_MEMBER_ID = "22222222-2222-4222-8222-222222222222"


def database_url() -> str:
    """DSN of the business database (PostgreSQL in production, SQLite in tests)."""
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL).strip()


def default_org_id() -> str:
    return os.environ.get("MINI_DEFAULT_ORG_ID", DEFAULT_ORG_ID).strip()


def default_member_id() -> str:
    return os.environ.get("MINI_DEMO_MEMBER_ID", DEFAULT_MEMBER_ID).strip()

