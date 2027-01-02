from __future__ import annotations

import os
import sqlite3
from functools import cache
from hashlib import md5
from pathlib import Path

import pytest
from hypothesis import settings
from sqlalchemy import Engine, create_engine
from sqlalchemy.schema import CreateSchema, DropSchema

import db

REAL_DATA_DIR = db.DATA_DIR.resolve()

POSTGRES_URL = os.getenv("PHR_TEST_POSTGRES_URL", "")

settings.register_profile("every-change", derandomize=True, max_examples=25, deadline=None, database=None)
settings.register_profile("every-night", max_examples=400, deadline=None, database=None)
settings.load_profile("every-change")


def _is_real_data_path(database: object) -> bool:
    if not isinstance(database, (str, Path)):
        return False
    text = str(database)
    if text == ":memory:" or text.startswith("file::memory:"):
        return False
    try:
        resolved = Path(text).resolve()
    except (OSError, ValueError):
        return False
    try:
        resolved.relative_to(REAL_DATA_DIR)
    except ValueError:
        return False
    return True


_postgres_engines: list[tuple[str, Engine]] = []


@cache
def _postgres_admin() -> Engine:
    return create_engine(POSTGRES_URL, pool_size=1)


@cache
def _postgres_engine(target: str) -> Engine:
    schema = f"t{md5(target.removeprefix('file:').partition('?')[0].encode()).hexdigest()}"
    with _postgres_admin().begin() as connection:
        connection.execute(CreateSchema(schema, if_not_exists=True))
    options = f"-csearch_path={schema} -clock_timeout={db.DATABASE_BUSY_TIMEOUT_MS}"
    engine = create_engine(POSTGRES_URL, connect_args={"options": options}, pool_size=1)
    _postgres_engines.append((schema, engine))
    return engine


@pytest.fixture(autouse=True)
def guard_real_database(tmp_path, monkeypatch, request):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "phr.db")

    if POSTGRES_URL:
        if request.node.get_closest_marker("sqlite_only"):
            pytest.skip("about SQLite files")
        monkeypatch.setattr(db, "_engine", _postgres_engine)

    real_connect = sqlite3.connect

    def guarded_connect(database, *args, **kwargs):
        if POSTGRES_URL:
            pytest.skip("opens a SQLite file itself, so it says nothing about PostgreSQL")
        if _is_real_data_path(database):
            raise AssertionError(f"{request.node.nodeid} attempted to open the real database at {database!r}. Tests must use tmp_path (see tests/AGENTS.md).")
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", guarded_connect)
    yield
    for _, engine in _postgres_engines:
        engine.dispose()
    for schema in {schema for schema, _ in _postgres_engines}:
        with _postgres_admin().begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
    _postgres_engines.clear()
    _postgres_engine.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def real_data_dir_untouched():
    existed = REAL_DATA_DIR.exists()
    yield
    if not existed and REAL_DATA_DIR.exists():
        raise AssertionError(f"The test suite created {REAL_DATA_DIR}. Tests must use temporary database paths (see tests/AGENTS.md).")
