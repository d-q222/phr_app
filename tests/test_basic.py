import inspect
import json
import sqlite3
import sys
import threading
import time
from datetime import date
from io import StringIO
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_chat  # noqa: E402
import body_map_services  # noqa: E402
import db  # noqa: E402
import fhir  # noqa: E402
import imports_exports  # noqa: E402
import insights  # noqa: E402
import security  # noqa: E402
import services  # noqa: E402
import validation  # noqa: E402
from backend.transfer import IMPORT_FAILURES  # noqa: E402

# The API turns each of these into an explained answer (backend/transfer.py, backend/main.py).
ANSWERED_FAILURES = (*IMPORT_FAILURES, db.RecordRejected, db.DatabaseBusyError)

CHILD_TABLE_SEEDS = {
    "allergies": {"allergen": "Peanuts", "severity": "Severe"},
    "medications": {"name": "Med A"},
    "lab_results": {"test_name": "A1c", "lab_date": "2026-01-01"},
    "health_entries": {"title": "Headache", "entry_date": "2026-01-01"},
    "appointments": {"title": "Checkup", "appointment_date": "2026-01-01"},
    "reminders": {"reminder_type": "Lab", "title": "Draw", "due_date": "2026-01-01"},
    "wearable_records": {
        "metric_type": "Steps",
        "value": 100,
        "timestamp": "2026-01-01T08:00:00",
    },
    "conditions": {"condition_name": "Asthma"},
}


@pytest.mark.sqlite_only
def test_database_initializes(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    assert db_path.exists()
    with sqlite3.connect(db_path) as connection:
        table_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        index_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
    assert {
        "people",
        "allergies",
        "medications",
        "lab_results",
        "health_entries",
        "appointments",
        "reminders",
        "wearable_records",
    }.issubset(table_names)
    assert {
        "idx_lab_results_person_date",
        "idx_health_entries_person_date",
        "idx_reminders_person_due_status",
        "idx_wearable_records_person_timestamp",
    }.issubset(index_names)


def test_clean_payload_passes_non_string_values_through_untouched():
    """`value == ""` is a no-op for a date or a number, and must not raise on the way past.

    Every existing call site passes strings, so nothing pinned what happens when a widget hands back
    a `datetime.date` or an int. `severity` is 0 deliberately: it is falsy but not blank, so a
    comprehension written `if not value` would erase it, and a recorded 0 is a real reading rather
    than an absence -- the same distinction `clean_payload` already draws for `numeric_value`.
    """
    cleaned = validation.clean_payload(
        "health_entries",
        {"entry_date": date(2026, 1, 2), "severity": 0, "title": "", "notes": None},
    )

    assert cleaned["entry_date"] == date(2026, 1, 2)
    assert cleaned["severity"] == 0
    assert cleaned["title"] is None
    assert cleaned["notes"] is None


def test_person_medication_active_filter_lab_latest_password_reminder_insights_backup_and_csv(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)

    person_id = services.create_person({"name": "Test Person"}, db_path=db_path)
    person = services.get_person(person_id, db_path=db_path)
    assert person["name"] == "Test Person"

    services.create_item(
        "medications",
        person_id,
        {"name": "Med A", "status": "Active", "dose": "10 mg"},
        db_path=db_path,
    )
    services.create_item(
        "medications",
        person_id,
        {"name": "Med B", "status": "Stopped"},
        db_path=db_path,
    )
    active = services.active_medications(person_id, db_path=db_path)
    assert [row["name"] for row in active] == ["Med A"]

    services.create_item(
        "lab_results",
        person_id,
        {
            "test_name": "A1c",
            "result_value": "5.5",
            "numeric_value": 5.5,
            "flag": "Normal",
            "lab_date": "2026-01-01",
        },
        db_path=db_path,
    )
    services.create_item(
        "lab_results",
        person_id,
        {
            "test_name": "A1c",
            "result_value": "6.0",
            "numeric_value": 6.0,
            "flag": "High",
            "lab_date": "2026-02-01",
        },
        db_path=db_path,
    )
    latest = services.latest_labs(person_id, db_path=db_path)
    assert len(latest) == 1
    assert latest[0]["result_value"] == "6.0"

    stored_hash = security.hash_password("secret")
    assert security.verify_password("secret", stored_hash)
    assert not security.verify_password("wrong", stored_hash)

    services.create_item(
        "reminders",
        person_id,
        {"reminder_type": "Lab", "title": "Repeat test", "due_date": "2020-01-01", "status": "Upcoming"},
        db_path=db_path,
    )
    assert services.overdue_reminders(person_id, db_path=db_path)[0]["title"] == "Repeat test"

    context = insights.collect_health_context(
        person_id,
        None,
        include_appointments=False,
        include_wearables=False,
        db_path=db_path,
    )
    report = insights.generate_rule_based_insights(context)
    assert "Health Insights Report" in report
    assert insights.DISCLAIMER in report

    backup = imports_exports.export_json_backup(db_path=db_path)
    assert '"people"' in backup
    assert '"medications"' in backup

    csv_text = (
        "test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes\n"
        "LDL,120,120,mg/dL,0,100,High,2026-03-01,\n"
    )
    result = imports_exports.import_labs_csv(StringIO(csv_text), person_id, db_path=db_path)
    assert result["imported"] == 1
    assert result["skipped"] == []


def test_json_restore_upserts_existing_records_without_deleting_children(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Original Name"}, db_path=db_path)
    services.create_item(
        "medications",
        person_id,
        {"name": "Med A", "status": "Active"},
        db_path=db_path,
    )

    backup = json.loads(imports_exports.export_json_backup(db_path=db_path))
    backup["tables"]["people"][0]["name"] = "Restored Name"

    imports_exports.import_json_backup(json.dumps(backup), clear_existing=False, db_path=db_path)

    assert services.get_person(person_id, db_path=db_path)["name"] == "Restored Name"
    meds = services.list_items("medications", person_id, db_path=db_path)
    assert len(meds) == 1
    assert meds[0]["name"] == "Med A"


def test_json_restore_rejects_malformed_backup_shapes(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)

    with pytest.raises(ValueError, match="Backup JSON must be an object"):
        imports_exports.import_json_backup("[]", db_path=db_path)

    with pytest.raises(ValueError, match="tables"):
        imports_exports.import_json_backup('{"tables": []}', db_path=db_path)

    with pytest.raises(ValueError, match="must be a list"):
        imports_exports.import_json_backup('{"tables": {"people": {}}}', db_path=db_path)

    with pytest.raises(ValueError, match="non-object"):
        imports_exports.import_json_backup('{"tables": {"people": [1]}}', db_path=db_path)


def test_invalid_reminder_dates_are_skipped_in_due_calculations(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Reminder Person"}, db_path=db_path)
    services.create_item(
        "reminders",
        person_id,
        {"reminder_type": "Lab", "title": "Bad date", "due_date": "not-a-date", "status": "Upcoming"},
        db_path=db_path,
    )
    services.create_item(
        "reminders",
        person_id,
        {"reminder_type": "Lab", "title": "Overdue", "due_date": "2020-01-01", "status": "Upcoming"},
        db_path=db_path,
    )

    assert [row["title"] for row in services.overdue_reminders(person_id, db_path=db_path)] == ["Overdue"]
    assert services.due_soon_reminders(person_id, db_path=db_path) == []


def test_delete_person_removes_child_records(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Delete Me"}, db_path=db_path)
    services.create_item("allergies", person_id, {"allergen": "Dust"}, db_path=db_path)
    services.create_item("medications", person_id, {"name": "Med A"}, db_path=db_path)
    services.create_item("lab_results", person_id, {"test_name": "A1c", "lab_date": "2026-01-01"}, db_path=db_path)

    services.delete_person(person_id, db_path=db_path)

    assert services.get_person(person_id, db_path=db_path) is None
    assert db.list_records("allergies", person_id=person_id, db_path=db_path) == []
    assert db.list_records("medications", person_id=person_id, db_path=db_path) == []
    assert db.list_records("lab_results", person_id=person_id, db_path=db_path) == []


def test_delete_person_rolls_back_every_child_when_parent_delete_fails(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Keep Me"}, db_path=db_path)
    snapshots = {}
    for table, payload in CHILD_TABLE_SEEDS.items():
        record_id = services.create_item(table, person_id, payload, db_path=db_path)
        snapshots[table] = db.get_record(table, record_id, db_path=db_path)

    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """CREATE TRIGGER block_person_delete BEFORE DELETE ON people
            BEGIN SELECT RAISE(ABORT, 'blocked parent delete'); END"""
        )

    with pytest.raises(db.RecordRejected, match="blocked parent delete"):
        services.delete_person(person_id, db_path=db_path)

    assert services.get_person(person_id, db_path=db_path)["name"] == "Keep Me"
    for table, snapshot in snapshots.items():
        assert db.get_record(table, snapshot["id"], db_path=db_path) == snapshot


def _two_profiles_with_allergies(tmp_path):
    """Alice and Bob, each with one allergy. Returns (db_path, alice, bob, bob_record_id)."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    services.create_item("allergies", alice, {"allergen": "Penicillin"}, db_path=db_path)
    bob_record = services.create_item(
        "allergies", bob, {"allergen": "Peanuts", "severity": "Severe"}, db_path=db_path
    )
    return db_path, alice, bob, bob_record


def test_update_item_rejects_a_record_owned_by_another_profile(tmp_path):
    db_path, alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)

    with pytest.raises(db.RecordNotFound):
        services.update_item(
            "allergies",
            person_id=alice,
            record_id=bob_record,
            data={"allergen": "Overwritten"},
            db_path=db_path,
        )

    survivor = db.get_record("allergies", bob_record, db_path=db_path)
    assert survivor["allergen"] == "Peanuts"
    assert survivor["severity"] == "Severe"
    assert survivor["person_id"] == bob


def test_delete_item_rejects_a_record_owned_by_another_profile(tmp_path):
    db_path, alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)

    with pytest.raises(db.RecordNotFound):
        services.delete_item("allergies", person_id=alice, record_id=bob_record, db_path=db_path)

    assert db.get_record("allergies", bob_record, db_path=db_path) is not None
    assert [row["allergen"] for row in db.list_records("allergies", person_id=bob, db_path=db_path)] == [
        "Peanuts"
    ]


def test_update_and_delete_still_work_for_the_owning_profile(tmp_path):
    db_path, _alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)

    services.update_item(
        "allergies", person_id=bob, record_id=bob_record, data={"allergen": "Tree nuts"}, db_path=db_path
    )
    assert db.get_record("allergies", bob_record, db_path=db_path)["allergen"] == "Tree nuts"

    services.delete_item("allergies", person_id=bob, record_id=bob_record, db_path=db_path)
    assert db.get_record("allergies", bob_record, db_path=db_path) is None


def test_update_item_rejects_a_record_id_that_does_not_exist(tmp_path):
    db_path, alice, _bob, bob_record = _two_profiles_with_allergies(tmp_path)

    with pytest.raises(db.RecordNotFound):
        services.update_item(
            "allergies", person_id=alice, record_id=bob_record + 999, data={"allergen": "X"}, db_path=db_path
        )


def test_person_and_record_ids_are_keyword_only_on_scoped_writes():
    """Swapping two adjacent ints would be a silent isolation failure, so positional is banned."""
    for fn in (services.update_item, services.delete_item):
        kinds = {
            name: param.kind
            for name, param in inspect.signature(fn).parameters.items()
            if name in {"person_id", "record_id"}
        }
        assert kinds == {
            "person_id": inspect.Parameter.KEYWORD_ONLY,
            "record_id": inspect.Parameter.KEYWORD_ONLY,
        }, f"{fn.__name__} must keep person_id/record_id keyword-only"
        signature = inspect.signature(fn).parameters
        assert signature["person_id"].default is inspect.Parameter.empty
        assert signature["record_id"].default is inspect.Parameter.empty


def test_person_scoped_write_guard_covers_every_child_table(tmp_path):
    """Each person-scoped table rejects a cross-profile write, not just allergies."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    for table, payload in CHILD_TABLE_SEEDS.items():
        record_id = services.create_item(table, bob, payload, db_path=db_path)
        protected = db.get_record(table, record_id, db_path=db_path)
        with pytest.raises(db.RecordNotFound):
            services.update_item(
                table,
                person_id=alice,
                record_id=record_id,
                data={next(iter(payload)): "tampered"},
                db_path=db_path,
            )
        with pytest.raises(db.RecordNotFound):
            services.delete_item(table, person_id=alice, record_id=record_id, db_path=db_path)
        assert db.get_record(table, record_id, db_path=db_path) == protected


def test_child_db_writes_require_non_null_person_scope(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    owner = services.create_person({"name": "Owner"}, db_path=db_path)

    for table, payload in CHILD_TABLE_SEEDS.items():
        with pytest.raises(ValueError, match="person_id is required"):
            db.create_record(table, payload, db_path=db_path)
        with pytest.raises(ValueError, match="person_id is required"):
            db.create_record(table, {**payload, "person_id": None}, db_path=db_path)
        with pytest.raises(ValueError, match="person_id is required"):
            services.create_item(table, None, payload, db_path=db_path)
        record_id = services.create_item(table, owner, payload, db_path=db_path)
        protected = db.get_record(table, record_id, db_path=db_path)
        for scope in ("omitted", None):
            update_kwargs = {} if scope == "omitted" else {"person_id": None}
            with pytest.raises(ValueError, match="person_id is required"):
                db.update_record(
                    table,
                    record_id,
                    {next(iter(payload)): "tampered"},
                    db_path=db_path,
                    **update_kwargs,
                )
            with pytest.raises(ValueError, match="person_id is required"):
                db.delete_record(table, record_id, db_path=db_path, **update_kwargs)
            assert db.get_record(table, record_id, db_path=db_path) == protected


def test_service_writes_reject_none_scope_and_preserve_victim(tmp_path):
    db_path, _alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)
    protected = db.get_record("allergies", bob_record, db_path=db_path)

    with pytest.raises(ValueError, match="person_id is required"):
        services.update_item(
            "allergies",
            person_id=None,
            record_id=bob_record,
            data={"allergen": "tampered"},
            db_path=db_path,
        )
    with pytest.raises(ValueError, match="person_id is required"):
        services.delete_item(
            "allergies", person_id=None, record_id=bob_record, db_path=db_path
        )

    assert db.get_record("allergies", bob_record, db_path=db_path) == protected
    assert services.list_items("allergies", bob, db_path=db_path) == [protected]


def test_person_id_is_immutable_during_scoped_updates(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    record_id = services.create_item(
        "allergies", alice, {"allergen": "Dust", "severity": "Moderate"}, db_path=db_path
    )
    protected = db.get_record("allergies", record_id, db_path=db_path)

    # bob = transfer attempt, alice = unchanged current owner, None = null injection:
    # the key itself is forbidden regardless of value.
    for update in (services.update_item, db.update_record):
        for injected_owner in (bob, alice, None):
            with pytest.raises(ValueError, match="person_id cannot be changed"):
                if update is services.update_item:
                    update(
                        "allergies",
                        person_id=alice,
                        record_id=record_id,
                        data={"person_id": injected_owner, "allergen": "Injected"},
                        db_path=db_path,
                    )
                else:
                    update(
                        "allergies",
                        record_id,
                        {"person_id": injected_owner, "allergen": "Injected"},
                        db_path=db_path,
                        person_id=alice,
                    )

    assert db.get_record("allergies", record_id, db_path=db_path) == protected
    assert services.list_items("allergies", bob, db_path=db_path) == []


def test_failed_owner_transfer_stays_out_of_other_profile_surfaces(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    marker = "Alice-only fictional marker"
    record_id = services.create_item(
        "health_entries",
        alice,
        {
            "entry_date": "2026-07-31",
            "title": marker,
            "body_part": "heart",
            "note": "Fictional test note",
        },
        db_path=db_path,
    )
    protected = db.get_record("health_entries", record_id, db_path=db_path)

    with pytest.raises(ValueError, match="person_id cannot be changed"):
        services.update_item(
            "health_entries",
            person_id=alice,
            record_id=record_id,
            data={"person_id": bob, "title": "Injected"},
            db_path=db_path,
        )

    assert db.get_record("health_entries", record_id, db_path=db_path) == protected
    alice_surfaces = [
        json.dumps(services.dashboard_data(alice, db_path=db_path)),
        services.generate_provider_summary(alice, db_path=db_path),
        services.generate_emergency_snapshot(alice, db_path=db_path),
        imports_exports.export_json_backup(db_path=db_path, person_id=alice),
        str(ai_chat.records_of(alice, db_path)),
    ]
    bob_surfaces = [
        json.dumps(services.dashboard_data(bob, db_path=db_path)),
        services.generate_provider_summary(bob, db_path=db_path),
        services.generate_emergency_snapshot(bob, db_path=db_path),
        imports_exports.export_json_backup(db_path=db_path, person_id=bob),
        str(ai_chat.records_of(bob, db_path)),
    ]
    assert all(marker in surface for surface in alice_surfaces)
    assert all(marker not in surface for surface in bob_surfaces)
    assert any(
        record.display_name == marker
        for record in body_map_services.get_records_for_body_part(
            alice, "heart", db_path=db_path
        )
    )
    assert not body_map_services.get_records_for_body_part(bob, "heart", db_path=db_path)


def test_ui_payload_normalization_preserves_allergy_text_and_health_severity(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Fictional Person"}, db_path=db_path)

    allergy_data = {"allergen": "Dust", "severity": "Severe"}
    assert validation.validate_allergy(allergy_data) == []
    allergy_id = services.create_item(
        "allergies",
        person_id,
        validation.clean_payload("allergies", allergy_data),
        db_path=db_path,
    )
    allergy_update = {"allergen": "Dust", "severity": "Moderate"}
    assert validation.validate_allergy(allergy_update) == []
    services.update_item(
        "allergies",
        person_id=person_id,
        record_id=allergy_id,
        data=validation.clean_payload("allergies", allergy_update),
        db_path=db_path,
    )

    health_data = {
        "entry_date": "2026-01-01",
        "title": "Headache",
        "severity": "7",
    }
    assert validation.validate_health_entry(health_data) == []
    # Assert the int conversion happens in clean_payload itself; the stored-type
    # assertions below are also satisfied by SQLite INTEGER column affinity.
    cleaned_health = validation.clean_payload("health_entries", health_data)
    assert cleaned_health["severity"] == 7
    assert type(cleaned_health["severity"]) is int
    health_id = services.create_item(
        "health_entries",
        person_id,
        cleaned_health,
        db_path=db_path,
    )
    health_update = {**health_data, "severity": "4"}
    assert validation.validate_health_entry(health_update) == []
    services.update_item(
        "health_entries",
        person_id=person_id,
        record_id=health_id,
        data=validation.clean_payload("health_entries", health_update),
        db_path=db_path,
    )

    allergy = db.get_record("allergies", allergy_id, db_path=db_path)
    health_entry = db.get_record("health_entries", health_id, db_path=db_path)
    assert allergy["severity"] == "Moderate"
    assert isinstance(allergy["severity"], str)
    assert health_entry["severity"] == 4
    assert isinstance(health_entry["severity"], int)


def test_blank_and_whitespace_severity_normalize_to_none_for_both_severity_tables():
    for table in ("allergies", "health_entries"):
        assert validation.clean_payload(table, {"severity": ""})["severity"] is None
        assert validation.clean_payload(table, {"severity": "   "})["severity"] is None
    assert validation.clean_payload("allergies", {"severity": "Severe"})["severity"] == "Severe"
    # Payloads that never mention severity must not gain a severity key.
    assert "severity" not in validation.clean_payload("allergies", {"allergen": "Dust"})


def test_a_record_reassigned_or_deleted_elsewhere_fails_closed(tmp_path):
    """The owner is checked by the statement that writes, not by an earlier read."""
    db_path, alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)
    with sqlite3.connect(db_path) as other:
        other.execute("UPDATE allergies SET person_id = ? WHERE id = ?", (alice, bob_record))
    protected = db.get_record("allergies", bob_record, db_path=db_path)

    with pytest.raises(db.RecordNotFound):
        db.update_record("allergies", bob_record, {"allergen": "stale overwrite"}, db_path=db_path, person_id=bob)
    assert db.get_record("allergies", bob_record, db_path=db_path) == protected

    with sqlite3.connect(db_path) as other:
        other.execute("DELETE FROM allergies WHERE id = ?", (bob_record,))
    with pytest.raises(db.RecordNotFound):
        db.delete_record("allergies", bob_record, db_path=db_path, person_id=alice)


def test_locked_write_uses_bounded_wait_and_clean_error(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Owner"}, db_path=db_path)
    record_id = services.create_item(
        "allergies", person_id, {"allergen": "Dust"}, db_path=db_path
    )
    monkeypatch.setattr(db, "DATABASE_BUSY_TIMEOUT_MS", 20)
    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN EXCLUSIVE")
    started = time.monotonic()
    try:
        with pytest.raises(db.DatabaseBusyError):
            services.update_item(
                "allergies",
                person_id=person_id,
                record_id=record_id,
                data={"allergen": "Duplicate"},
                db_path=db_path,
            )
    finally:
        holder.rollback()
        holder.close()

    assert time.monotonic() - started < 1
    assert db.get_record("allergies", record_id, db_path=db_path)["allergen"] == "Dust"


def test_unscoped_db_writes_reject_tables_that_are_not_person_scoped(tmp_path):
    """`people` has no person_id column; scoping it is a programming error, not a silent pass."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alice"}, db_path=db_path)

    with pytest.raises(ValueError):
        db.update_record("people", person_id, {"name": "X"}, db_path=db_path, person_id=person_id)

    # The unscoped path that services.update_person uses stays working.
    services.update_person(person_id, {"name": "Renamed"}, db_path=db_path)
    assert services.get_person(person_id, db_path=db_path)["name"] == "Renamed"


def test_selected_json_backup_excludes_other_profiles(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    selected_id = services.create_person({"name": "Selected"}, db_path=db_path)
    other_id = services.create_person({"name": "Other"}, db_path=db_path)
    services.create_item("medications", selected_id, {"name": "Selected Med"}, db_path=db_path)
    services.create_item("medications", other_id, {"name": "Other Med"}, db_path=db_path)

    backup = json.loads(imports_exports.export_json_backup(db_path=db_path, person_id=selected_id))

    assert [person["name"] for person in backup["tables"]["people"]] == ["Selected"]
    assert [med["name"] for med in backup["tables"]["medications"]] == ["Selected Med"]
    assert "Other" not in json.dumps(backup)


def test_fhir_r4_and_r5_export_and_import_round_trip(tmp_path):
    source_db_path = tmp_path / "source.db"
    target_db_path = tmp_path / "target.db"
    db.init_db(source_db_path)
    db.init_db(target_db_path)
    person_id = services.create_person(
        {
            "name": "FHIR Person",
            "date_of_birth": "1990-01-02",
            "sex": "Female",
            "relationship": "Self",
            "emergency_contact": "FHIR Contact",
        },
        db_path=source_db_path,
    )
    services.create_item("allergies", person_id, {"allergen": "Peanuts", "reaction": "Hives", "severity": "Moderate"}, db_path=source_db_path)
    services.create_item(
        "medications",
        person_id,
        {"name": "Med A", "dose": "10 mg", "frequency": "Daily", "status": "Active", "start_date": "2026-01-01"},
        db_path=source_db_path,
    )
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "LDL", "numeric_value": 120, "unit": "mg/dL", "flag": "High", "lab_date": "2026-02-01"},
        db_path=source_db_path,
    )
    services.create_item(
        "health_entries",
        person_id,
        {"entry_date": "2026-02-03", "title": "Headache", "body_system": "Neurologic", "severity": 4, "note": "Mild afternoon headache."},
        db_path=source_db_path,
    )
    services.create_item(
        "appointments",
        person_id,
        {"appointment_date": "2026-02-04", "title": "Primary care follow-up", "provider": "Dr. Example", "status": "Scheduled"},
        db_path=source_db_path,
    )
    services.create_item(
        "reminders",
        person_id,
        {"reminder_type": "Lab", "title": "Repeat LDL", "due_date": "2026-03-01", "status": "Upcoming"},
        db_path=source_db_path,
    )
    services.create_item(
        "wearable_records",
        person_id,
        {"metric_type": "Steps", "value": 7500, "unit": "steps", "timestamp": "2026-02-02", "source": "Manual"},
        db_path=source_db_path,
    )

    r4_bundle = json.loads(fhir.export_bundle("R4", db_path=source_db_path))
    r5_bundle = json.loads(fhir.export_bundle("R5", db_path=source_db_path))
    r4_medication = next(entry["resource"] for entry in r4_bundle["entry"] if entry["resource"]["resourceType"] == "MedicationStatement")
    r5_medication = next(entry["resource"] for entry in r5_bundle["entry"] if entry["resource"]["resourceType"] == "MedicationStatement")

    assert r4_bundle["resourceType"] == "Bundle"
    assert r5_bundle["resourceType"] == "Bundle"
    assert r4_medication["medicationCodeableConcept"]["text"] == "Med A"
    assert r5_medication["medication"]["concept"]["text"] == "Med A"

    patient_full_url = next(entry["fullUrl"] for entry in r5_bundle["entry"] if entry["resource"]["resourceType"] == "Patient")
    for entry in r5_bundle["entry"]:
        resource = entry["resource"]
        for key in ["patient", "subject", "for"]:
            if resource.get(key, {}).get("reference"):
                resource[key]["reference"] = patient_full_url

    result = fhir.import_bundle(json.dumps(r5_bundle), db_path=target_db_path)
    imported_person = services.list_people(db_path=target_db_path)[0]

    assert result["skipped"] == []
    assert imported_person["name"] == "FHIR Person"
    assert services.list_items("allergies", int(imported_person["id"]), db_path=target_db_path)[0]["allergen"] == "Peanuts"
    imported_medication = services.list_items("medications", int(imported_person["id"]), db_path=target_db_path)[0]
    assert imported_medication["name"] == "Med A"
    assert imported_medication["dose"] == "10 mg"
    assert imported_medication["frequency"] == "Daily"
    assert services.list_items("lab_results", int(imported_person["id"]), db_path=target_db_path)[0]["test_name"] == "LDL"
    assert services.list_items("health_entries", int(imported_person["id"]), db_path=target_db_path)[0]["title"] == "Headache"
    assert services.list_items("appointments", int(imported_person["id"]), db_path=target_db_path)[0]["title"] == "Primary care follow-up"
    assert services.list_items("reminders", int(imported_person["id"]), db_path=target_db_path)[0]["title"] == "Repeat LDL"
    assert services.list_items("wearable_records", int(imported_person["id"]), db_path=target_db_path)[0]["metric_type"] == "Steps"


def test_fhir_import_skips_bad_patient_references_and_missing_required_fields(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    bundle = {
        "resourceType": "Bundle",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "One"}]}},
            {"resource": {"resourceType": "Patient", "id": "p2", "name": [{"text": "Two"}]}},
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "bad-ref",
                    "category": [{"text": "Laboratory"}],
                    "code": {"text": "LDL"},
                    "subject": {"reference": "Patient/missing"},
                    "effectiveDateTime": "2026-01-01",
                    "valueQuantity": {"value": 120},
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "missing-date",
                    "category": [{"text": "Laboratory"}],
                    "code": {"text": "A1c"},
                    "subject": {"reference": "Patient/p1"},
                    "valueQuantity": {"value": 5.6},
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "missing-value",
                    "category": [{"text": "Wearable"}],
                    "code": {"text": "Steps"},
                    "subject": {"reference": "Patient/p1"},
                    "effectiveDateTime": "2026-01-02",
                }
            },
        ],
    }

    result = fhir.import_bundle(json.dumps(bundle), db_path=db_path)

    assert result["imported"]["people"] == 2
    assert result["imported"]["lab_results"] == 0
    assert result["imported"]["wearable_records"] == 0
    assert {item["id"] for item in result["skipped"]} == {"bad-ref", "missing-date", "missing-value"}


def _small_fhir_bundle() -> str:
    return json.dumps(
        {
            "resourceType": "Bundle",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Imported"}]}},
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "lab-1",
                        "category": [{"text": "Laboratory"}],
                        "code": {"text": "A1c"},
                        "subject": {"reference": "Patient/p1"},
                        "effectiveDateTime": "2026-01-01",
                        "valueQuantity": {"value": 5.6},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "lab-2",
                        "category": [{"text": "Laboratory"}],
                        "code": {"text": "LDL"},
                        "subject": {"reference": "Patient/p1"},
                        "effectiveDateTime": "2026-01-02",
                        "valueQuantity": {"value": 120},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "lab-3",
                        "category": [{"text": "Laboratory"}],
                        "code": {"text": "HDL"},
                        "subject": {"reference": "Patient/p1"},
                        "effectiveDateTime": "2026-01-03",
                        "valueQuantity": {"value": 55},
                    }
                },
            ],
        }
    )


def _fail_create_item_after(monkeypatch, failure_number: int) -> None:
    original_create_item = services.create_item
    calls = 0

    def failing_create_item(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == failure_number:
            raise db.DatabaseBusyError("injected busy error")
        return original_create_item(*args, **kwargs)

    monkeypatch.setattr(services, "create_item", failing_create_item)


def test_write_transaction_rolls_back_all_inserts_atomically(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)

    with pytest.raises(RuntimeError, match="abort"):
        with db.write_transaction(db_path) as connection:
            person_id = db.create_person({"name": "Temporary"}, connection=connection)
            for test_name in ("A1c", "LDL"):
                db.create_record(
                    "lab_results",
                    {"person_id": person_id, "test_name": test_name, "lab_date": "2026-01-01"},
                    connection=connection,
                )
            raise RuntimeError("abort")

    assert all(not rows for rows in db.export_all_tables(db_path=db_path).values())


@pytest.mark.sqlite_only
def test_fhir_bundle_import_opens_exactly_one_connection(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    original_connect = sqlite3.connect
    calls = 0

    def counting_connect(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counting_connect)

    result = fhir.import_bundle(_small_fhir_bundle(), db_path=db_path)

    assert result["skipped"] == []
    assert calls == 1


def test_fhir_import_is_atomic_when_an_item_fails(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    _fail_create_item_after(monkeypatch, 2)

    with pytest.raises(db.DatabaseBusyError):
        fhir.import_bundle(_small_fhir_bundle(), db_path=db_path)

    assert all(not rows for rows in db.export_all_tables(db_path=db_path).values())


def test_fhir_import_clear_existing_is_atomic_when_an_item_fails(tmp_path, monkeypatch):
    """The real worst case: clear the database, replay its OWN export, and fail partway.

    Deliberately not a foreign bundle. Replacing a database with someone else's records is a
    different operation with a different hazard -- the rows it deletes are ones no bundle here can
    restore, which is a data-loss question rather than an atomicity one. This exercises the case a
    user actually performs, and it is the case where a half-applied clear does the most damage:
    the delete lands, the restore stops halfway, and the only copy of the data was the one deleted.
    """
    db_path = tmp_path / "atomic_clear.db"
    db.init_db(db_path)
    seeded_person = services.create_person({"name": "Seeded"}, db_path=db_path)
    services.create_item(
        "lab_results",
        seeded_person,
        {"test_name": "Existing", "lab_date": "2026-01-01"},
        db_path=db_path,
    )
    own_bundle = fhir.export_bundle("R4", db_path=db_path)
    before = db.export_all_tables(db_path=db_path)
    _fail_create_item_after(monkeypatch, 1)

    with pytest.raises(db.DatabaseBusyError):
        fhir.import_bundle(own_bundle, clear_existing=True, db_path=db_path)

    assert db.export_all_tables(db_path=db_path) == before


def test_labs_csv_import_is_atomic_when_an_item_fails(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Lab Profile"}, db_path=db_path)
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "Existing", "lab_date": "2026-01-01"},
        db_path=db_path,
    )
    before = db.export_all_tables(db_path=db_path)
    _fail_create_item_after(monkeypatch, 2)
    csv_text = (
        "test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes\n"
        "A1c,5.6,5.6,%,4,6,Normal,2026-01-02,\n"
        "LDL,120,120,mg/dL,0,100,High,2026-01-03,\n"
    )

    with pytest.raises(db.DatabaseBusyError):
        imports_exports.import_labs_csv(StringIO(csv_text), person_id, db_path=db_path)

    assert db.export_all_tables(db_path=db_path) == before


def test_wearables_csv_import_is_atomic_when_an_item_fails(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Wearable Profile"}, db_path=db_path)
    services.create_item(
        "wearable_records",
        person_id,
        {"metric_type": "Steps", "value": 50, "timestamp": "2026-01-01"},
        db_path=db_path,
    )
    before = db.export_all_tables(db_path=db_path)
    _fail_create_item_after(monkeypatch, 2)
    csv_text = (
        "metric_type,value,unit,timestamp,source\n"
        "Steps,100,steps,2026-01-02,Manual\n"
        "Steps,200,steps,2026-01-03,Manual\n"
    )

    with pytest.raises(db.DatabaseBusyError):
        imports_exports.import_wearables_csv(StringIO(csv_text), person_id, db_path=db_path)

    assert db.export_all_tables(db_path=db_path) == before


def test_write_transaction_with_omitted_db_path_uses_db_path(tmp_path, monkeypatch):
    db_path = tmp_path / "default.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    with db.write_transaction() as connection:
        person_id = services.create_person({"name": "Default Path"}, connection=connection)
        services.create_item(
            "conditions", person_id, {"condition_name": "Asthma"}, connection=connection
        )

    assert [person["name"] for person in services.list_people()] == ["Default Path"]
    assert services.list_items("conditions", person_id)[0]["condition_name"] == "Asthma"


def test_create_record_without_connection_keeps_per_call_path_working(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)

    person_id = db.create_person({"name": "Per Call"}, db_path=db_path)
    record_id = db.create_record(
        "lab_results",
        {"person_id": person_id, "test_name": "A1c", "lab_date": "2026-01-01"},
        db_path=db_path,
    )

    assert db.get_record("people", person_id, db_path=db_path)["name"] == "Per Call"
    assert db.get_record("lab_results", record_id, db_path=db_path)["test_name"] == "A1c"


def _condition_bundle(entries):
    return json.dumps({"resourceType": "Bundle", "entry": [{"resource": r} for r in entries]})


def test_fhir_condition_import_lands_rows_scoped_to_their_patient(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "One"}]},
            {"resourceType": "Patient", "id": "p2", "name": [{"text": "Two"}]},
            {
                "resourceType": "Condition",
                "id": "c1",
                "code": {"text": "Hypothyroidism"},
                "subject": {"reference": "Patient/p1"},
                "recordedDate": "2024-09-15",
                "recorder": {"display": "Endocrinologist"},
                "note": [{"text": "Monitored quarterly."}],
            },
            {
                "resourceType": "Condition",
                "id": "c2",
                "code": {"coding": [{"display": "Gout"}]},
                "subject": {"reference": "Patient/p2"},
                "onsetDateTime": "2024-11-02T00:00:00Z",
            },
        ]
    )

    result = fhir.import_bundle(payload, db_path=db_path)

    assert result["skipped"] == []
    assert result["imported"]["conditions"] == 2
    people = {person["name"]: int(person["id"]) for person in services.list_people(db_path=db_path)}
    first = services.list_items("conditions", people["One"], db_path=db_path)
    second = services.list_items("conditions", people["Two"], db_path=db_path)
    assert [row["condition_name"] for row in first] == ["Hypothyroidism"]
    assert first[0]["source"] == "Endocrinologist"
    assert first[0]["noted_date"] == "2024-09-15"
    assert first[0]["notes"] == "Monitored quarterly."
    # code.coding[].display is the fallback path, and onsetDateTime the fallback date.
    assert [row["condition_name"] for row in second] == ["Gout"]
    assert second[0]["noted_date"] == "2024-11-02"


def test_fhir_condition_import_blanks_a_source_outside_the_controlled_vocabulary(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "One"}]},
            {
                "resourceType": "Condition",
                "id": "c1",
                "code": {"text": "Asthma"},
                "recorder": {"display": "Dr. Someone at Some Clinic"},
            },
        ]
    )

    result = fhir.import_bundle(payload, db_path=db_path)

    assert result["skipped"] == []
    person_id = int(services.list_people(db_path=db_path)[0]["id"])
    row = services.list_items("conditions", person_id, db_path=db_path)[0]
    # Blank, not the raw display: inventing a vocabulary value would have the rest of the app treat
    # an arbitrary string as a real provider category.
    assert row["source"] in (None, "")


def test_fhir_condition_import_ignores_clinical_status(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "One"}]},
            {
                "resourceType": "Condition",
                "id": "c1",
                "code": {"text": "Gout"},
                "clinicalStatus": {"coding": [{"code": "resolved"}]},
                "verificationStatus": {"coding": [{"code": "confirmed"}]},
            },
        ]
    )

    result = fhir.import_bundle(payload, db_path=db_path)

    assert result["skipped"] == []
    person_id = int(services.list_people(db_path=db_path)[0]["id"])
    row = services.list_items("conditions", person_id, db_path=db_path)[0]
    # The schema stores no status. Nothing may smuggle "resolved" or "confirmed" into another column.
    assert "resolved" not in json.dumps(dict(row)).lower()
    assert "confirmed" not in json.dumps(dict(row)).lower()


def test_fhir_condition_without_a_name_is_skipped_rather_than_named_unknown(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "One"}]},
            {"resourceType": "Condition", "id": "nameless", "subject": {"reference": "Patient/p1"}},
        ]
    )

    result = fhir.import_bundle(payload, db_path=db_path)

    assert result["imported"]["conditions"] == 0
    assert [item["id"] for item in result["skipped"]] == ["nameless"]
    person_id = int(services.list_people(db_path=db_path)[0]["id"])
    # Deliberately unlike "Unknown allergen"/"Unknown test": an unnamed condition would surface in
    # the tracked-condition list and the Emergency Snapshot, asserting an illness nobody can name.
    assert services.list_items("conditions", person_id, db_path=db_path) == []


def test_fhir_export_still_emits_no_condition_resources(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Exporter"}, db_path=db_path)
    services.create_item(
        "conditions",
        person_id,
        {"condition_name": "Hypothyroidism", "source": "Endocrinologist"},
        db_path=db_path,
    )

    exported = json.loads(fhir.export_bundle(person_id=person_id, db_path=db_path))

    types = [entry["resource"]["resourceType"] for entry in exported["entry"]]
    # Import is supported, export deliberately is not: a FHIR Condition expects a clinicalStatus
    # this schema has no basis for, and emitting one writes an unfounded claim into a file other
    # software ingests as fact.
    assert "Condition" not in types


def test_fhir_import_without_clear_existing_preserves_existing_conditions(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    existing_id = services.create_person({"name": "Already Here"}, db_path=db_path)
    services.create_item(
        "conditions", existing_id, {"condition_name": "Prediabetes"}, db_path=db_path
    )
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "Newcomer"}]},
            {"resourceType": "Condition", "id": "c1", "code": {"text": "Asthma"}},
        ]
    )

    result = fhir.import_bundle(payload, clear_existing=False, db_path=db_path)

    assert result["skipped"] == []
    # `conditions` is in db.TABLES, so clear_existing=True would wipe it. The additive path must
    # leave existing profiles exactly as they were.
    assert [row["condition_name"] for row in services.list_items("conditions", existing_id, db_path=db_path)] == ["Prediabetes"]
    assert len(services.list_people(db_path=db_path)) == 2


def test_fhir_patient_note_extension_overrides_the_generic_import_note(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = _condition_bundle(
        [
            {
                "resourceType": "Patient",
                "id": "with-note",
                "name": [{"text": "Noted"}],
                "extension": [
                    {"url": fhir.PROFILE_NOTES_EXTENSION_URL, "valueString": "Records span 24 months."}
                ],
            },
            {"resourceType": "Patient", "id": "no-note", "name": [{"text": "Plain"}]},
        ]
    )

    fhir.import_bundle(payload, db_path=db_path)

    notes = {person["name"]: person["notes"] for person in services.list_people(db_path=db_path)}
    # The Dashboard renders this string directly, so an imported profile would otherwise read
    # "Imported from FHIR." where every other profile shows a real summary.
    assert notes["Noted"] == "Records span 24 months."
    assert notes["Plain"] == "Imported from FHIR."


def _fhir_uploader(test_app):
    return next(widget for widget in test_app.file_uploader if widget.label == "Import FHIR Bundle")


SMALL_BUNDLE = json.dumps(
    {
        "resourceType": "Bundle",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Uploaded Person"}]}},
            {"resource": {"resourceType": "Condition", "id": "c1", "code": {"text": "Gout"}}},
        ],
    }
).encode()


@pytest.mark.parametrize(
    "label, payload, importer",
    [
        # A syntactically valid JSON document of the wrong shape: reaches attribute access on a list.
        ("bundle that is a bare list", "[]", "fhir"),
        # Structurally valid backup naming a parent row that does not exist: sqlite3.IntegrityError.
        ("backup with an orphan foreign key", json.dumps({"version": 1, "tables": {"allergies": [{"id": 1, "person_id": 999, "allergen": "X"}]}}), "backup"),
    ],
)
def test_every_import_failure_is_one_the_api_answers(tmp_path, label, payload, importer):
    """Anything else would answer a bare 500 with no explanation.

    Neither is a `ValueError`: the first raises AttributeError inside the bundle parser, the second
    sqlite3.IntegrityError inside the write. Enumerating only the obvious exception types is how the
    friendly failure message gets bypassed.
    """
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    call = (
        (lambda: fhir.import_bundle(payload, db_path=db_path))
        if importer == "fhir"
        else (lambda: imports_exports.import_json_backup(payload, db_path=db_path))
    )

    with pytest.raises(ANSWERED_FAILURES):
        call()


@pytest.mark.sqlite_only
def test_labs_csv_import_opens_exactly_one_connection(tmp_path, monkeypatch):
    """Without this the CSV atomicity tests could pass with a nested-connection bug still present:
    a second connection would raise DatabaseBusyError immediately, which is what they assert."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Counter"}, db_path=db_path)
    csv_text = "test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes\n" + "".join(
        f"A1c,5.{index},5.{index},%,4.0,5.6,Normal,2026-01-0{index + 1},\n" for index in range(5)
    )
    connections = {"count": 0}
    real_connect = sqlite3.connect

    def counting(*args, **kwargs):
        connections["count"] += 1
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counting)
    imports_exports.import_labs_csv(StringIO(csv_text), person_id, db_path=db_path)

    assert connections["count"] == 1
    assert len(services.list_items("lab_results", person_id, db_path=db_path)) == 5


def test_json_restore_rolls_back_a_clear_existing_that_fails_mid_write(tmp_path):
    """The worst case for the restore path: the clear must not survive a failed reload."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    keeper = services.create_person({"name": "Pre-existing"}, db_path=db_path)
    services.create_item("lab_results", keeper, {"test_name": "A1c", "lab_date": "2026-01-01"}, db_path=db_path)
    # Valid shape, but the allergy names a person the payload never creates.
    payload = json.dumps(
        {"version": 1, "tables": {"people": [{"id": 5, "name": "Replacement", "created_at": "x", "updated_at": "x"}],
                                  "allergies": [{"id": 1, "person_id": 999, "allergen": "Nuts"}]}}
    )

    with pytest.raises(ANSWERED_FAILURES):
        imports_exports.import_json_backup(payload, clear_existing=True, db_path=db_path)

    assert [person["name"] for person in services.list_people(db_path=db_path)] == ["Pre-existing"]
    assert len(services.list_items("lab_results", keeper, db_path=db_path)) == 1


def test_latest_labs_tie_breaks_same_day_by_newer_record(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Lab Person"}, db_path=db_path)
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "A1c", "result_value": "5.6", "lab_date": "2026-01-01"},
        db_path=db_path,
    )
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "A1c", "result_value": "5.9", "lab_date": "2026-01-01"},
        db_path=db_path,
    )

    assert services.latest_labs(person_id, db_path=db_path)[0]["result_value"] == "5.9"


def test_json_restore_rejects_semantically_invalid_rows(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    payload = {
        "tables": {
            "medications": [{"person_id": 1, "name": "Med", "status": "Invalid"}],
            "lab_results": [{"person_id": 1, "test_name": "A1c", "flag": "Invalid", "lab_date": "2026-01-01"}],
        }
    }

    with pytest.raises(ValueError, match="medications.*Medication status"):
        imports_exports.import_json_backup(json.dumps(payload), db_path=db_path)


def test_malformed_wearable_values_do_not_crash_summaries():
    context = {"wearables": [{"metric_type": "Steps", "value": "bad"}, {"metric_type": "Weight", "value": "bad"}]}

    assert "No strong trends were detected" in insights.generate_rule_based_insights(context)


def test_delete_person_missing_id_raises_and_rolls_back(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    keeper = services.create_person({"name": "Keeper"}, db_path=db_path)
    keeper_record = services.create_item(
        "allergies", keeper, {"allergen": "Dust"}, db_path=db_path
    )
    missing_id = keeper + 999
    # Raw connections leave foreign keys OFF, so an orphan child row can be seeded;
    # the missing-parent delete must roll back the child DELETE that matched it.
    orphan_connection = sqlite3.connect(db_path)
    cursor = orphan_connection.execute(
        "INSERT INTO allergies (person_id, allergen, created_at, updated_at) VALUES (?,?,?,?)",
        (missing_id, "Orphan", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
    )
    orphan_id = cursor.lastrowid
    orphan_connection.commit()
    orphan_connection.close()

    with pytest.raises(db.RecordNotFound):
        services.delete_person(missing_id, db_path=db_path)

    assert db.get_record("allergies", orphan_id, db_path=db_path)["allergen"] == "Orphan"
    assert db.get_record("allergies", keeper_record, db_path=db_path) is not None


def test_non_busy_operational_errors_propagate_untranslated(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Owner"}, db_path=db_path)
    with sqlite3.connect(db_path) as connection:
        connection.execute("DROP TABLE wearable_records")

    with pytest.raises(sqlite3.OperationalError):
        db.update_record(
            "wearable_records", 1, {"value": 1}, db_path=db_path, person_id=person_id
        )


def test_init_db_busy_maps_to_database_busy_error(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    monkeypatch.setattr(db, "DATABASE_BUSY_TIMEOUT_MS", 20)
    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(db.DatabaseBusyError):
            db.init_db(db_path)
    finally:
        holder.rollback()
        holder.close()


def test_child_table_seeds_cover_every_person_scoped_table():
    person_scoped = {t for t, columns in db.TABLE_COLUMNS.items() if "person_id" in columns}
    assert set(CHILD_TABLE_SEEDS) == person_scoped


def test_create_record_rejects_person_id_for_unscoped_tables(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    with pytest.raises(ValueError, match="not person-scoped"):
        db.create_record("people", {"name": "Ghost", "person_id": 7}, db_path=db_path)
    with pytest.raises(ValueError, match="not person-scoped"):
        services.create_item("people", 7, {"name": "Ghost"}, db_path=db_path)
    assert services.list_people(db_path=db_path) == []


def _fake_provider_response(raw):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self, amt=None):
            return raw

    return FakeResponse()


@pytest.mark.sqlite_only
def test_omitted_db_path_resolves_at_call_time_not_import_time(tmp_path, monkeypatch):
    """A bare call must honour a repointed db.DB_PATH.

    This is the property that import-time `db_path=db.DB_PATH` defaults silently broke:
    the default froze the real database into the function object, so the patch below
    could never reach it.
    """
    patched = tmp_path / "late_bound.db"
    monkeypatch.setattr(db, "DB_PATH", patched)
    db.init_db(patched)

    person_id = services.create_person({"name": "Late Bound"})

    assert patched.exists()
    assert [row["name"] for row in services.list_people()] == ["Late Bound"]
    assert services.get_person(person_id)["name"] == "Late Bound"


# --- Chronic conditions (person-scoped record type) ---------------------------------------------


def _two_profiles_with_conditions(tmp_path):
    """Alice and Bob, each with one condition. Returns (db_path, alice, bob, bob_record_id)."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    services.create_item(
        "conditions", alice, {"condition_name": "Diabetes", "source": "Endocrinologist"}, db_path=db_path
    )
    bob_record = services.create_item(
        "conditions", bob, {"condition_name": "Hypertension", "source": "Cardiologist"}, db_path=db_path
    )
    return db_path, alice, bob, bob_record


def test_condition_crud_round_trip(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alex"}, db_path=db_path)

    record_id = services.create_item(
        "conditions",
        person_id,
        {"condition_name": "Diabetes", "source": "Endocrinologist", "noted_date": "2026-01-15"},
        db_path=db_path,
    )
    rows = services.tracked_conditions(person_id, db_path=db_path)
    assert [row["condition_name"] for row in rows] == ["Diabetes"]
    assert rows[0]["source"] == "Endocrinologist"

    services.update_item(
        "conditions",
        person_id=person_id,
        record_id=record_id,
        data={"source": "Primary Care"},
        db_path=db_path,
    )
    assert services.tracked_conditions(person_id, db_path=db_path)[0]["source"] == "Primary Care"

    services.delete_item("conditions", person_id=person_id, record_id=record_id, db_path=db_path)
    assert services.tracked_conditions(person_id, db_path=db_path) == []


def test_tracked_conditions_orders_by_name_ascending(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alex"}, db_path=db_path)
    for name in ("Hypertension", "Asthma", "Diabetes"):
        services.create_item("conditions", person_id, {"condition_name": name}, db_path=db_path)

    names = [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)]
    assert names == ["Asthma", "Diabetes", "Hypertension"]


def test_validate_condition_accepts_and_rejects():
    assert validation.validate_condition(
        {"condition_name": "Diabetes", "source": "Endocrinologist", "noted_date": "2026-01-15"}
    ) == []
    # A blank source is allowed; the column is optional.
    assert validation.validate_condition({"condition_name": "Diabetes", "source": ""}) == []
    assert validation.validate_condition({"condition_name": ""}) == ["Condition name is required."]
    assert validation.validate_condition(
        {"condition_name": "Diabetes", "source": "Astrologer"}
    ) != []
    assert validation.validate_condition(
        {"condition_name": "Diabetes", "noted_date": "not-a-date"}
    ) != []


def test_validate_condition_does_not_mutate_input():
    data = {"condition_name": "Diabetes", "source": "Endocrinologist"}
    validation.validate_condition(data)
    assert data == {"condition_name": "Diabetes", "source": "Endocrinologist"}


def test_conditions_are_isolated_between_profiles(tmp_path):
    db_path, alice, bob, _ = _two_profiles_with_conditions(tmp_path)

    alice_names = [row["condition_name"] for row in services.tracked_conditions(alice, db_path=db_path)]
    bob_names = [row["condition_name"] for row in services.tracked_conditions(bob, db_path=db_path)]
    assert alice_names == ["Diabetes"]
    assert bob_names == ["Hypertension"]

    alice_dashboard = services.dashboard_data(alice, db_path=db_path)
    assert [row["condition_name"] for row in alice_dashboard["conditions"]] == ["Diabetes"]
    assert "Hypertension" not in json.dumps(alice_dashboard)


def test_selected_json_backup_excludes_other_profiles_conditions(tmp_path):
    db_path, alice, _, _ = _two_profiles_with_conditions(tmp_path)

    backup = json.loads(imports_exports.export_json_backup(db_path=db_path, person_id=alice))

    assert [row["condition_name"] for row in backup["tables"]["conditions"]] == ["Diabetes"]
    assert "Hypertension" not in json.dumps(backup)
    assert "Cardiologist" not in json.dumps(backup)


def test_condition_update_rejects_a_record_owned_by_another_profile(tmp_path):
    db_path, alice, _, bob_record = _two_profiles_with_conditions(tmp_path)

    with pytest.raises(db.RecordNotFound):
        services.update_item(
            "conditions", person_id=alice, record_id=bob_record, data={"condition_name": "Owned"}, db_path=db_path
        )
    with pytest.raises(db.RecordNotFound):
        services.delete_item("conditions", person_id=alice, record_id=bob_record, db_path=db_path)


def test_delete_person_removes_conditions_without_foreign_key_error(tmp_path):
    """Regression: conditions must be in db.TABLES or this raises IntegrityError."""
    db_path, alice, bob, _ = _two_profiles_with_conditions(tmp_path)

    db.delete_person(alice, db_path=db_path)

    assert services.tracked_conditions(alice, db_path=db_path) == []
    assert [row["condition_name"] for row in services.tracked_conditions(bob, db_path=db_path)] == [
        "Hypertension"
    ]


def test_json_backup_round_trip_preserves_conditions(tmp_path):
    """Regression: conditions must be in BACKUP_VALIDATORS or restore raises KeyError."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alex"}, db_path=db_path)
    services.create_item(
        "conditions",
        person_id,
        {"condition_name": "Diabetes", "source": "Endocrinologist", "noted_date": "2026-01-15"},
        db_path=db_path,
    )

    backup = imports_exports.export_json_backup(db_path=db_path, person_id=person_id)

    restore_path = tmp_path / "restored.db"
    db.init_db(restore_path)
    imports_exports.import_json_backup(backup, db_path=restore_path)

    restored_people = services.list_people(db_path=restore_path)
    assert len(restored_people) == 1
    rows = services.tracked_conditions(int(restored_people[0]["id"]), db_path=restore_path)
    assert [(row["condition_name"], row["source"]) for row in rows] == [("Diabetes", "Endocrinologist")]


def test_init_db_adds_conditions_table_to_a_pre_existing_database(tmp_path):
    """Schema idempotency: an older database gains the table, and re-running is a no-op."""
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    with sqlite3.connect(db_path) as connection:
        connection.execute("DROP TABLE conditions")
        connection.commit()

    db.init_db(db_path)
    db.init_db(db_path)

    person_id = services.create_person({"name": "Alex"}, db_path=db_path)
    services.create_item("conditions", person_id, {"condition_name": "Asthma"}, db_path=db_path)
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == [
        "Asthma"
    ]


# --- regressions from the 2026-08-04 independent review ---------------------------------------


def test_fhir_replace_import_refuses_to_delete_what_it_cannot_restore(tmp_path):
    """A FHIR bundle carries no Condition, so clear-and-replace used to destroy tracked conditions.

    Reproduced before the fix: export a profile's own bundle, re-import it with clear-existing, and
    every condition was gone -- while the result dict reported `conditions: 0`, which is
    indistinguishable from "the bundle had none to import". Medications and every other table came
    back, so nothing on screen suggested a loss had happened.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person", "relationship": "Self"}, db_path=database)
    services.create_item(
        "conditions",
        person_id,
        {"condition_name": "Hypertension", "source": "Primary Care", "noted_date": "2025-01-01"},
        db_path=database,
    )
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "conditions" in str(excinfo.value)
    # The refusal happens before anything is deleted, so both tables are untouched.
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=database)] == ["Hypertension"]
    assert len(services.list_items("medications", person_id, db_path=database)) == 1


def test_fhir_replace_import_refuses_to_unlock_a_password_protected_profile(tmp_path):
    """A table-level check passed this and the profile came back UNLOCKED.

    `Patient` carries name, birth date, sex, relationship and emergency contact -- and nothing for
    `profile_password_enabled`, `profile_password_hash` or `profile_password_hint`. So a protected
    profile with no conditions cleared the table-level guard, and clear-and-replace reset
    `profile_password_enabled` to 0: an import silently unlocking a profile, which is the failure
    AGENTS.md section 4 exists to prevent. Its notes were overwritten with a fixed string too.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person(
        {"name": "Protected Person", "relationship": "Self", "notes": "Keep private."}, db_path=database
    )
    db.update_record(
        "people",
        person_id,
        {
            "profile_password_enabled": 1,
            "profile_password_hash": security.hash_password("correct horse"),
            "profile_password_hint": "the usual one",
        },
        db_path=database,
    )
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    # The profile is protected, so the refusal stays generic rather than naming the categories.
    assert "some existing data" in str(excinfo.value)
    row = db.list_records("people", db_path=database)[0]
    assert row["profile_password_enabled"] == 1
    assert row["profile_password_hint"] == "the usual one"
    assert row["notes"] == "Keep private."
    assert security.verify_password("correct horse", row["profile_password_hash"])


def test_the_guard_measures_person_round_trip_loss_rather_than_declaring_it(tmp_path):
    """The premise is checked by round-tripping, so no hand-written list can drift out of date.

    The previous version declared which columns were "faithful" and the list was wrong: `sex` looked
    faithful because Male and Female survive, but `_gender_to_fhir` collapses anything outside its
    vocabulary to "unknown". Seven mutations that made a converter keep a key and drop its value
    survived the suite, because the test asserted key presence rather than value fidelity.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    services.create_person(
        {
            "name": "Test Person",
            "date_of_birth": "1990-01-01",
            "sex": "Female",
            "relationship": "Self",
            "emergency_contact": "Next Of Kin",
        },
        db_path=database,
    )
    people = db.list_records("people", db_path=database)

    # Nothing here is lossy, so nothing is reported and clear-import stays available.
    assert fhir._lossy_person_columns(people) == set()

    # Every one of those columns must actually survive both converters, by value.
    restored = fhir._person_from_patient(fhir._patient_resource(people[0]))
    for column in ("name", "date_of_birth", "sex", "relationship", "emergency_contact"):
        assert restored[column] == people[0][column], column
    # And a converter that keeps the key while dropping the value is caught, which is the whole point.
    assert fhir._lossy_person_columns([{**people[0], "sex": "Nonbinary"}]) == {"sex"}
    assert fhir._lossy_person_columns([{**people[0], "notes": "Keep private."}]) == {"notes"}


def test_a_profile_already_imported_from_fhir_can_be_replaced_again(tmp_path):
    """The guard must not block the re-import-over-the-top workflow forever.

    `_person_from_patient` stamps `notes` with "Imported from FHIR.". Treating `notes` as
    categorically unrestorable meant that after one import, every later clear-and-replace refused --
    protecting a placeholder the importer would rewrite byte-identically.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    source = tmp_path / "fhir_source.db"
    db.init_db(source)
    person_id = services.create_person({"name": "Test Person"}, db_path=source)
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=source)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=source)

    imports_exports.import_fhir_bundle(bundle, clear_existing=False, db_path=database)
    assert db.list_records("people", db_path=database)[0]["notes"] == "Imported from FHIR."

    # The same bundle again, this time replacing: nothing is at risk, so it must go through.
    result = imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert result["imported"]["medications"] == 1
    assert len(db.list_records("people", db_path=database)) == 1


def test_fhir_replace_import_still_works_when_nothing_would_be_lost(tmp_path):
    """The guard is scoped to state that actually exists, so a plain profile is unaffected."""
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person", "relationship": "Self"}, db_path=database)
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    result = imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert result["imported"]["medications"] == 1
    restored = services.list_people(db_path=database)
    assert len(restored) == 1


def test_restorability_is_asked_of_the_bundle_not_of_what_the_importer_can_parse(tmp_path):
    """The capability-derived version of this check is a trap, and a live one.

    `FHIR_VALIDATORS` is keyed by what the IMPORTER accepts; restoring after a clear needs what the
    EXPORTER emits. Those sets coincide only by accident, and the next change in this stack separates
    them -- Condition import support puts `conditions` into FHIR_VALIDATORS while `export_bundle`
    still deliberately emits none. A capability-derived guard would then stop reporting conditions as
    at risk and the original data loss would return silently.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    for table, seed in CHILD_TABLE_SEEDS.items():
        services.create_item(table, person_id, dict(seed), db_path=database)
    resources = [entry["resource"] for entry in json.loads(fhir.export_bundle("R4", db_path=database))["entry"]]

    carried = fhir.tables_this_bundle_restores(resources)

    # Whatever the exporter actually emitted is restorable; everything else in db.TABLES is not,
    # and every one of those holds a row here, so all of them must be reported.
    missing = set(db.TABLES) - carried
    assert "conditions" in missing, "the exporter emits no Condition; if that changes, revisit the guard"
    reported = fhir.unrestorable_state(database, bundle_tables=carried)
    for table in missing:
        assert table in reported, table
    # And a table the bundle does carry is not reported, so the guard is not simply refusing always.
    assert "medications" in carried
    assert "medications" not in reported


def test_the_fhir_clear_guard_sees_every_profile_not_just_the_bundle_s_own(tmp_path):
    """The clear is database-global, so the guard must be too.

    A one-profile fixture cannot tell a global count from a person-scoped one. If the guard were
    ever scoped to the bundle's Patient -- which looks like the natural response to the fact that it
    reports on profiles the importer did not choose -- then profile B could clear-import while
    profile A's conditions were destroyed, and every other test here would stay green.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    keeper = services.create_person({"name": "Profile A"}, db_path=database)
    services.create_item("conditions", keeper, {"condition_name": "Asthma"}, db_path=database)
    importer = services.create_person({"name": "Profile B"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=importer, db_path=database)

    with pytest.raises(ValueError):
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert [row["condition_name"] for row in services.tracked_conditions(keeper, db_path=database)] == ["Asthma"]


def test_the_fhir_clear_refusal_names_what_is_lost_but_never_how_much(tmp_path):
    """A locked profile's row count is health data, and this string is shown verbatim.

    AGENTS.md section 4 lists error messages among the channels a locked profile must not leak
    through, and the guard is database-global by necessity -- it sees locked profiles too.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    locked = services.create_person({"name": "Locked Profile"}, db_path=database)
    for name in ("Asthma", "Gout", "Hypertension"):
        services.create_item("conditions", locked, {"condition_name": name}, db_path=database)
    db.update_record(
        "people",
        locked,
        {"profile_password_enabled": 1, "profile_password_hash": security.hash_password("secret")},
        db_path=database,
    )
    bundle = fhir.export_bundle("R4", person_id=locked, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    message = str(excinfo.value)
    assert "3" not in message
    # A protected profile exists, so even the category is withheld -- "a profile here tracks
    # conditions" is health data about someone who locked their record.
    assert "conditions" not in message
    assert "some existing data" in message


def test_a_lab_observation_with_no_interpretation_imports_without_a_flag(tmp_path):
    """A round trip must not turn "nobody flagged this" into the recorded flag "Unknown"."""
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "Hemoglobin A1c", "numeric_value": 5.5, "unit": "%", "lab_date": "2026-01-01"},
        db_path=database,
    )
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    target = tmp_path / "fhir_target.db"
    db.init_db(target)
    imports_exports.import_fhir_bundle(bundle, clear_existing=False, db_path=target)

    imported = db.list_records("lab_results", db_path=target)[0]
    assert not imported["flag"]


def test_fhir_replace_import_refuses_when_the_bundle_omits_an_existing_profile(tmp_path):
    """Representable in FHIR is not the same as present in THIS bundle.

    Reproduced before the fix: with two profiles and a bundle exported for only one of them, the
    guard returned nothing to report, the clear deleted every row in the database, and the bundle
    rebuilt only its own patient. The other profile -- name, medications, labs, all of it -- was
    gone, and every table it used was one FHIR can represent, so a table-level check saw no risk.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    absent = services.create_person({"name": "Profile A"}, db_path=database)
    services.create_item("medications", absent, {"name": "A-med", "start_date": "2025-01-01"}, db_path=database)
    exported = services.create_person({"name": "Profile B"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=exported, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "does not contain" in str(excinfo.value)
    assert {row["name"] for row in services.list_people(db_path=database)} == {"Profile A", "Profile B"}
    assert len(services.list_items("medications", absent, db_path=database)) == 1


def test_fhir_replace_import_refuses_a_profile_sex_fhir_cannot_represent(tmp_path):
    """Per value, not per column: "Female" round-trips, "Nonbinary" does not.

    `_gender_to_fhir` collapses anything outside its vocabulary to "unknown" and `profile_form`
    takes free text, so a profile recorded as Nonbinary came back as Unknown. Flagging the whole
    column instead would block every profile that has a sex recorded at all.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person", "sex": "Nonbinary"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "sex" in str(excinfo.value)
    assert db.list_records("people", db_path=database)[0]["sex"] == "Nonbinary"
    # A representable value is not blocked by the same check.
    other = tmp_path / "fhir_ok.db"
    db.init_db(other)
    ok_id = services.create_person({"name": "Test Person", "sex": "Female"}, db_path=other)
    ok_bundle = fhir.export_bundle("R4", person_id=ok_id, db_path=other)
    imports_exports.import_fhir_bundle(ok_bundle, clear_existing=True, db_path=other)
    assert db.list_records("people", db_path=other)[0]["sex"] == "Female"


def test_the_provider_summary_reports_an_absent_lab_flag_as_absent(tmp_path):
    """"Unknown" is a flag a source can record, so it must not stand in for no flag at all."""
    database = tmp_path / "provider_summary.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "Hemoglobin A1c", "numeric_value": 5.5, "lab_date": "2026-01-01"},
        db_path=database,
    )
    services.create_item(
        "lab_results",
        person_id,
        {"test_name": "TSH", "numeric_value": 2.1, "lab_date": "2026-01-02", "flag": "Unknown"},
        db_path=database,
    )

    summary = services.generate_provider_summary(person_id, db_path=database)

    lines = {line.split(": ", 1)[1].split(" ")[0]: line for line in summary.splitlines() if line.startswith("- 2026")}
    assert "[Not flagged]" in lines["Hemoglobin"]
    assert "[Unknown]" in lines["TSH"]


def test_fhir_replace_import_refuses_a_bundle_about_a_different_person(tmp_path):
    """Matching Patient COUNTS is not the same as containing the same profiles.

    One existing profile and one unrelated incoming Patient made the counts equal, so a count-based
    check passed, the clear ran, and the existing profile was replaced by a stranger's record.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    mine = services.create_person({"name": "My Profile"}, db_path=database)
    services.create_item("medications", mine, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)

    elsewhere = tmp_path / "fhir_elsewhere.db"
    db.init_db(elsewhere)
    for _ in range(4):  # push ids past mine, so identity and not ordering is what decides
        services.create_person({"name": "Filler"}, db_path=elsewhere)
    stranger = services.create_person({"name": "Someone Else"}, db_path=elsewhere)
    foreign_bundle = fhir.export_bundle("R4", person_id=stranger, db_path=elsewhere)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(foreign_bundle, clear_existing=True, db_path=database)

    assert "does not contain" in str(excinfo.value)
    assert [row["name"] for row in services.list_people(db_path=database)] == ["My Profile"]
    assert len(services.list_items("medications", mine, db_path=database)) == 1


def test_a_bundle_of_this_database_s_own_profiles_still_replaces_cleanly(tmp_path):
    """The identity check must not block the legitimate full-database restore."""
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    first = services.create_person({"name": "Profile One"}, db_path=database)
    services.create_item("medications", first, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)
    services.create_person({"name": "Profile Two"}, db_path=database)
    whole_database = fhir.export_bundle("R4", db_path=database)

    result = imports_exports.import_fhir_bundle(whole_database, clear_existing=True, db_path=database)

    assert result["imported"]["people"] == 2
    assert sorted(row["name"] for row in services.list_people(db_path=database)) == ["Profile One", "Profile Two"]


def test_teaching_the_importer_a_new_resource_cannot_re_open_the_data_loss(tmp_path, monkeypatch):
    """Simulates the next change in this stack, which is where this guard would have failed.

    PR #12 adds Condition *import* support, putting `conditions` into `FHIR_VALIDATORS` while
    `export_bundle` still deliberately emits no Condition. Had the guard derived restorability from
    `{"people", *FHIR_VALIDATORS}`, that single addition would have made it stop reporting
    conditions as at risk -- and a full export re-imported with "clear existing" would have deleted
    every tracked condition and restored none, silently reinstating the exact loss this guard exists
    to prevent, with both branches' test suites green because neither contains both halves.

    Deriving from the payload makes that impossible, and this test pins it by teaching the importer
    the resource without teaching the exporter to emit it.
    """
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    services.create_item("conditions", person_id, {"condition_name": "Hypertension"}, db_path=database)
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)

    # The importer now understands conditions; the exporter still emits none.
    monkeypatch.setitem(fhir.FHIR_VALIDATORS, "conditions", validation.validate_condition)
    bundle = fhir.export_bundle("R4", db_path=database)
    assert "Condition" not in {entry["resource"]["resourceType"] for entry in json.loads(bundle)["entry"]}

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "conditions" in str(excinfo.value)
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=database)] == ["Hypertension"]
def test_nesting_write_transaction_fails_fast_rather_than_half_committing(tmp_path):
    """Two blocks would be two connections, so the outer's rollback would not cover the inner.

    An inner block committing before the outer writes survives the outer's rollback; an inner block
    starting after the outer has written deadlocks instead. Neither is a transaction, so the
    primitive refuses rather than appearing to work.
    """
    database = tmp_path / "nested.db"
    db.init_db(database)

    with db.write_transaction(database) as connection:
        person_id = db.create_person({"name": "Test Person"}, connection=connection)
        with pytest.raises(RuntimeError, match="already open"):
            with db.write_transaction(database):
                pass
        assert person_id

    # The refusal must not leave the flag set, or every later import on this database would fail.
    with db.write_transaction(database) as connection:
        db.create_person({"name": "Second Person"}, connection=connection)
    assert len(services.list_people(db_path=database)) == 2


def test_two_threads_importing_get_a_retryable_failure_not_a_traceback(tmp_path):
    """The nesting guard must not fire on ordinary cross-session concurrency.

    Nesting is a `with` inside a `with` -- same thread by definition. Two browser tabs importing at
    once is concurrency SQLite's busy timeout already handles, and a module-level guard turned it
    into a bare RuntimeError that the API does not catch, so the answer was a
    bare 500 instead of the retryable failure message.
    """
    database = tmp_path / "concurrent.db"
    db.init_db(database)
    started, seen = threading.Event(), {}

    def hold():
        with db.write_transaction(database) as connection:
            db.create_person({"name": "Holder"}, connection=connection)
            started.set()
            time.sleep(0.4)

    holder = threading.Thread(target=hold)
    holder.start()
    started.wait(timeout=5)
    try:
        with db.write_transaction(database) as connection:
            db.create_person({"name": "Other Tab"}, connection=connection)
        seen["exc"] = None
    except Exception as exc:  # noqa: BLE001 - the type is exactly what is under test
        seen["exc"] = exc
    holder.join()

    exc = seen["exc"]
    if exc is not None:
        assert isinstance(exc, ANSWERED_FAILURES), f"{type(exc).__name__} would render as a traceback"
        assert str(database) not in str(exc)
    # A genuine same-thread nest is still refused.
    with db.write_transaction(database):
        with pytest.raises(RuntimeError, match="already open"):
            with db.write_transaction(database):
                pass
