"""Shared fixtures. Set TEST_DATABASE_URL to run the suite on PostgreSQL."""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import make_engine
from app.main import create_app
from app.models import Base

MY_ORG = "11111111-1111-4111-8111-111111111111"


def _database_url(tmp_dir) -> str:
    env = os.environ.get("TEST_DATABASE_URL", "").strip()
    if env:
        return env
    return "sqlite+pysqlite:///" + str(tmp_dir / "grants-test.db").replace("\\", "/")


@pytest.fixture(scope="session")
def engine(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("db")
    url = _database_url(tmp_dir)
    eng = make_engine(url)
    if eng.dialect.name != "sqlite":
        Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    if eng.dialect.name == "sqlite":
        eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture()
def session(session_factory):
    s = session_factory()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture()
def fresh_member(engine, session_factory):
    """A member id nobody else in the suite uses."""
    return uuid.uuid4()


@pytest.fixture()
def client(engine, session_factory):
    app = create_app()

    def _override():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    from app.db import get_db

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

