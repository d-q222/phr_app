"""Bring a user's database file up to the current schema without risking what is in it.

There is no operator on a user's machine, so the file is never edited in place:

1. back the file up next to itself, in ``backups/``;
2. convert a separate working copy;
3. check that every record in the copy reads exactly as it did before;
4. swap the copy in. Any failure before this step leaves the original as it was.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine
from sqlalchemy.pool import NullPool

from backend import typed_values
from backend.models import Base

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


class UpgradeError(RuntimeError):
    """The file could not be upgraded. It has not been changed."""


def _config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.attributes["connection"] = connection
    return config


@lru_cache(maxsize=1)
def _revisions() -> tuple[str, frozenset[str]]:
    script = ScriptDirectory.from_config(_config())
    return script.get_current_head(), frozenset(revision.revision for revision in script.walk_revisions())


def create_missing_tables(connection: Connection) -> None:
    """Create whatever the current schema has and this database lacks; mark a new one as current."""
    Base.metadata.create_all(connection)
    context = MigrationContext.configure(connection)
    if context.get_current_revision() is None:
        context.stamp(ScriptDirectory.from_config(_config()), "head")


def _tables(connection: sqlite3.Connection) -> list[str]:
    query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    return [row[0] for row in connection.execute(query)]


def _records(connection: sqlite3.Connection) -> dict[str, dict[int, dict]]:
    """Every record as its source wrote it. A blank and a missing value read the same."""
    connection.row_factory = sqlite3.Row
    records = {}
    for table in _tables(connection):
        if table != "alembic_version":
            rows = (typed_values.as_written(dict(row)) for row in connection.execute(f'SELECT * FROM "{table}"'))
            records[table] = {
                row["id"]: {key: value for key, value in row.items() if value is not None and str(value).strip()} for row in rows
            }
    return records


def _copy(source: sqlite3.Connection, target: Path) -> None:
    """Copy through SQLite, which includes anything a plain file copy could miss."""
    with closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise UpgradeError(f"The copy at {target} failed its integrity check.")


def _convert(path: Path) -> None:
    engine = create_engine(f"sqlite:///{path}", poolclass=NullPool)
    with engine.begin() as connection:
        command.upgrade(_config(connection), "head")


def _check_nothing_changed(before: sqlite3.Connection, path: Path) -> None:
    with closing(sqlite3.connect(path)) as after:
        old, new = _records(before), _records(after)
        for table, records in old.items():
            if new.get(table) != records:
                raise UpgradeError(f"Records in {table} did not survive the upgrade unchanged.")
        if len(after.execute("PRAGMA foreign_key_check").fetchall()) > len(before.execute("PRAGMA foreign_key_check").fetchall()):
            raise UpgradeError("Records lost their profile in the upgrade.")


def upgrade_file(path: Path, busy_timeout_ms: int) -> Path | None:
    """Upgrade one SQLite file if it needs it, and return where its backup was written."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    head, known = _revisions()
    with closing(sqlite3.connect(path, timeout=busy_timeout_ms / 1_000)) as original:
        tables = _tables(original)
        if not tables:
            return None
        row = original.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        current = row[0] if row else None
        if current == head:
            return None
        if current is not None and current not in known:
            raise UpgradeError("This file was saved by a newer version of the app. Update the app to open it.")

        original.execute("BEGIN IMMEDIATE")  # nobody else writes until the swap; reading is fine
        with closing(sqlite3.connect(path)) as reader:
            backup = path.parent / "backups" / f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}-before-{head}.db"
            backup.parent.mkdir(exist_ok=True)
            working = path.with_name(f"{path.name}.upgrading")
            working.unlink(missing_ok=True)
            try:
                _copy(reader, backup)
                _copy(reader, working)
                shutil.copymode(path, backup)
                shutil.copymode(path, working)
                _convert(working)
                _check_nothing_changed(reader, working)
            except UpgradeError:
                working.unlink(missing_ok=True)
                raise
            except Exception as exc:
                working.unlink(missing_ok=True)
                raise UpgradeError(f"The database could not be upgraded and was not changed. A backup is at {backup}.") from exc
        os.replace(working, path)
        return backup
