from __future__ import annotations

import importlib
import json
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

import db
import imports_exports
import services
from backend import typed_values, upgrade

ROOT = Path(__file__).resolve().parent.parent
OLD_SCHEMA = importlib.import_module("backend.migrations.versions.0001_untyped_schema").SCHEMA
STAMPS = {"created_at": "2025-01-01T00:00:00", "updated_at": "2025-01-01T00:00:00"}

MESSY = {
    "people": [
        {"id": 1, "name": "Ana", "date_of_birth": "around 1950", "profile_password_enabled": 1, "profile_password_hash": "h", **STAMPS},
        {"id": 2, "name": "Ben", "date_of_birth": "1980-02-29", "created_at": "2025-01-01T00:00:00Z", "updated_at": "yesterday"},
    ],
    "allergies": [{"id": 1, "person_id": 1, "allergen": "Peanut 🥜", "severity": "Severe", **STAMPS}],
    "medications": [
        {"id": 1, "person_id": 1, "name": "Metformin", "status": "active", "start_date": "Spring 2020", "end_date": "2021-13-45", **STAMPS},
        {"id": 7, "person_id": 2, "name": "Aspirin", "status": "Stopped", "start_date": "20200101", **STAMPS},
    ],
    "lab_results": [
        {"id": 1, "person_id": 1, "test_name": "TSH", "result_value": "<0.01", "numeric_value": "n/a", "flag": "HH", "lab_date": "sometime", **STAMPS},
        {"id": 2, "person_id": 2, "test_name": "A1c", "result_value": "7.20", "numeric_value": 7.2, "flag": "High", "lab_date": "2025-03-01", **STAMPS},
    ],
    "health_entries": [
        {"id": 1, "person_id": 1, "entry_date": "2025-02-02", "title": "Headache", "severity": "very bad", **STAMPS},
        {"id": 2, "person_id": 1, "entry_date": "2025-02-03", "title": "Cough", "severity": 11, **STAMPS},
    ],
    "appointments": [{"id": 1, "person_id": 2, "appointment_date": "next Tuesday", "title": "Eyes", "status": "maybe", **STAMPS}],
    "reminders": [{"id": 1, "person_id": 1, "reminder_type": "Lab", "title": "Repeat", "due_date": "soon", "status": "Upcoming", **STAMPS}],
    "wearable_records": [
        {"id": 1, "person_id": 1, "metric_type": "HRV", "value": "??", "timestamp": "2026-01-03T08:00:00+05:00", "created_at": STAMPS["created_at"]},
        {"id": 2, "person_id": 1, "metric_type": "Steps", "value": 7500.0, "timestamp": "2026-01-04", "created_at": STAMPS["created_at"]},
    ],
    "conditions": [{"id": 1, "person_id": 2, "condition_name": "Asthma", "noted_date": "childhood", **STAMPS}],
}


def write_old_file(path: Path, tables: dict, skip: tuple[str, ...] = ()) -> Path:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(OLD_SCHEMA)
        for table, rows in tables.items():
            for row in rows:
                marks = ", ".join("?" * len(row))
                connection.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", list(row.values()))
        for table in skip:
            connection.execute(f"DROP TABLE {table}")
    connection.close()
    return path


def as_kept(path: Path, table: str) -> list[dict]:
    with db.get_connection(path) as connection:
        rows = connection.execute(db._select(table).order_by(db._TABLE[table].c.id)).mappings().all()
    return [typed_values.as_written(row) for row in rows]


def schema_of(path: Path) -> dict:
    with closing(sqlite3.connect(path)) as connection, connection:
        rows = connection.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
    return {name: re.sub(r"\s+", " ", sql).replace("( ", "(").replace(" )", ")").strip() for name, sql in rows}


def content_of(path: Path) -> dict:
    with closing(sqlite3.connect(path)) as connection, connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() for table in db.TABLES}


def test_every_value_in_an_old_file_reads_the_same_after_the_upgrade(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    db.init_db(path)
    for table, rows in MESSY.items():
        after = as_kept(path, table)
        assert [{key: row[key] for key in source} for row, source in zip(after, rows, strict=True)] == rows


@pytest.mark.parametrize("clear_existing", [True, False])
def test_an_upgraded_files_own_backup_can_be_restored(tmp_path, clear_existing):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    db.init_db(path)
    backup = imports_exports.export_json_backup(db_path=path)
    copy = tmp_path / "copy.db"
    db.init_db(copy)
    for target in (path, copy):
        imports_exports.import_json_backup(backup, clear_existing=clear_existing, db_path=target)
        assert db.export_all_tables(db_path=target) == json.loads(backup)["tables"]


def test_the_whole_sample_family_survives_the_upgrade(tmp_path):
    tables = json.loads((ROOT / "sample_test_data.json").read_text(encoding="utf-8"))["tables"]
    path = write_old_file(tmp_path / "phr.db", {table: tables[table] for table in db.TABLES if table in tables})
    db.init_db(path)
    after = db.export_all_tables(db_path=path)
    for table in db.TABLES:
        expected = sorted(tables.get(table, []), key=lambda row: row["id"])
        assert [{key: row[key] for key in source} for row, source in zip(after[table], expected, strict=True)] == expected


def test_an_upgraded_file_has_the_same_schema_as_a_new_one(tmp_path):
    old = write_old_file(tmp_path / "old.db", MESSY)
    db.init_db(old)
    db.init_db(tmp_path / "new.db")
    assert schema_of(old) == schema_of(tmp_path / "new.db")


def test_the_upgrade_backs_up_first_and_runs_once(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    before = content_of(path)
    db.init_db(path)
    db.init_db(path)
    backups = list((tmp_path / "backups").iterdir())
    assert len(backups) == 1
    assert content_of(backups[0]) == before


def test_a_file_from_before_conditions_existed_is_upgraded(tmp_path):
    path = write_old_file(tmp_path / "phr.db", {"people": MESSY["people"]}, skip=("conditions",))
    db.init_db(path)
    services.create_item("conditions", 1, {"condition_name": "Asthma"}, db_path=path)
    assert len(services.tracked_conditions(1, db_path=path)) == 1


def test_a_deleted_records_id_is_not_reused_after_the_upgrade(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("DELETE FROM medications WHERE id = 7")
    db.init_db(path)
    assert services.create_item("medications", 1, {"name": "New"}, db_path=path) == 8


@pytest.mark.parametrize("step", ["_convert", "_check_nothing_changed"])
def test_a_failed_upgrade_leaves_the_file_untouched(tmp_path, monkeypatch, step):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    before = path.read_bytes()

    def fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(upgrade, step, fail)
    with pytest.raises(upgrade.UpgradeError, match="was not changed"):
        db.init_db(path)
    assert path.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == ["backups", "phr.db"]

    monkeypatch.undo()
    db.init_db(path)
    assert db.get_record("people", 1, db_path=path)["date_of_birth"] == "around 1950"


def test_the_upgrade_notices_a_changed_record(tmp_path, monkeypatch):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    before = path.read_bytes()
    convert = upgrade._convert

    def lossy(connection):
        convert(connection)
        connection.exec_driver_sql("UPDATE lab_results SET result_value = '0.01' WHERE id = 1")

    monkeypatch.setattr(upgrade, "_convert", lossy)
    with pytest.raises(upgrade.UpgradeError, match="lab_results"):
        db.init_db(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", ["What? Health", "50% #1 'notes'"])
def test_an_odd_folder_name_is_only_a_name(tmp_path, name):
    (tmp_path / name).mkdir()
    path = write_old_file(tmp_path / name / "phr.db", MESSY)
    db.init_db(path)
    assert db.get_record("people", 1, db_path=path)["date_of_birth"] == "around 1950"
    assert [item.name for item in tmp_path.iterdir()] == [name]


def test_a_symlinked_file_is_upgraded_where_it_really_is(tmp_path):
    (tmp_path / "real").mkdir()
    real = write_old_file(tmp_path / "real" / "phr.db", MESSY)
    link = tmp_path / "phr.db"
    link.symlink_to(real)
    db.init_db(link)
    services.create_person({"name": "Cleo"}, db_path=link)
    assert link.is_symlink()
    assert [person["name"] for person in db.list_people(db_path=real)] == ["Ana", "Ben", "Cleo"]


CRASH_IN_WAL_MODE = """
import os, sqlite3, sys
connection = sqlite3.connect(sys.argv[1])
connection.execute("PRAGMA journal_mode=WAL")
connection.execute("UPDATE people SET notes = 'saved just before the crash' WHERE id = 1")
connection.commit()
os._exit(1)
"""


def test_a_file_left_in_wal_mode_by_a_crash_keeps_its_last_save(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    subprocess.run([sys.executable, "-c", CRASH_IN_WAL_MODE, str(path)], check=False)
    assert path.with_name("phr.db-wal").exists()
    db.init_db(path)
    assert db.get_record("people", 1, db_path=path)["notes"] == "saved just before the crash"
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_a_file_in_use_elsewhere_is_left_alone(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    with closing(sqlite3.connect(path)) as other, other:
        other.execute("UPDATE people SET notes = 'typing' WHERE id = 1")
        with pytest.raises(db.DatabaseBusyError):
            db.init_db(path)
    assert not (tmp_path / "backups").exists()
    db.init_db(path)
    assert db.get_record("people", 1, db_path=path)["notes"] == "typing"


START_AND_SAVE = """
import sys, time
import db, services
from backend import upgrade
upgrade._revisions()
db.DATABASE_BUSY_TIMEOUT_MS = 20_000
time.sleep(max(0, float(sys.argv[2]) - time.time()))
db.init_db(sys.argv[1])
services.create_person({"name": sys.argv[3]}, db_path=sys.argv[1])
"""


def test_two_starts_at_once_upgrade_once_and_lose_nothing(tmp_path):
    people = [{"id": number, "name": f"P{number}", **STAMPS} for number in range(1, 2_001)]
    path = write_old_file(tmp_path / "phr.db", {"people": people})
    start = time.time() + 4
    command = [sys.executable, "-c", START_AND_SAVE, str(path), str(start)]
    starts = [subprocess.Popen([*command, f"New {number}"], cwd=ROOT) for number in range(3)]
    assert [process.wait(timeout=60) for process in starts] == [0, 0, 0]
    (backup,) = (tmp_path / "backups").iterdir()
    with closing(sqlite3.connect(backup)) as connection, connection:
        assert "alembic_version" not in upgrade._tables(connection)
    names = {person["name"] for person in db.list_people(db_path=path)}
    assert len(names) == 2_003
    assert {"New 0", "New 1", "New 2"} <= names


ODD = {
    "people": {"created_at": "", "profile_password_enabled": "yes", "updated_at": "2025-01-01T00:00:00.123456"},
    "lab_results": {"lab_date": "", "numeric_value": b"\x00\xff", "reference_low": "1_000", "reference_high": "7.2\u00a0", "flag": b"H"},
    "wearable_records": {"value": "\uff15.\uff16", "created_at": "2025-01-01T08:00:00+05:00"},
}


def test_no_odd_value_or_object_blocks_the_upgrade(tmp_path):
    tables = {table: [MESSY[table][0] | odd] for table, odd in ODD.items()}
    path = write_old_file(tmp_path / "phr.db", tables)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("ALTER TABLE people ADD COLUMN nickname TEXT")
        connection.execute("UPDATE people SET nickname = 'Annie'")
        connection.execute("CREATE TABLE my_notes (note TEXT)")
        connection.execute("INSERT INTO my_notes VALUES ('keep me')")
        connection.execute("CREATE VIEW names AS SELECT name FROM people")
    db.init_db(path)
    for table, odd in ODD.items():
        (record,) = as_kept(path, table)
        assert {key: record[key] for key in odd} == odd
    assert json.loads(imports_exports.export_json_backup(path))["tables"]["lab_results"][0]["flag"] == "H"
    assert db.get_record("people", 1, db_path=path)["nickname"] == "Annie"
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute("SELECT * FROM my_notes").fetchall() == [("keep me",)]
        assert connection.execute("SELECT * FROM names").fetchall() == [("Ana",)]


def test_a_failed_attempt_leaves_no_pile_of_backups(tmp_path, monkeypatch):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    monkeypatch.setattr(upgrade, "_convert", lambda _connection: 1 / 0)
    for _ in range(3):
        with pytest.raises(upgrade.UpgradeError):
            db.init_db(path)
    assert list((tmp_path / "backups").iterdir()) == []


@pytest.mark.sqlite_only
def test_starting_does_not_wait_for_another_windows_write(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    with closing(sqlite3.connect(path)) as other, other:
        other.execute("INSERT INTO people (name, created_at, updated_at) VALUES ('A', '2025-01-01T00:00:00', '2025-01-01T00:00:00')")
        db.init_db(path)


@pytest.mark.sqlite_only
def test_a_blank_date_written_by_an_older_window_still_reads(tmp_path):
    path, _person, lab = _lab(tmp_path)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE lab_results SET lab_date = '', created_at = 'x'")
    assert db.get_record("lab_results", lab, db_path=path)["lab_date"] == ""
    assert len(db.export_all_tables(db_path=path)["lab_results"]) == 1


def test_a_file_from_a_newer_app_is_refused(tmp_path):
    db.init_db(tmp_path / "phr.db")
    with closing(sqlite3.connect(tmp_path / "phr.db")) as connection, connection:
        connection.execute("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(upgrade.UpgradeError, match="newer version"):
        db.init_db(tmp_path / "phr.db")


def _lab(tmp_path, **values):
    db.init_db(tmp_path / "phr.db")
    person = services.create_person({"name": "Ana"}, db_path=tmp_path / "phr.db")
    lab = {"test_name": "TSH", "lab_date": "2026-01-01", **values}
    return tmp_path / "phr.db", person, services.create_item("lab_results", person, lab, db_path=tmp_path / "phr.db")


def test_an_unreadable_value_stays_until_its_own_field_is_edited(tmp_path):
    path, person, lab = _lab(tmp_path, lab_date="sometime last year", flag="HH")
    change = {"person_id": person, "record_id": lab, "db_path": path}
    services.update_item("lab_results", data={"notes": "called the clinic"}, **change)
    assert db.get_record("lab_results", lab, db_path=path)["lab_date"] == "sometime last year"
    services.update_item("lab_results", data={"lab_date": "2025-06-01"}, **change)
    stored = db.get_record("lab_results", lab, db_path=path)
    assert (stored["lab_date"], stored["flag"]) == ("2025-06-01", "HH")


def test_a_result_with_an_odd_date_stays_in_dated_views(tmp_path):
    path, person, _ = _lab(tmp_path, lab_date="2026-02-01")
    for day, flag in (("20260428", "Critical"), ("20250101", "HH"), ("someday", None)):
        services.create_item("lab_results", person, {"test_name": day, "lab_date": day, "flag": flag}, db_path=path)

    def names(**filters):
        return [row["test_name"] for row in services.list_items("lab_results", person, filters, "lab_date", db_path=path)]

    assert names(lab_date__gte="2026-01-01") == ["someday", "20260428", "TSH"]
    assert names(lab_date__gte="2026-04-28", lab_date__lte="2026-04-30") == ["someday", "20260428"]
    assert names(lab_date="2026-04-28") == ["20260428"]
    assert names(flag="HH") == ["20250101"]
    assert names(flag="Critical") == ["20260428"]
    assert names(lab_date="20260428") == ["20260428"]
    assert "20260428" in [row["test_name"] for row in services.filter_labs(person, "2026-01-01", db_path=path)]
    assert len(services.list_items("lab_results", person, None, "lab_date", limit=2, db_path=path)) == 2


@pytest.mark.parametrize("stamp", ["2025-01-01T08:00:00+05:00", "2025-01-01T08:00:00.123456", ""])
def test_a_restored_timestamp_is_the_one_in_the_backup(tmp_path, stamp):
    db.init_db(tmp_path / "phr.db")
    person = {"id": 1, "name": "Ana", "created_at": stamp, "updated_at": STAMPS["updated_at"], "profile_password_enabled": ""}
    db.import_all_tables({"people": [person]}, db_path=tmp_path / "phr.db")
    restored = db.get_record("people", 1, db_path=tmp_path / "phr.db")
    assert (restored["created_at"], restored["profile_password_enabled"]) == (stamp, "")


def test_a_reading_that_is_not_a_number_is_refused(tmp_path):
    path, person, _ = _lab(tmp_path)
    with pytest.raises(db.RecordRejected):
        services.create_item("wearable_records", person, {"metric_type": "Steps", "value": float("nan"), "timestamp": "2026-01-01"}, db_path=path)


def test_an_unreadable_value_survives_a_backup_round_trip(tmp_path):
    path, person, _lab_id = _lab(tmp_path, numeric_value="trace")
    copy = tmp_path / "copy.db"
    db.init_db(copy)
    db.import_all_tables(db.export_all_tables(db_path=path), db_path=copy)
    assert db.export_all_tables(db_path=copy) == db.export_all_tables(db_path=path)
    assert "unreadable_values" not in imports_exports.export_json_backup(db_path=path, person_id=person)


@pytest.mark.parametrize(("column", "value"), [("flag", "Very high"), ("reference_low", "low"), ("lab_date", "2026-02-30"), ("numeric_value", float("inf"))])
def test_typed_columns_only_ever_hold_values_of_their_type(tmp_path, column, value):
    path, _person, lab = _lab(tmp_path, **{column: value})
    with db.get_connection(path) as connection:
        table = db._TABLE["lab_results"]
        assert connection.execute(table.select().where(table.c.id == lab)).mappings().one()[column] is None
    assert db.get_record("lab_results", lab, db_path=path)[column] == value


def test_a_required_date_cannot_be_missing(tmp_path):
    with pytest.raises(Exception, match="lab_date_present"):
        _lab(tmp_path, lab_date=None)


def test_a_restored_id_is_not_handed_out_again(tmp_path):
    db.init_db(tmp_path / "phr.db")
    db.import_all_tables({"people": [{"id": 40, "name": "Ana", **STAMPS}]}, db_path=tmp_path / "phr.db")
    assert services.create_person({"name": "Ben"}, db_path=tmp_path / "phr.db") == 41


def test_a_hosted_copy_uploads_every_module_the_api_imports():
    code = "import sys, backend.main; print('\\n'.join(str(m.__file__) for m in sys.modules.values() if getattr(m, '__file__', None)))"
    loaded = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    local = {Path(name).relative_to(ROOT).parts[0] for name in loaded if Path(name).is_relative_to(ROOT) and ".venv" not in name}
    allowed = {line[2:].strip() for line in (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines() if line.startswith("!/")}
    assert local - {"backend"} and local <= allowed


@pytest.mark.parametrize(("start", "end", "shown"), [("2026", None, {2, 3}), (None, "2025-12", {1}), ("2026-04", "2026-05", {2}), (None, "2026-04", {1, 2})])
def test_a_partial_date_in_a_filter_still_finds_records(tmp_path, start, end, shown):
    path = tmp_path / "phr.db"
    db.init_db(path)
    person = services.create_person({"name": "Ana"}, db_path=path)
    for day in ("2025-11-30", "2026-04-28", "2026-06-01"):
        services.create_item("lab_results", person, {"test_name": "K", "lab_date": day, "flag": "Critical"}, db_path=path)
    assert {row["id"] for row in services.filter_labs(person, start, end, db_path=path)} == shown


def test_a_number_is_compared_and_sorted_as_a_number_beside_an_odd_value(tmp_path):
    rows = [
        {"id": 1, "person_id": 1, "entry_date": "sometime", "title": "a", "severity": 10, **STAMPS},
        {"id": 2, "person_id": 1, "entry_date": "2025-01-01", "title": "b", "severity": 9, **STAMPS},
        {"id": 3, "person_id": 1, "entry_date": "2025-01-01", "title": "c", "severity": "bad", **STAMPS},
    ]
    path = write_old_file(tmp_path / "phr.db", {"people": MESSY["people"], "health_entries": rows})
    db.init_db(path)
    assert {row["id"] for row in db.list_records("health_entries", 1, {"severity__gte": 5}, db_path=path)} >= {1, 2}
    ordered = db.list_records("health_entries", 1, order_by="severity", descending=False, db_path=path)
    assert [row["severity"] for row in ordered] == [9, 10, "bad"]


@pytest.mark.parametrize("severity", ["５", "1_0", "5\u00a0"])
def test_a_number_written_oddly_does_not_block_the_upgrade(tmp_path, severity):
    row = {"id": 1, "person_id": 1, "entry_date": "2025-01-01", "title": "a", "severity": severity, **STAMPS}
    path = write_old_file(tmp_path / "phr.db", {"people": MESSY["people"], "health_entries": [row]})
    db.init_db(path)
    assert db.get_record("health_entries", 1, path)["severity"] == severity


@pytest.mark.parametrize("flag", ["０", "0_0", "yes"])
def test_an_odd_password_flag_never_unlocks_a_restored_profile(tmp_path, flag):
    person = MESSY["people"][0] | {"profile_password_enabled": flag}
    upgraded, restored = write_old_file(tmp_path / "old.db", {"people": [person]}), tmp_path / "new.db"
    for path in (upgraded, restored):
        db.init_db(path)
    db.import_all_tables({"people": [person]}, db_path=restored)
    assert db.get_record("people", 1, upgraded)["profile_password_enabled"]
    assert db.get_record("people", 1, restored)["profile_password_enabled"]


def test_text_saved_as_latin_1_is_kept_and_blocks_nothing(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE people SET notes = CAST(x'4a6f73e9' AS TEXT) WHERE id = 1")
    connection.close()
    db.init_db(path)
    assert db.get_record("people", 1, path)["notes"] == "José"


def test_a_reader_cannot_stall_the_upgrade_of_a_big_file(tmp_path):
    lab = MESSY["lab_results"][1] | {"notes": "x" * 400}
    path = write_old_file(tmp_path / "phr.db", {"people": MESSY["people"], "lab_results": [lab | {"id": n} for n in range(1, 12_001)]})
    reader = sqlite3.connect(path, isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM people").fetchone()
    started = time.monotonic()
    with pytest.raises(db.DatabaseBusyError):
        db.init_db(path)
    assert time.monotonic() - started < 15
    reader.close()
    db.init_db(path)
    assert len(db.list_records("lab_results", db_path=path)) == 12_000


def test_the_backup_stays_while_the_file_still_needs_repair(tmp_path, monkeypatch):
    path = write_old_file(tmp_path / "phr.db", MESSY)

    def disk_full(_connection):
        Path(f"{path}-journal").touch()
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(upgrade, "_convert", disk_full)
    with pytest.raises(upgrade.UpgradeError, match="A full copy is in"):
        upgrade.upgrade_file(path, 1_000)
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1


@pytest.mark.sqlite_only
def test_health_files_are_private_to_this_user(tmp_path):
    path = tmp_path / "new" / "phr.db"
    db.init_db(path)
    assert (path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777) == (0o600, 0o700)
    path.chmod(0o644)
    db.init_db(path)
    assert path.stat().st_mode & 0o777 == 0o600


WITHOUT_A_STAMP = {
    "allergies": ({"allergen": "Penicillin", "severity": "Mild"}, {"allergen": "Latex"}, {"severity": "Severe"}),
    "medications": ({"name": "Warfarin", "start_date": "2026-01-01", "dose": "5 mg"}, {"name": "Aspirin"}, {"dose": "3 mg"}),
    "lab_results": ({"test_name": "LDL", "lab_date": "2026-01-01", "result_value": "90"}, {"lab_date": "2026-02-01"}, {"result_value": "91"}),
    "wearable_records": ({"metric_type": "Steps", "timestamp": "2026-01-01T08:00:00", "value": 10.0}, {"timestamp": "2026-01-02T08:00:00"}, {"value": 11.0}),
}


@pytest.mark.parametrize("table", WITHOUT_A_STAMP)
def test_a_backup_row_without_a_stamp_never_replaces_a_different_record(tmp_path, table):
    path = tmp_path / "phr.db"
    db.init_db(path)
    person = db.create_person({"name": "Ana"}, db_path=path)
    here, other, edit = WITHOUT_A_STAMP[table]
    record = db.create_record(table, {"person_id": person, **here}, db_path=path)

    def restore(change: dict) -> list[dict]:
        db.import_all_tables({"people": [{"id": person, "name": "Ana"}], table: [{"id": record, "person_id": person, **here, **change}]}, db_path=path)
        return db.list_records(table, person, descending=False, db_path=path)

    def shows(row: dict, wanted: dict) -> bool:
        return all(row[key] == value for key, value in wanted.items())

    [edited] = restore(edit)
    assert shows(edited, here | edit)
    kept, added = restore(other)
    assert shows(kept, here | edit)
    assert shows(added, here | other)
    assert added["created_at"][:10] == date.today().isoformat()


def test_a_backup_person_without_a_stamp_never_replaces_a_different_person(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    ana = db.create_person({"name": "Ana", "date_of_birth": "1990-05-05"}, db_path=path)
    db.import_all_tables({"people": [{"id": ana, "name": "Ana", "date_of_birth": "1990-05-06"}]}, db_path=path)
    assert [(row["name"], row["date_of_birth"]) for row in db.list_people(path)] == [("Ana", "1990-05-06")]
    db.import_all_tables({"people": [{"id": ana, "name": "Ben", "date_of_birth": "1990-05-06"}]}, db_path=path)
    assert [row["name"] for row in db.list_people(path)] == ["Ana", "Ben"]


@pytest.mark.sqlite_only
def test_a_change_holds_the_file_from_its_first_step(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    with closing(sqlite3.connect(path, timeout=0)) as other:
        with db.write_transaction(path), pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("BEGIN IMMEDIATE")
        other.execute("BEGIN IMMEDIATE")


def test_only_a_profile_that_exists_can_be_held_for_a_change(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    ana = db.create_person({"name": "Ana"}, db_path=path)
    with db.write_transaction(path) as connection:
        db.hold_person(ana, connection)
        with pytest.raises(db.RecordNotFound):
            db.hold_person(ana + 1, connection)


def test_ordinary_records_are_stored_in_their_own_columns(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    person = db.create_person({"name": "Ana", "date_of_birth": "1990-05-05", "profile_password_enabled": 1}, db_path=path)
    services.create_item("medications", person, {"name": "Warfarin", "status": "Active", "start_date": "2026-01-01"}, db_path=path)
    services.create_item("wearable_records", person, {"metric_type": "Steps", "value": 10, "timestamp": "2026-01-01T08:00:00"}, db_path=path)
    with db.get_connection(path) as connection:
        for table in ("people", "medications", "wearable_records"):
            assert connection.exec_driver_sql(f"SELECT unreadable_values FROM {table}").scalar_one() is None


@pytest.mark.sqlite_only
def test_an_upgrade_is_undone_when_a_record_points_at_nobody(tmp_path):
    made = ("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT)", "INSERT INTO people VALUES (1, 'Ana')", "INSERT INTO allergies VALUES (1, 1, 'Latex')")
    allergies = "CREATE TABLE allergies (id INTEGER PRIMARY KEY, person_id INTEGER{}, allergen TEXT)"
    before = tmp_path / "before.db"
    for person, is_lost in ((1, False), (9, True)):
        before.unlink(missing_ok=True)
        with closing(sqlite3.connect(before)) as old, closing(sqlite3.connect(":memory:")) as new:
            for side, link in ((old, ""), (new, " REFERENCES people(id)")):
                side.execute(allergies.format(link))
                for step in made:
                    side.execute(step)
                side.execute("UPDATE allergies SET person_id = ?", (person,))
                side.commit()
            if is_lost:
                with pytest.raises(upgrade.UpgradeError, match="lost their profile"):
                    upgrade._check_nothing_changed(before, new)
            else:
                upgrade._check_nothing_changed(before, new)


def test_a_corrected_person_is_still_found_when_the_backup_numbers_people_differently(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    ana, ben, cleo = ({"name": name, "created_at": f"2025-01-0{day}T00:00:00"} for day, name in enumerate(("Ana", "Ben", "Cleo"), start=1))
    for number, person in enumerate((ana, ben, cleo), start=1):
        db.import_all_tables({"people": [person | {"id": number}]}, db_path=path)
    db.import_all_tables({"people": [cleo | {"id": 1}, ben | {"id": 2, "date_of_birth": "1990-05-05"}]}, db_path=path)
    assert [(row["name"], row["date_of_birth"]) for row in db.list_people(db_path=path)] == [("Ana", None), ("Ben", "1990-05-05"), ("Cleo", None)]


def test_a_field_left_blank_in_an_old_file_does_not_block_the_upgrade(tmp_path):
    blank = {
        "people": MESSY["people"][1] | {"date_of_birth": "", "notes": ""},
        "medications": MESSY["medications"][0] | {"person_id": 2, "end_date": " ", "status": "", "dose": None},
        "lab_results": MESSY["lab_results"][1] | {"flag": "", "reference_low": ""},
    }
    path = write_old_file(tmp_path / "phr.db", {table: [row] for table, row in blank.items()})
    db.init_db(path)
    for table, before in blank.items():
        [after] = db.list_records(table, db_path=path)
        filled = {key: value for key, value in before.items() if str(value or "").strip()}
        assert {key: value for key, value in after.items() if str(value or "").strip()} == filled


def test_a_list_with_blank_and_odd_days_still_opens_in_order(tmp_path):
    lab = MESSY["lab_results"][1]
    days = ("", "2025-03-01", "someday", "")
    rows = [lab | {"id": number, "lab_date": day} for number, day in enumerate(days, start=1)]
    path = write_old_file(tmp_path / "phr.db", {"people": MESSY["people"], "lab_results": rows})
    db.init_db(path)
    shown = [db.list_records("lab_results", 2, order_by="lab_date", descending=newest_first, db_path=path) for newest_first in (True, False)]
    assert [[row["id"] for row in rows] for rows in shown] == [[3, 2, 4, 1], [1, 4, 2, 3]]


def test_adding_a_file_deletes_nothing_unless_it_is_asked_to(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    db.create_record("people", {"name": "Ana"}, db_path=path)
    bundle = {"resourceType": "Bundle", "type": "collection", "entry": [{"resource": {"resourceType": "Patient", "id": "p", "name": [{"text": "Ben"}]}}]}
    imports_exports.import_fhir_bundle(json.dumps(bundle), db_path=path)
    db.import_all_tables({"people": [{"id": 1, "name": "Cleo", "created_at": "2025-01-01T00:00:00"}]}, db_path=path)
    assert [person["name"] for person in db.list_people(db_path=path)] == ["Ana", "Ben", "Cleo"]


def test_replacing_everything_with_the_apps_own_export_keeps_readings_with_odd_days(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    ana = db.create_record("people", {"name": "Ana"}, db_path=path)
    for written in ("2026-02-05", "1/5/2026 8:00"):
        db.create_record("wearable_records", {"person_id": ana, "metric_type": "Steps", "value": 300, "timestamp": written}, db_path=path)
    answer = imports_exports.import_fhir_bundle(imports_exports.export_fhir_bundle(db_path=path), clear_existing=True, db_path=path)
    assert answer["skipped"] == []
    assert {row["timestamp"] for row in db.list_records("wearable_records", db_path=path)} == {"2026-02-05", "1/5/2026 8:00"}
