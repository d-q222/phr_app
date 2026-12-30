"""The storage layer's promises: nothing is lost, and an upgrade never risks the file it upgrades."""

from __future__ import annotations

import importlib
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import db
import imports_exports
import services
from backend import upgrade

ROOT = Path(__file__).resolve().parent.parent
OLD_SCHEMA = importlib.import_module("backend.migrations.versions.0001_untyped_schema").SCHEMA
STAMPS = {"created_at": "2025-01-01T00:00:00", "updated_at": "2025-01-01T00:00:00"}

# Everything the old untyped columns accepted. Each value must read back exactly like this.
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
    with sqlite3.connect(path) as connection:
        connection.executescript(OLD_SCHEMA)
        for table, rows in tables.items():
            for row in rows:
                marks = ", ".join("?" * len(row))
                connection.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", list(row.values()))
        for table in skip:
            connection.execute(f"DROP TABLE {table}")
    connection.close()
    return path


def schema_of(path: Path) -> dict:
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
    return {name: re.sub(r"\s+", " ", sql).replace("( ", "(").replace(" )", ")").strip() for name, sql in rows}


def content_of(path: Path) -> dict:
    with sqlite3.connect(path) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() for table in db.TABLES}


def test_every_value_in_an_old_file_reads_the_same_after_the_upgrade(tmp_path):
    path = write_old_file(tmp_path / "phr.db", MESSY)
    db.init_db(path)
    after = db.export_all_tables(db_path=path)
    for table, rows in MESSY.items():
        assert [{key: row[key] for key in source} for row, source in zip(after[table], rows, strict=True)] == rows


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
    with sqlite3.connect(path) as connection:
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

    def lossy(working):
        convert(working)
        with sqlite3.connect(working) as connection:
            connection.execute("UPDATE lab_results SET result_value = '0.01' WHERE id = 1")

    monkeypatch.setattr(upgrade, "_convert", lossy)
    with pytest.raises(upgrade.UpgradeError, match="lab_results"):
        db.init_db(path)
    assert path.read_bytes() == before


def test_a_file_from_a_newer_app_is_refused(tmp_path):
    db.init_db(tmp_path / "phr.db")
    with sqlite3.connect(tmp_path / "phr.db") as connection:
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


def test_an_unreadable_value_survives_a_backup_round_trip(tmp_path):
    path, person, _lab_id = _lab(tmp_path, numeric_value="trace")
    copy = tmp_path / "copy.db"
    db.init_db(copy)
    db.import_all_tables(db.export_all_tables(db_path=path), db_path=copy)
    assert db.export_all_tables(db_path=copy) == db.export_all_tables(db_path=path)
    assert "unreadable_values" not in imports_exports.export_json_backup(db_path=path, person_id=person)


@pytest.mark.parametrize(
    ("column", "value"), [("flag", "Very high"), ("reference_low", "low"), ("lab_date", "2026-02-30"), ("numeric_value", float("inf"))]
)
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


def test_a_percent_sign_in_a_search_is_a_percent_sign(tmp_path):
    path, person, _lab_id = _lab(tmp_path, test_name="Oxygen 100%")
    services.create_item("lab_results", person, {"test_name": "Oxygen 100", "lab_date": "2026-01-01"}, db_path=path)
    assert [row["test_name"] for row in services.filter_labs(person, test_search="100%", db_path=path)] == ["Oxygen 100%"]


def test_a_hosted_copy_uploads_every_module_the_api_imports():
    """Vercel gets only what .vercelignore names, so a missing module fails there and nowhere else."""
    code = "import sys, backend.main; print('\\n'.join(str(m.__file__) for m in sys.modules.values() if getattr(m, '__file__', None)))"
    loaded = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    local = {Path(name).relative_to(ROOT).parts[0] for name in loaded if Path(name).is_relative_to(ROOT) and ".venv" not in name}
    allowed = {line[2:].strip() for line in (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines() if line.startswith("!/")}
    assert local - {"backend"} and local <= allowed
