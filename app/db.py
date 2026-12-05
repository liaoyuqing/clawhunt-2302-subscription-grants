"""Engine and session factory helpers."""
from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from . import config

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def make_engine(url: str | None = None) -> Engine:
    """Build an engine with the pragmas this service relies on.

    SQLite is the local/test backend: ``busy_timeout`` plus WAL keeps the
    concurrent writers of the composition test from failing on a lock timeout.
    PostgreSQL needs neither pragma; the connection string is used as given.
    """
    target = url or config.database_url()
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if target.startswith("sqlite"):
        # isolation_level=None keeps pysqlite from opening an implicit
        # transaction; SQLAlchemy then drives BEGIN itself, which lets us emit
        # BEGIN IMMEDIATE (see below).
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": 30.0,
            "isolation_level": None,
        }
    engine = create_engine(target, **kwargs)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        @event.listens_for(engine, "begin")
        def _sqlite_begin_immediate(conn):
            # Take the write lock up front. A deferred transaction that starts
            # as a reader and upgrades to a writer fails with "database is
            # locked" instead of waiting, which breaks concurrent accepts.
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)
    return _session_factory


def get_db():
    """FastAPI dependency: one session per request."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()
