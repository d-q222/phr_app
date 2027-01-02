from __future__ import annotations

import operator
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from sqlalchemy import (
    Connection,
    Date,
    DateTime,
    Engine,
    Numeric,
    Text,
    create_engine,
    delete,
    event,
    false,
    func,
    insert,
    or_,
    select,
    text,
    true,
    type_coerce,
    update,
)
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.pool import NullPool

from backend import typed_values
from backend.models import MODELS, Base

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
DB_PATH = DATA_DIR / "phr.db"
DATABASE_BUSY_TIMEOUT_MS = 1_000


class RecordNotFound(LookupError):
    pass


class RecordRejected(ValueError):
    pass


class AccessDenied(PermissionError):
    pass


class DatabaseBusyError(RuntimeError):
    pass


_TABLE = {model.__tablename__: Base.metadata.tables[model.__tablename__] for model in MODELS}
TABLES = list(_TABLE)
TABLE_COLUMNS = {name: [column.name for column in table.columns if column.name not in {"id", "unreadable_values"}] for name, table in _TABLE.items()}


def _rule(column) -> typed_values.Rule | None:
    if "choices" in column.info:
        return tuple(column.info["choices"])
    kinds = ((DateTime, typed_values.TIMESTAMP), (Date, typed_values.DATE), (Numeric, typed_values.NUMBER))
    return next((kind for column_type, kind in kinds if isinstance(column.type, column_type)), None)


REQUIRED = {
    name: {str(item.name).removeprefix(f"{name}_").removesuffix("_present") for item in table.constraints if str(item.name).endswith("_present")}
    | {"profile_password_enabled"}
    for name, table in _TABLE.items()
}
RULES = {name: {column.name: rule for column in table.columns if (rule := _rule(column)) is not None} for name, table in _TABLE.items()}


def is_url(db_path: Path | str) -> bool:
    return isinstance(db_path, str) and db_path.startswith(("file:", "postgresql"))


def _resolve_db_path(db_path: Path | str | None) -> Path | str:
    return DB_PATH if db_path is None else db_path


@lru_cache(maxsize=256)
def _engine(target: str) -> Engine:
    if target.startswith("postgresql"):
        return create_engine(target, poolclass=NullPool)

    def connect() -> sqlite3.Connection:
        connection = sqlite3.connect(target, timeout=DATABASE_BUSY_TIMEOUT_MS / 1_000, uri=target.startswith("file:"), check_same_thread=False)
        connection.text_factory = typed_values.readable
        return connection

    engine = create_engine("sqlite://", creator=connect, poolclass=NullPool)

    @event.listens_for(engine, "connect")
    def enforce_foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys = ON")

    return engine


@contextmanager
def _native_errors() -> Iterator[None]:
    try:
        yield
    except (DBAPIError, sqlite3.Error) as exc:
        original = (exc.orig or exc) if isinstance(exc, DBAPIError) else exc
        code = (getattr(original, "sqlite_errorcode", 0) or 0) & 0xFF
        if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED} or getattr(original, "sqlstate", "") == "55P03":
            raise DatabaseBusyError("The health record database is busy. Wait a moment and try again.") from original
        if isinstance(exc, (IntegrityError, DataError)) or isinstance(original, sqlite3.IntegrityError):
            raise RecordRejected(str(original)) from original
        raise original from None


@contextmanager
def get_connection(db_path: Path | str | None = None) -> Iterator[Connection]:
    with _native_errors(), _engine(str(_resolve_db_path(db_path))).connect() as connection:
        yield connection


@contextmanager
def _write_connection(db_path: Path | str | None) -> Iterator[Connection]:
    with get_connection(db_path) as connection, connection.begin():
        if connection.dialect.name == "sqlite":
            connection.execute(text("BEGIN IMMEDIATE"))
        yield connection


_open_write_transactions = threading.local()


def _open_transactions() -> set[str]:
    if not hasattr(_open_write_transactions, "paths"):
        _open_write_transactions.paths = set()
    return _open_write_transactions.paths


_ACCESS: ContextVar[frozenset[int] | None] = ContextVar("access", default=None)


@contextmanager
def limit_access(person_ids: Iterable[int] | None) -> Iterator[None]:
    token = _ACCESS.set(None if person_ids is None else frozenset(person_ids))
    try:
        yield
    finally:
        _ACCESS.reset(token)


def _require_access(person_id: int | None) -> None:
    allowed = _ACCESS.get()
    if allowed is not None and (person_id is None or int(person_id) not in allowed):
        raise AccessDenied("These records are outside what this request may use.")


@contextmanager
def write_transaction(db_path: Path | str | None = None):
    resolved = _resolve_db_path(db_path)
    resolved = str(resolved if is_url(resolved) else Path(resolved).resolve())
    open_paths = _open_transactions()
    if resolved in open_paths:
        raise RuntimeError(
            f"write_transaction is already open for {resolved}. Nesting would use a second "
            "connection, so the inner block would not share the outer transaction. Pass the "
            "connection already yielded instead."
        )
    open_paths.add(resolved)
    try:
        with _write_connection(db_path) as connection:
            yield connection
    finally:
        open_paths.discard(resolved)


def _keep_private(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600)
    private = {path: 0o600, path.parent / "backups": 0o700} | ({DATA_DIR: 0o700} if path.resolve().parent == DATA_DIR.resolve() else {})
    for found, mode in private.items():
        if found.exists() and found.stat().st_mode & 0o077:
            found.chmod(mode)


def init_db(db_path: Path | str | None = None) -> Path | str:
    from backend import upgrade

    resolved = _resolve_db_path(db_path)
    if not is_url(resolved):
        resolved = Path(resolved)
        _keep_private(resolved)
    with get_connection(resolved) as connection:
        if upgrade.is_current(connection):
            return resolved
    if not is_url(resolved):
        with _native_errors():
            upgrade.upgrade_file(resolved, DATABASE_BUSY_TIMEOUT_MS)
    with _write_connection(resolved) as connection:
        upgrade.create_missing_tables(connection)
    return resolved


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _table(name: str):
    if name not in _TABLE:
        raise ValueError(f"Unknown table: {name}")
    return _TABLE[name]


def _column(name: str, column: str, purpose: str):
    if column != "id" and column not in TABLE_COLUMNS[name]:
        raise ValueError(f"Unsupported {purpose} column: {column}")
    return _TABLE[name].c[column]


def _storable(name: str, data: dict, keep_blank: Iterable[str] = ()) -> tuple[dict, dict]:
    values = {}
    for key in ("id", *TABLE_COLUMNS[name]):
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, (dict, list)):
            raise TypeError(f"{key} must be a single value")
        is_text = isinstance(_TABLE[name].c[key].type, Text) and key not in RULES[name]
        values[key] = str(value) if is_text and value is not None else value
    return typed_values.split(values, RULES[name], keep_blank)


def _insert(connection: Connection, name: str, values: dict, set_aside: dict) -> int:
    row = values | {"unreadable_values": typed_values.pack(set_aside)}
    return int(connection.execute(insert(_TABLE[name]).values(row).returning(_TABLE[name].c.id)).scalar_one())


def _update(connection: Connection, name: str, where: list, values: dict, set_aside: dict) -> bool:
    table = _TABLE[name]
    current = connection.execute(select(table.c.unreadable_values).where(*where)).first()
    if current is None:
        return False
    kept = {key: value for key, value in typed_values.unpack(current[0]).items() if key not in values}
    row = values | {"unreadable_values": typed_values.pack(kept | set_aside)}
    return connection.execute(update(table).where(*where).values(row)).rowcount == 1


def create_record(
    table: str,
    data: dict,
    db_path: Path | str | None = None,
    connection: Connection | None = None,
) -> int:
    _table(table)
    if "person_id" in TABLE_COLUMNS[table]:
        if data.get("person_id") is None:
            raise ValueError(f"person_id is required for table {table}")
        _require_access(data["person_id"])
    elif "person_id" in data:
        raise ValueError(f"Table {table} is not person-scoped; omit person_id")
    stamp = now_iso()
    stamps = {key: stamp for key in ("created_at", "updated_at") if key in TABLE_COLUMNS[table]}
    values, set_aside = _storable(table, stamps | {key: value for key, value in data.items() if key != "id"})
    with nullcontext(connection) if connection is not None else _write_connection(db_path) as writer:
        return _insert(writer, table, values, set_aside)


def _mutation_scope(table: str, record_id: int, person_id: int | None) -> list:
    columns = _table(table).c
    person_scoped = "person_id" in TABLE_COLUMNS[table]
    if person_scoped and person_id is None:
        raise ValueError(f"person_id is required for table {table}")
    if not person_scoped and person_id is not None:
        raise ValueError(f"Table {table} is not person-scoped; omit person_id")
    _require_access(person_id if person_scoped else record_id)
    where = [columns.id == record_id]
    return [*where, columns.person_id == person_id] if person_scoped else where


def update_record(
    table: str,
    record_id: int,
    data: dict,
    db_path: Path | str | None = None,
    *,
    person_id: int | None = None,
    connection: Connection | None = None,
) -> None:
    where = _mutation_scope(table, record_id, person_id)
    if "person_id" in data:
        raise ValueError("person_id cannot be changed by an ordinary update")
    stamp = {"updated_at": now_iso()} if "updated_at" in TABLE_COLUMNS[table] else {}
    values, set_aside = _storable(table, {key: value for key, value in data.items() if key != "id"} | stamp)
    with nullcontext(connection) if connection is not None else _write_connection(db_path) as writer:
        if not _update(writer, table, where, values, set_aside):
            raise RecordNotFound(f"No {table} record {record_id} for the requested scope")


def hold_person(person_id: int, connection: Connection) -> None:
    _require_access(person_id)
    people = _TABLE["people"]
    if connection.execute(select(people.c.id).where(people.c.id == person_id).with_for_update()).first() is None:
        raise RecordNotFound(f"No profile {person_id}")


def delete_record(
    table: str,
    record_id: int,
    db_path: Path | str | None = None,
    *,
    person_id: int | None = None,
) -> None:
    where = _mutation_scope(table, record_id, person_id)
    with _write_connection(db_path) as connection:
        if connection.execute(delete(_TABLE[table]).where(*where)).rowcount != 1:
            raise RecordNotFound(f"No {table} record {record_id} for the requested scope")


def delete_person(person_id: int, db_path: Path | str | None = None) -> None:
    delete_record("people", person_id, db_path=db_path)


def get_record(table: str, record_id: int, db_path: Path | str | None = None) -> dict | None:
    source = _table(table)
    with get_connection(db_path) as connection:
        row = connection.execute(_select(table).where(source.c.id == record_id)).mappings().first()
    allowed = _ACCESS.get()
    if row is not None and allowed is not None and row["id" if table == "people" else "person_id"] not in allowed:
        return None
    return typed_values.as_shown(row, RULES[table]) if row is not None else None


def _select(table: str):
    columns = _TABLE[table].c
    return select(*(type_coerce(c, Text).label(c.name) if isinstance(c.type, (Date, DateTime)) else c for c in columns))


def dayless(written: object) -> bool:
    try:
        date.fromisoformat(str(written))
    except ValueError:
        return True
    return False


_COMPARE = {"gte": operator.ge, "lte": operator.le, "": operator.eq}


def _filter(table: str, key: str, value: object):
    name, _, kind = key.partition("__")
    column = _column(table, name, "filter")
    if kind == "like":
        return column.icontains(str(value), autoescape=True), lambda written: str(value).lower() in str(written).lower()
    if kind not in _COMPARE:
        raise ValueError(f"Unsupported filter column: {key}")
    compare = _COMPARE[kind]
    if name == "timestamp" and kind == "lte":
        until = str(value)
        return func.substr(column, 1, len(until)) <= until, lambda written: str(written)[: len(until)] <= until
    if RULES[table].get(name) == typed_values.DATE:
        value = typed_values.as_shown({name: value}, RULES[table])[name]
    stored = typed_values.split({name: value}, RULES[table])[0][name]
    condition = compare(column, stored) if stored is not None else true() if RULES[table].get(name) in (typed_values.DATE, typed_values.TIMESTAMP) else false()

    def test(written: object) -> bool:
        if kind and name != "timestamp" and stored is not None and RULES[table].get(name) == typed_values.DATE and dayless(written):
            return True
        if stored is not None and isinstance(written, (int, float)):
            return compare(written, stored)
        text = str(written)[: len(str(value))] if kind == "lte" else str(written)
        return compare(text, str(value))

    return condition, test


def list_records(
    table: str,
    person_id: int | None = None,
    filters: dict | None = None,
    order_by: str = "id",
    descending: bool = True,
    limit: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    source = _table(table)
    order = _column(table, order_by, "order_by")
    _require_access(person_id if "person_id" in TABLE_COLUMNS[table] else None)
    query = _select(table)
    if person_id is not None and "person_id" in TABLE_COLUMNS[table]:
        query = query.where(source.c.person_id == person_id)
    tests = {}
    for key, value in (filters or {}).items():
        if value not in (None, ""):
            condition, test = _filter(table, key, value)
            column = key.partition("__")[0]
            if column in RULES[table]:
                tests[key] = test
                condition = or_(condition, source.c.unreadable_values.is_not(None))
            query = query.where(condition)
    query = query.order_by(order.desc().nulls_last(), source.c.id.desc()) if descending else query.order_by(order.asc().nulls_first(), source.c.id.asc())
    with get_connection(db_path) as connection:
        stored = connection.execute(query).mappings().all()
    set_aside = {row["id"]: typed_values.unpack(row["unreadable_values"]) for row in stored if row["unreadable_values"]}
    rows = [
        row
        for row in (typed_values.as_shown(stored_row, RULES[table]) for stored_row in stored)
        if all(_matches(row, key, test) for key, test in tests.items())
    ]
    if any(order_by in values for values in set_aside.values()):
        rows.sort(key=lambda row: (_sort_key(row[order_by]), row["id"]), reverse=descending)
    return rows[:limit]


def _sort_key(value: object) -> tuple:
    if value in (None, ""):
        return (0, 0, "")
    return (1, value, "") if isinstance(value, (int, float)) else (2, 0, str(value))


def _matches(row: dict, key: str, test: Callable[[object], bool]) -> bool:
    written = row[key.partition("__")[0]]
    return written not in (None, "") and test(written)


def list_people(db_path: Path | str | None = None) -> list[dict]:
    return list_records("people", order_by="name", descending=False, db_path=db_path)


def create_person(
    data: dict,
    db_path: Path | str | None = None,
    connection: Connection | None = None,
) -> int:
    return create_record("people", data, db_path=db_path, connection=connection)


def export_all_tables(db_path: Path | str | None = None) -> dict:
    return {table: list_records(table, order_by="id", descending=False, db_path=db_path) for table in TABLES}


_TOLD_APART_BY = {
    "people": ("name", "date_of_birth"),
    "allergies": ("allergen",),
    "medications": ("name", "start_date"),
    "lab_results": ("test_name", "lab_date"),
    "health_entries": ("title", "entry_date"),
    "appointments": ("title", "appointment_date"),
    "reminders": ("title", "due_date"),
    "wearable_records": ("metric_type", "timestamp"),
    "conditions": ("condition_name",),
}


class _Restore:
    def __init__(self, connection: Connection, payload: dict) -> None:
        self.connection = connection
        self.payload = payload
        self.moved: dict[object, int] = {}

    def table(self, table: str, rows: list[dict]) -> None:
        self.here = {row["id"]: row for row in self._stored(table)}
        self.taken = set(self.here)
        self.indexes: dict[frozenset, dict[frozenset, list[int]]] = {}
        incoming = [row for row in (self._read(table, row) for row in rows) if row[1]]
        self._start_ids_after(table, [row[1].get("id") for row in incoming])
        matches: list[int | None] = [self._same_words(table, row) for *_, row in incoming]
        shifted = {row.get("person_id") for (*_, row), match in zip(incoming, matches, strict=True) if match not in (None, row.get("id"))}
        for index, (old_id, values, set_aside, row) in enumerate(incoming):
            match = matches[index]
            if match is None and (table == "people" or row.get("person_id") not in shifted):
                match = self._changed_copy(table, row)
            if match is not None:
                self.here.pop(match, None)
                _update(self.connection, table, [_TABLE[table].c.id == match], values | {"id": match}, set_aside)
            else:
                if values.get("id") in self.taken:
                    del values["id"]
                missing = [key for key in ("created_at", "updated_at") if key in TABLE_COLUMNS[table] and values.get(key) is None and key not in set_aside]
                match = _insert(self.connection, table, values | dict.fromkeys(missing, datetime.fromisoformat(now_iso())), set_aside)
                self.taken.add(match)
            if table == "people" and old_id is not None and match != old_id:
                self.moved[old_id] = match

    def _stored(self, table: str, person_id: object = None) -> list[dict]:
        query = select(_TABLE[table])
        if person_id is not None:
            query = query.where(_TABLE[table].c.person_id == person_id)
        return [typed_values.as_written(row) for row in self.connection.execute(query).mappings()]

    def _read(self, table: str, row: dict) -> tuple[object, dict, dict, dict]:
        row, old_id = dict(row), row.get("id")
        if table != "people" and row.get("person_id") in self.moved:
            row["person_id"] = self.moved[row["person_id"]]
            row.pop("id", None)
        values, set_aside = _storable(table, row, REQUIRED[table])
        return old_id, values, set_aside, typed_values.as_written(values | {"unreadable_values": typed_values.pack(set_aside)})

    def _start_ids_after(self, table: str, ids: list) -> None:
        if self.connection.dialect.name == "postgresql" and ids:
            sequence = func.pg_get_serial_sequence(table, "id")
            highest = max([1, *self.taken, *(value for value in ids if isinstance(value, int))])
            self.connection.execute(select(func.setval(sequence, func.greatest(func.nextval(sequence), highest))))

    def _same_words(self, table: str, incoming: dict) -> int | None:
        if not incoming.get("created_at"):
            return None
        told_apart = {"created_at", *_TOLD_APART_BY["people"]}
        keys = frozenset(key for key in incoming if (key in told_apart if table == "people" else key not in {"id", "updated_at"}))
        if keys not in self.indexes:
            index = self.indexes[keys] = {}
            for row in self.here.values():
                index.setdefault(frozenset((key, row[key]) for key in keys), []).append(row["id"])
        found = self.indexes[keys].get(frozenset((key, incoming[key]) for key in keys), [])
        free = [record_id for record_id in found if record_id in self.here]
        if not free:
            return None
        match = incoming["id"] if incoming.get("id") in free else free[0]
        del self.here[match]
        return match

    def _changed_copy(self, table: str, incoming: dict) -> int | None:
        found = self.here.get(incoming.get("id"))
        if found is None or (table != "people" and incoming.get("person_id", found["person_id"]) != found["person_id"]):
            return None
        if not incoming.get("created_at"):
            same = ("name",) if table == "people" else _TOLD_APART_BY[table]
            return found["id"] if all(incoming.get(key) == found[key] for key in same) else None
        if incoming["created_at"] != found["created_at"]:
            return None
        if any(found[key] and incoming.get(key) == found[key] for key in _TOLD_APART_BY[table]):
            return found["id"]
        return found["id"] if table == "people" and self._has_their_records(found["id"]) else None

    def _has_their_records(self, person_id: int) -> bool:
        for table in TABLES[1:]:
            theirs = [row for row in self.payload.get(table) or [] if isinstance(row, dict) and row.get("person_id") == person_id]
            here = {row["id"]: row for row in self._stored(table, person_id)} if theirs else {}
            for row in theirs:
                *_, incoming = self._read(table, row)
                found = here.get(incoming.get("id"))
                if found and all(found[key] == value for key, value in incoming.items() if key != "updated_at"):
                    return True
        return False


def import_all_tables(
    payload: dict,
    clear_existing: bool = False,
    db_path: Path | str | None = None,
    connection: Connection | None = None,
) -> None:
    if not isinstance(payload, dict):
        raise ValueError("Backup payload tables must be a JSON object.")
    _require_access(None)

    with nullcontext(connection) if connection is not None else _write_connection(db_path) as writer:
        if clear_existing:
            for table in reversed(TABLES):
                writer.execute(delete(_TABLE[table]))
        restore = _Restore(writer, payload)
        for table in TABLES:
            rows = payload.get(table, [])
            if not isinstance(rows, list):
                raise ValueError(f"Backup table '{table}' must be a list of records.")
            if not all(isinstance(row, dict) for row in rows):
                raise ValueError(f"Backup table '{table}' contains a non-object record.")
            restore.table(table, rows)
