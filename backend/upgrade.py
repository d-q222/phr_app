"""Bring a user's database file up to the current schema without risking what is in it.

There is no operator on a user's machine, so nothing is trusted to go right:

1. take the file's write lock, so a second copy of the app waits and then finds the work done;
2. back the file up, in ``backups/`` beside it;
3. convert it and check that every record reads exactly as it did in the backup;
4. commit. All of it is one SQLite transaction, so a failure, a crash or a full disk undoes it.
"""

from __future__ import annotations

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
from sqlalchemy import Connection, create_engine, inspect
from sqlalchemy.pool import NullPool

from backend import typed_values
from backend.models import Base

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


class UpgradeError(RuntimeError):
    """The file could not be upgraded. It has not been changed."""


def _config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    config.attributes["connection"] = connection
    return config


@lru_cache(maxsize=1)
def _revisions() -> tuple[str, frozenset[str]]:
    script = ScriptDirectory.from_config(_config())
    return script.get_current_head(), frozenset(revision.revision for revision in script.walk_revisions())


def is_current(connection: Connection) -> bool:
    if not {*Base.metadata.tables, "alembic_version"} <= set(inspect(connection).get_table_names()):
        return False
    return MigrationContext.configure(connection).get_current_revision() == _revisions()[0]


def create_missing_tables(connection: Connection) -> None:
    """Create whatever the current schema has and this database lacks; mark a new one as current."""
    Base.metadata.create_all(connection)
    context = MigrationContext.configure(connection)
    if context.get_current_revision() is None:
        context.stamp(ScriptDirectory.from_config(_config()), "head")


def _readable(text: bytes) -> str:
    """Old files can hold text saved as Latin-1, which would otherwise stop the whole file from opening."""
    try:
        return text.decode("utf-8")
    except UnicodeDecodeError:
        return text.decode("latin-1")


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _records(connection: sqlite3.Connection) -> dict[str, dict[int, dict]]:
    """Every record as its source wrote it. A blank and a missing value read the same."""
    records = {}
    for table in _tables(connection) & set(Base.metadata.tables):
        cursor = connection.execute(f'SELECT * FROM "{table}"')
        names = [column[0] for column in cursor.description]
        rows = (typed_values.as_written(dict(zip(names, row, strict=True))) for row in cursor)
        records[table] = {
            row["id"]: {key: value for key, value in row.items() if value is not None and str(value).strip()} for row in rows
        }
    return records


def _back_up(path: Path, head: str) -> Path:
    """Copy the file through SQLite, and give the copy its name only once it is known to be whole."""
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    stem = f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}-before-{head}"
    partial = folder / f"{path.stem}.partial"
    partial.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise UpgradeError("This file is damaged, so it was not upgraded. It has not been changed.")
        shutil.copymode(path, partial)
        backup, number = folder / f"{stem}.db", 1
        while backup.exists():
            number += 1
            backup = folder / f"{stem}-{number}.db"
        return partial.rename(backup)
    finally:
        partial.unlink(missing_ok=True)


def _convert(connection: Connection) -> None:
    command.upgrade(_config(connection), "head")


def _check_nothing_changed(backup: Path, converted: sqlite3.Connection) -> None:
    with closing(sqlite3.connect(backup)) as before:
        before.text_factory = _readable
        old, new = _records(before), _records(converted)
        for table, records in old.items():
            if new.get(table) != records:
                raise UpgradeError(f"Records in {table} did not survive the upgrade, so it was undone. The file was not changed.")
        orphans = [len(side.execute("PRAGMA foreign_key_check").fetchall()) for side in (before, converted)]
        if orphans[1] > orphans[0]:
            raise UpgradeError("Records lost their profile in the upgrade, so it was undone. The file was not changed.")


def _is_busy(error: Exception) -> bool:
    code = getattr(getattr(error, "orig", error), "sqlite_errorcode", 0) or 0
    return code & 0xFF in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}


def upgrade_file(path: Path, busy_timeout_ms: int) -> Path | None:
    """Upgrade one SQLite file if it needs it, and return where its backup was written."""
    path = path.resolve()
    if not path.exists() or path.stat().st_size == 0:
        return None
    head, known = _revisions()
    backup = None

    def connect() -> sqlite3.Connection:
        connection = sqlite3.connect(path, timeout=busy_timeout_ms / 1_000, isolation_level=None)
        connection.text_factory = _readable
        # Write to the file only at commit. Otherwise a big file waits out the timeout again for every
        # page it spills while something else is reading, and nobody can open the app meanwhile.
        connection.execute("PRAGMA cache_spill = OFF")
        return connection

    with create_engine("sqlite://", creator=connect, poolclass=NullPool).connect() as connection:
        try:
            # First the lock, then the version: another copy of the app may just have upgraded it.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            if not inspect(connection).get_table_names():
                return None
            current = MigrationContext.configure(connection).get_current_revision()
            if current == head:
                return None
            if current is not None and current not in known:
                raise UpgradeError("This file was saved by a newer version of the app. Update the app to open it.")
            backup = _back_up(path, head)
            _convert(connection)
            _check_nothing_changed(backup, connection.connection.driver_connection)
            connection.commit()
            return backup
        except Exception as error:
            connection.connection.driver_connection.rollback()  # after a failed commit, SQLAlchemy's own does nothing
            if backup and Path(f"{path}-journal").exists():
                # A full disk can stop SQLite undoing its work until the file is next opened.
                raise UpgradeError(
                    f"The upgrade could not finish, perhaps because the disk is full. Make room and open the app again. A full copy is in {backup}."
                ) from error
            if backup:
                backup.unlink(missing_ok=True)  # the file itself is still as it was
            if isinstance(error, UpgradeError) or _is_busy(error):
                raise
            raise UpgradeError("The database could not be upgraded. The file was not changed.") from error
