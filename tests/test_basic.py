import json
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date
from io import BytesIO, StringIO

import pytest

import ai_chat
import body_map_services
import db
import doctor_summary
import fhir
import imports_exports
import insights
import security
import services
import validation
import visit_services
from backend.transfer import IMPORT_FAILURES
from models import MEDICATION_STATUSES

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


def test_clean_payload_passes_non_string_values_through_untouched():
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

    [overdue] = insights.report(person_id, ["To do"], db_path=db_path)["groups"]
    assert (overdue["heading"], [line["name"] for line in overdue["lines"]]) == ("Overdue", ["Repeat test"])

    backup = imports_exports.export_json_backup(db_path=db_path)
    assert '"people"' in backup
    assert '"medications"' in backup

    csv_text = "test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes\nLDL,120,120,mg/dL,0,100,High,2026-03-01,\n"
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

    with closing(sqlite3.connect(db_path)) as connection, connection:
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
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    services.create_item("allergies", alice, {"allergen": "Penicillin"}, db_path=db_path)
    bob_record = services.create_item("allergies", bob, {"allergen": "Peanuts", "severity": "Severe"}, db_path=db_path)
    return db_path, alice, bob, bob_record


def test_update_item_rejects_a_record_id_that_does_not_exist(tmp_path):
    db_path, alice, _bob, bob_record = _two_profiles_with_allergies(tmp_path)

    with pytest.raises(db.RecordNotFound):
        services.update_item("allergies", person_id=alice, record_id=bob_record + 999, data={"allergen": "X"}, db_path=db_path)


def test_person_scoped_write_guard_covers_every_child_table(tmp_path):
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


def test_person_id_is_immutable_during_scoped_updates(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    record_id = services.create_item("allergies", alice, {"allergen": "Dust", "severity": "Moderate"}, db_path=db_path)
    protected = db.get_record("allergies", record_id, db_path=db_path)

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
        json.dumps(visit_services.home(alice, db_path)),
        doctor_summary.write(alice, db_path=db_path),
        services.generate_emergency_snapshot(alice, db_path=db_path),
        imports_exports.export_json_backup(db_path=db_path, person_id=alice),
        str(ai_chat.records_of(alice, db_path)),
    ]
    bob_surfaces = [
        json.dumps(visit_services.home(bob, db_path)),
        doctor_summary.write(bob, db_path=db_path),
        services.generate_emergency_snapshot(bob, db_path=db_path),
        imports_exports.export_json_backup(db_path=db_path, person_id=bob),
        str(ai_chat.records_of(bob, db_path)),
    ]
    assert all(marker in surface for surface in alice_surfaces)
    assert all(marker not in surface for surface in bob_surfaces)
    assert any(record.display_name == marker for record in body_map_services.get_records_for_body_part(alice, "heart", db_path=db_path))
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
    assert "severity" not in validation.clean_payload("allergies", {"allergen": "Dust"})


def test_a_record_reassigned_or_deleted_elsewhere_fails_closed(tmp_path):
    db_path, alice, bob, bob_record = _two_profiles_with_allergies(tmp_path)
    with closing(sqlite3.connect(db_path)) as other, other:
        other.execute("UPDATE allergies SET person_id = ? WHERE id = ?", (alice, bob_record))
    protected = db.get_record("allergies", bob_record, db_path=db_path)

    with pytest.raises(db.RecordNotFound):
        db.update_record("allergies", bob_record, {"allergen": "stale overwrite"}, db_path=db_path, person_id=bob)
    assert db.get_record("allergies", bob_record, db_path=db_path) == protected

    with closing(sqlite3.connect(db_path)) as other, other:
        other.execute("DELETE FROM allergies WHERE id = ?", (bob_record,))
    with pytest.raises(db.RecordNotFound):
        db.delete_record("allergies", bob_record, db_path=db_path, person_id=alice)


def test_locked_write_uses_bounded_wait_and_clean_error(tmp_path, monkeypatch):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Owner"}, db_path=db_path)
    record_id = services.create_item("allergies", person_id, {"allergen": "Dust"}, db_path=db_path)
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
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alice"}, db_path=db_path)

    with pytest.raises(ValueError):
        db.update_record("people", person_id, {"name": "X"}, db_path=db_path, person_id=person_id)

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


@pytest.mark.parametrize("version", ["R4", "R5"])
def test_fhir_keeps_every_medication_status_and_sex(tmp_path, version):
    source, target = tmp_path / "source.db", tmp_path / "target.db"
    for path in (source, target):
        db.init_db(path)
    person_id = services.create_person({"name": "Fictional Person", "sex": "F"}, db_path=source)
    for status in MEDICATION_STATUSES:
        services.create_item("medications", person_id, {"name": f"Med {status}", "status": status}, db_path=source)

    fhir.import_bundle(fhir.export_bundle(version, db_path=source), db_path=target)

    [person] = services.list_people(db_path=target)
    kept = services.list_items("medications", int(person["id"]), db_path=target)
    assert person["sex"] == "Female"
    assert {row["name"]: row["status"] for row in kept} == {f"Med {status}": status for status in MEDICATION_STATUSES}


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

    with pytest.raises(RuntimeError, match="abort"), db.write_transaction(db_path) as connection:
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
    csv_text = "metric_type,value,unit,timestamp,source\nSteps,100,steps,2026-01-02,Manual\nSteps,200,steps,2026-01-03,Manual\n"

    with pytest.raises(db.DatabaseBusyError):
        imports_exports.import_wearables_csv(StringIO(csv_text), person_id, db_path=db_path)

    assert db.export_all_tables(db_path=db_path) == before


def test_write_transaction_with_omitted_db_path_uses_db_path(tmp_path, monkeypatch):
    db_path = tmp_path / "default.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    with db.write_transaction() as connection:
        person_id = services.create_person({"name": "Default Path"}, connection=connection)
        services.create_item("conditions", person_id, {"condition_name": "Asthma"}, connection=connection)

    assert [person["name"] for person in services.list_people()] == ["Default Path"]
    assert services.list_items("conditions", person_id)[0]["condition_name"] == "Asthma"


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
    assert "Condition" not in types


def test_fhir_import_without_clear_existing_preserves_existing_conditions(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    existing_id = services.create_person({"name": "Already Here"}, db_path=db_path)
    services.create_item("conditions", existing_id, {"condition_name": "Prediabetes"}, db_path=db_path)
    payload = _condition_bundle(
        [
            {"resourceType": "Patient", "id": "p1", "name": [{"text": "Newcomer"}]},
            {"resourceType": "Condition", "id": "c1", "code": {"text": "Asthma"}},
        ]
    )

    result = fhir.import_bundle(payload, clear_existing=False, db_path=db_path)

    assert result["skipped"] == []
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
                "extension": [{"url": fhir.PROFILE_NOTES_EXTENSION_URL, "valueString": "Records span 24 months."}],
            },
            {"resourceType": "Patient", "id": "no-note", "name": [{"text": "Plain"}]},
        ]
    )

    fhir.import_bundle(payload, db_path=db_path)

    notes = {person["name"]: person["notes"] for person in services.list_people(db_path=db_path)}
    assert notes["Noted"] == "Records span 24 months."
    assert notes["Plain"] == "Imported from FHIR."


@pytest.mark.parametrize(
    ("label", "payload", "importer"),
    [
        ("bundle that is a bare list", "[]", "fhir"),
        ("backup with an orphan foreign key", json.dumps({"version": 1, "tables": {"allergies": [{"id": 1, "person_id": 999, "allergen": "X"}]}}), "backup"),
    ],
)
def test_every_import_failure_is_one_the_api_answers(tmp_path, label, payload, importer):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    call = (
        (lambda: fhir.import_bundle(payload, db_path=db_path)) if importer == "fhir" else (lambda: imports_exports.import_json_backup(payload, db_path=db_path))
    )

    with pytest.raises(ANSWERED_FAILURES):
        call()


@pytest.mark.sqlite_only
def test_labs_csv_import_opens_exactly_one_connection(tmp_path, monkeypatch):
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
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    keeper = services.create_person({"name": "Pre-existing"}, db_path=db_path)
    services.create_item("lab_results", keeper, {"test_name": "A1c", "lab_date": "2026-01-01"}, db_path=db_path)
    payload = json.dumps(
        {
            "version": 1,
            "tables": {
                "people": [{"id": 5, "name": "Replacement", "created_at": "x", "updated_at": "x"}],
                "allergies": [{"id": 1, "person_id": 999, "allergen": "Nuts"}],
            },
        }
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

    with pytest.raises(ValueError, match=r"medications.*Medication status"):
        imports_exports.import_json_backup(json.dumps(payload), db_path=db_path)


def test_readings_in_another_unit_are_never_averaged_or_compared(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id, other = (services.create_person({"name": name}, db_path=db_path) for name in ("A", "B"))
    readings = [
        ("Weight", "2026-03-01", 79, "kg"),
        ("Weight", "2026-02-01", 80, "KG "),
        ("Weight", "2026-01-01", 176, "lb"),
        ("Sleep", "2026-02-01", 7, "hours"),
        ("Sleep", "2026-01-01", 420, "minutes"),
    ]
    for metric, day, value, unit in readings:
        services.create_item("wearable_records", person_id, {"metric_type": metric, "timestamp": day, "value": value, "unit": unit}, db_path=db_path)
    services.create_item("wearable_records", other, {"metric_type": "Weight", "timestamp": "2026-04-01", "value": 55, "unit": "kg"}, db_path=db_path)

    weight, sleep = services.wearable_summary(person_id, db_path=db_path)
    assert (weight["latest"], weight["average"], weight["minimum"], weight["maximum"], weight["count"], weight["left_out"]) == (79, 79.5, 79, 80, 2, 1)
    assert (sleep["latest"], sleep["average"], sleep["left_out"]) == (7, 7, 1)
    assert "average 79.5 kg over 2 readings (1 with a different or missing unit left out)" in doctor_summary.write(person_id, db_path=db_path)

    weight_note, sleep_note = (
        insights.report(person_id, [focus], db_path=db_path)["groups"][0]["lines"][0]["note"] for focus in ("Weight", "Activity and sleep")
    )
    assert weight_note == (
        "Average 79.5 kg over 2 readings (1 with a different or missing unit left out). From 79 to 80. 1 kg lower than the first, on February 1, 2026."
    )
    assert sleep_note == "Average 7 hours over 1 reading (1 with a different or missing unit left out)."


@pytest.mark.parametrize(
    ("times", "changed"),
    [
        (["2026-12-01", "2026-11-01", "Last spring"], "10 lb lower than the first, on November 1, 2026"),
        (["2026-12-01", "2026-11-01", "9/1/2025"], "10 lb lower than the first, on November 1, 2026"),
        (["2026-12-01 8:00 pm", "2026-12-01 10:00 am", "2026-12-01 9:00 am"], "20 lb lower than the first, on December 1, 2026"),
        (["2026-12-01 20:00", "2026-12-01T08:00", "2025-12-01T23:00"], "20 lb lower than the first, on December 1, 2025"),
        (["2026-12-01 12:30 pm", "2026-12-01 12:30 am", "words"], "10 lb lower than the first, on December 1, 2026"),
    ],
)
def test_the_latest_reading_is_the_latest_in_time_however_it_was_written(tmp_path, times, changed):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "A"}, db_path=db_path)
    for taken, value in zip(times, (160, 170, 180), strict=True):
        services.create_item("wearable_records", person_id, {"metric_type": "Weight", "timestamp": taken, "value": value, "unit": "lb"}, db_path=db_path)
    [weight] = services.wearable_summary(person_id, db_path=db_path)
    assert (weight["latest"], weight["latest_timestamp"], weight["count"]) == (160, times[0], 3)
    newest, each = insights.report(person_id, ["Weight"], db_path=db_path)["groups"]
    assert newest["lines"][0]["note"].endswith(f"{changed}.")
    assert each["lines"][0]["detail"] == "160 lb"
    [*_, last] = visit_services.paired_readings(services.list_items("wearable_records", person_id, db_path=db_path))["Weight", "lb"]
    assert last[1] == "160"


def test_malformed_wearable_values_do_not_crash_summaries():
    rows = [{"metric_type": "Steps", "value": "bad"}, {"metric_type": "Weight", "value": "bad", "timestamp": "2026-01-01", "id": 1}]
    assert [insights.REPORTS[focus][0]({"wearables": rows}) for focus in ("Activity and sleep", "Weight")] == [[], []]


def test_delete_person_missing_id_raises_and_rolls_back(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    keeper = services.create_person({"name": "Keeper"}, db_path=db_path)
    keeper_record = services.create_item("allergies", keeper, {"allergen": "Dust"}, db_path=db_path)
    missing_id = keeper + 999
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
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("DROP TABLE wearable_records")

    with pytest.raises(sqlite3.OperationalError):
        db.update_record("wearable_records", 1, {"value": 1}, db_path=db_path, person_id=person_id)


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


@pytest.mark.sqlite_only
def test_omitted_db_path_resolves_at_call_time_not_import_time(tmp_path, monkeypatch):
    patched = tmp_path / "late_bound.db"
    monkeypatch.setattr(db, "DB_PATH", patched)
    db.init_db(patched)

    person_id = services.create_person({"name": "Late Bound"})

    assert patched.exists()
    assert [row["name"] for row in services.list_people()] == ["Late Bound"]
    assert services.get_person(person_id)["name"] == "Late Bound"


def _two_profiles_with_conditions(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice = services.create_person({"name": "Alice"}, db_path=db_path)
    bob = services.create_person({"name": "Bob"}, db_path=db_path)
    services.create_item("conditions", alice, {"condition_name": "Diabetes", "source": "Endocrinologist"}, db_path=db_path)
    bob_record = services.create_item("conditions", bob, {"condition_name": "Hypertension", "source": "Cardiologist"}, db_path=db_path)
    return db_path, alice, bob, bob_record


def test_tracked_conditions_orders_by_name_ascending(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person_id = services.create_person({"name": "Alex"}, db_path=db_path)
    for name in ("Hypertension", "Asthma", "Diabetes"):
        services.create_item("conditions", person_id, {"condition_name": name}, db_path=db_path)

    names = [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)]
    assert names == ["Asthma", "Diabetes", "Hypertension"]


def test_validate_condition_accepts_and_rejects():
    assert validation.validate_condition({"condition_name": "Diabetes", "source": "Endocrinologist", "noted_date": "2026-01-15"}) == []
    assert validation.validate_condition({"condition_name": "Diabetes", "source": ""}) == []
    assert validation.validate_condition({"condition_name": ""}) == ["Condition name is required."]
    assert validation.validate_condition({"condition_name": "Diabetes", "source": "Astrologer"}) != []
    assert validation.validate_condition({"condition_name": "Diabetes", "noted_date": "not-a-date"}) != []


def test_conditions_are_isolated_between_profiles(tmp_path):
    db_path, alice, bob, _ = _two_profiles_with_conditions(tmp_path)

    alice_names = [row["condition_name"] for row in services.tracked_conditions(alice, db_path=db_path)]
    bob_names = [row["condition_name"] for row in services.tracked_conditions(bob, db_path=db_path)]
    assert alice_names == ["Diabetes"]
    assert bob_names == ["Hypertension"]

    alice_snapshot = services.generate_emergency_snapshot(alice, db_path=db_path)
    assert "Diabetes" in alice_snapshot
    assert "Hypertension" not in alice_snapshot
    assert "Hypertension" not in json.dumps(visit_services.home(alice, db_path))


def test_init_db_adds_conditions_table_to_a_pre_existing_database(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("DROP TABLE conditions")
        connection.commit()

    db.init_db(db_path)
    db.init_db(db_path)

    person_id = services.create_person({"name": "Alex"}, db_path=db_path)
    services.create_item("conditions", person_id, {"condition_name": "Asthma"}, db_path=db_path)
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Asthma"]


def test_fhir_replace_import_refuses_to_delete_what_it_cannot_restore(tmp_path):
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
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=database)] == ["Hypertension"]
    assert len(services.list_items("medications", person_id, db_path=database)) == 1


def test_fhir_replace_import_refuses_to_unlock_a_password_protected_profile(tmp_path):
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Protected Person", "relationship": "Self", "notes": "Keep private."}, db_path=database)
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

    assert "some existing data" in str(excinfo.value)
    row = db.list_records("people", db_path=database)[0]
    assert row["profile_password_enabled"] == 1
    assert row["profile_password_hint"] == "the usual one"
    assert row["notes"] == "Keep private."
    assert security.verify_password("correct horse", row["profile_password_hash"])


def test_the_guard_measures_person_round_trip_loss_rather_than_declaring_it(tmp_path):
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

    assert fhir._lossy_person_columns(people) == set()

    restored = fhir.person_from_patient(fhir._patient_resource(people[0]))
    for column in ("name", "date_of_birth", "sex", "relationship", "emergency_contact"):
        assert restored[column] == people[0][column], column
    assert fhir._lossy_person_columns([{**people[0], "sex": "Nonbinary"}]) == {"sex"}
    assert fhir._lossy_person_columns([{**people[0], "notes": "Keep private."}]) == {"notes"}


def test_a_profile_already_imported_from_fhir_can_be_replaced_again(tmp_path):
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    source = tmp_path / "fhir_source.db"
    db.init_db(source)
    person_id = services.create_person({"name": "Test Person"}, db_path=source)
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=source)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=source)

    imports_exports.import_fhir_bundle(bundle, clear_existing=False, db_path=database)
    assert db.list_records("people", db_path=database)[0]["notes"] == "Imported from FHIR."

    result = imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert result["imported"]["medications"] == 1
    assert len(db.list_records("people", db_path=database)) == 1


def test_fhir_replace_import_still_works_when_nothing_would_be_lost(tmp_path):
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
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    for table, seed in CHILD_TABLE_SEEDS.items():
        services.create_item(table, person_id, dict(seed), db_path=database)
    resources = [entry["resource"] for entry in json.loads(fhir.export_bundle("R4", db_path=database))["entry"]]

    carried = fhir.tables_this_bundle_restores(resources)

    missing = set(db.TABLES) - carried
    assert "conditions" in missing, "the exporter emits no Condition; if that changes, revisit the guard"
    reported = fhir.unrestorable_state(database, bundle_tables=carried)
    for table in missing:
        assert table in reported, table
    assert "medications" in carried
    assert "medications" not in reported


def test_the_fhir_clear_guard_sees_every_profile_not_just_the_bundle_s_own(tmp_path):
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
    assert "conditions" not in message
    assert "some existing data" in message


def test_a_lab_observation_with_no_interpretation_imports_without_a_flag(tmp_path):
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
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person", "sex": "Nonbinary"}, db_path=database)
    bundle = fhir.export_bundle("R4", person_id=person_id, db_path=database)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "sex" in str(excinfo.value)
    assert db.list_records("people", db_path=database)[0]["sex"] == "Nonbinary"
    other = tmp_path / "fhir_ok.db"
    db.init_db(other)
    ok_id = services.create_person({"name": "Test Person", "sex": "Female"}, db_path=other)
    ok_bundle = fhir.export_bundle("R4", person_id=ok_id, db_path=other)
    imports_exports.import_fhir_bundle(ok_bundle, clear_existing=True, db_path=other)
    assert db.list_records("people", db_path=other)[0]["sex"] == "Female"


def test_the_provider_summary_reports_an_absent_lab_flag_as_absent(tmp_path):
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

    summary = doctor_summary.write(person_id, db_path=database)

    lines = {line.split("**")[1]: line for line in summary.splitlines() if "2026" in line and line.startswith("- **")}
    assert "[Not flagged]" in lines["Hemoglobin A1c"]
    assert "[Unknown]" in lines["TSH"]


def test_fhir_replace_import_refuses_a_bundle_about_a_different_person(tmp_path):
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    mine = services.create_person({"name": "My Profile"}, db_path=database)
    services.create_item("medications", mine, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)

    elsewhere = tmp_path / "fhir_elsewhere.db"
    db.init_db(elsewhere)
    for _ in range(4):
        services.create_person({"name": "Filler"}, db_path=elsewhere)
    stranger = services.create_person({"name": "Someone Else"}, db_path=elsewhere)
    foreign_bundle = fhir.export_bundle("R4", person_id=stranger, db_path=elsewhere)

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(foreign_bundle, clear_existing=True, db_path=database)

    assert "does not contain" in str(excinfo.value)
    assert [row["name"] for row in services.list_people(db_path=database)] == ["My Profile"]
    assert len(services.list_items("medications", mine, db_path=database)) == 1


def test_a_bundle_of_this_database_s_own_profiles_still_replaces_cleanly(tmp_path):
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
    database = tmp_path / "fhir_guard.db"
    db.init_db(database)
    person_id = services.create_person({"name": "Test Person"}, db_path=database)
    services.create_item("conditions", person_id, {"condition_name": "Hypertension"}, db_path=database)
    services.create_item("medications", person_id, {"name": "Lisinopril", "start_date": "2025-02-10"}, db_path=database)

    monkeypatch.setitem(fhir.FHIR_VALIDATORS, "conditions", validation.validate_condition)
    bundle = fhir.export_bundle("R4", db_path=database)
    assert "Condition" not in {entry["resource"]["resourceType"] for entry in json.loads(bundle)["entry"]}

    with pytest.raises(ValueError) as excinfo:
        imports_exports.import_fhir_bundle(bundle, clear_existing=True, db_path=database)

    assert "conditions" in str(excinfo.value)
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=database)] == ["Hypertension"]


def test_nesting_write_transaction_fails_fast_rather_than_half_committing(tmp_path):
    database = tmp_path / "nested.db"
    db.init_db(database)

    with db.write_transaction(database) as connection:
        person_id = db.create_person({"name": "Test Person"}, connection=connection)
        with pytest.raises(RuntimeError, match="already open"), db.write_transaction(database):
            pass
        assert person_id

    with db.write_transaction(database) as connection:
        db.create_person({"name": "Second Person"}, connection=connection)
    assert len(services.list_people(db_path=database)) == 2


def test_two_threads_importing_get_a_retryable_failure_not_a_traceback(tmp_path):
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
    except ANSWERED_FAILURES as exc:
        seen["exc"] = exc
    holder.join()

    exc = seen["exc"]
    if exc is not None:
        assert isinstance(exc, ANSWERED_FAILURES), f"{type(exc).__name__} would render as a traceback"
        assert str(database) not in str(exc)
    with db.write_transaction(database), pytest.raises(RuntimeError, match="already open"), db.write_transaction(database):
        pass


@pytest.mark.parametrize(
    ("more", "status", "active"),
    [
        ({"status": "entered-in-error"}, "Unknown", False),
        ({"status": "recorded", "effectivePeriod": {"end": "2020-01-15"}}, "Completed", False),
        ({"status": "recorded", "effectivePeriod": {"end": "2999-01-15"}}, "Active", True),
        ({"status": "recorded"}, "Active", True),
        ({"status": "recorded", "adherence": {"code": {"coding": [{"code": "stopped"}]}}}, "Stopped", False),
        ({"status": "recorded", "adherence": {"code": {"coding": [{"code": "on-hold"}]}}}, "Paused", False),
        ({"status": "recorded", "adherence": {"code": {"coding": [{"code": "not-taking"}]}}}, "Stopped", False),
    ],
)
def test_fhir_adherence_never_revives_an_ended_or_withdrawn_medicine(more, status, active):
    adherence = {"code": {"coding": [{"code": "taking"}]}}
    found = fhir._medication_from_resource(
        {"resourceType": "MedicationStatement", "medication": {"concept": {"text": "Warfarin"}}, "adherence": adherence, **more}
    )
    assert (found["status"], services.is_active(found)) == (status, active)


@pytest.mark.parametrize("version", ["R4", "R5"])
@pytest.mark.parametrize(("end_date", "active"), [("2020-01-15", False), ("2999-01-15", True), (None, True)])
def test_fhir_keeps_what_a_blank_status_means(version, end_date, active):
    medicine = {"id": 1, "person_id": 1, "name": "Prednisone", "status": None, "start_date": "2020-01-01", "end_date": end_date}
    resource = fhir._medication_statement_resource(medicine, version)
    assert "adherence" not in resource
    assert services.is_active(fhir._medication_from_resource(resource)) is active is services.is_active(medicine)


@pytest.mark.parametrize(
    ("end", "status"),
    [
        ("2026-03-13", "Completed"),
        ("2026-03-14", "Active"),
        ("2026-03-14T08:00:00Z", "Active"),
        ("2026-03", "Active"),
        ("2026-02", "Completed"),
        ("", "Active"),
    ],
)
@pytest.mark.parametrize("adherence", [None, {"code": {"coding": [{"code": "taking"}]}}])
def test_a_medicine_is_taken_through_its_last_day(monkeypatch, end, status, adherence):
    class PiDay(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 14)

    monkeypatch.setattr(fhir, "date", PiDay)
    resource = {"resourceType": "MedicationStatement", "status": "recorded", "adherence": adherence, "effectivePeriod": {"end": end}}
    assert fhir._medication_from_resource(resource)["status"] == status


WRITTEN = {
    "allergies": [
        {"allergen": "Peanuts", "reaction": "Hives", "severity": "Moderate", "notes": "Carries an injector."},
        {"allergen": "Latex", "reaction": None, "severity": None, "notes": None},
    ],
    "medications": [
        {"name": "Metformin", "dose": "500 mg", "frequency": "Twice a day", "reason": "Type 2 diabetes", "notes": "With food.", "start_date": "2026-01-01"},
        {"name": "Ibuprofen", "dose": None, "frequency": None, "reason": None, "notes": None, "end_date": "2020-02-03", "status": "Completed"},
    ],
    "lab_results": [
        {"test_name": "LDL", "numeric_value": 120, "unit": "mg/dL", "reference_low": 0, "reference_high": 100, "flag": "High", "lab_date": "2026-02-01"},
        {"test_name": "LDL", "numeric_value": 131.5, "unit": "mg/dL", "lab_date": "2026-02-01", "notes": "Second tube."},
        {"test_name": "Troponin I", "result_value": "<0.01", "unit": "ng/mL", "lab_date": "2026-02-02"},
        {"test_name": "Platelets", "result_value": "1,250", "numeric_value": 1250, "unit": "x10E3/uL", "lab_date": "2026-02-02"},
    ],
    "health_entries": [
        {"entry_date": "2026-02-03", "title": "Headache", "body_system": "Neurologic", "body_part": "Head", "severity": 4, "note": "After lunch."},
        {"entry_date": "2026-02-03", "title": "Dizzy", "body_system": None, "body_part": None, "severity": None, "note": None},
    ],
    "appointments": [
        {
            "appointment_date": "2026-02-04",
            "title": "Checkup",
            "provider": "Dr. Ruiz",
            "location": "Main Clinic",
            "status": "Missed",
            "notes": "Bring the list.",
        },
        {"appointment_date": "2026-02-05", "title": "Eye exam", "provider": None, "location": None, "status": "Canceled", "notes": None},
    ],
    "reminders": [
        {"reminder_type": "Lab", "title": "Repeat LDL", "due_date": "2026-03-01", "status": "Completed", "notes": "Fasting."},
        {"reminder_type": "Lab", "title": "Repeat A1c", "due_date": "2026-03-01", "status": "Dismissed", "notes": None},
    ],
    "wearable_records": [
        {"metric_type": "Weight", "value": 70.5, "unit": "kg", "timestamp": "2026-02-02T08:00:00", "source": "Manual"},
        {"metric_type": "Weight", "value": 71, "unit": "kg", "timestamp": "2026-02-02T08:00:00", "source": None},
    ],
}


@pytest.mark.parametrize("version", ["R4", "R5"])
def test_a_fhir_copy_brings_every_detail_back_in_the_same_order(tmp_path, version):
    source, target = tmp_path / "source.db", tmp_path / "target.db"
    for path in (source, target):
        db.init_db(path)
    person = services.create_person({"name": "Fictional Person"}, db_path=source)
    services.create_person({"name": "Someone Else"}, db_path=target)
    for table, written in WRITTEN.items():
        for row in written:
            services.create_item(table, person, row, db_path=source)

    content = fhir.export_bundle(version, person_id=person, db_path=source)
    assert fhir.import_bundle(content, db_path=target)["skipped"] == []

    other, copy = services.list_people(db_path=target)
    if other["name"] != "Someone Else":
        other, copy = copy, other
    for table, written in WRITTEN.items():
        kept = services.list_items(table, int(copy["id"]), order_by="id", descending=False, db_path=target)
        assert [{key: row[key] for key in wanted} for row, wanted in zip(kept, written, strict=True)] == written
        assert services.list_items(table, int(other["id"]), db_path=target) == []


@pytest.mark.parametrize("version", ["R4", "R5"])
def test_a_fhir_copy_is_written_the_way_its_version_asks(tmp_path, version):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person = services.create_person({"name": "Fictional Person"}, db_path=db_path)
    for table, written in WRITTEN.items():
        services.create_item(table, person, written[0], db_path=db_path)
    resources = [entry["resource"] for entry in json.loads(fhir.export_bundle(version, person_id=person, db_path=db_path))["entry"]]
    found = {resource["resourceType"]: resource for resource in reversed(resources)}
    hives, notes = {"text": "Hives"}, "Bring the list."
    assert found["AllergyIntolerance"]["reaction"][0]["manifestation"] == [hives if version == "R4" else {"concept": hives}]
    assert found["AllergyIntolerance"]["clinicalStatus"]["coding"][0]["code"] == "active"
    assert found["Observation"]["category"][0]["coding"][0]["code"] == "laboratory"
    assert (found["Appointment"].get("comment"), found["Appointment"].get("note")) == ((notes, None) if version == "R4" else (None, [{"text": notes}]))


def test_two_versions_of_one_patient_are_one_person_under_the_newest_name(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    address = "https://hospital.example/Patient/p1"

    def version(number, name, day):
        patient = {"resourceType": "Patient", "id": "p1", "name": [{"text": name}], "meta": {"lastUpdated": day}}
        return {"fullUrl": f"{address}/_history/{number}", "resource": patient}

    asthma = {"resourceType": "Condition", "code": {"text": "Asthma"}, "subject": {"reference": address}}
    bundle = {"resourceType": "Bundle", "entry": [version(2, "Ana Ruiz", "2026-01-02"), version(1, "Ana Field", "2020-01-02"), {"resource": asthma}]}
    answer = fhir.import_bundle(json.dumps(bundle), db_path=db_path)
    [person] = services.list_people(db_path=db_path)
    assert (person["name"], answer["skipped"]) == ("Ana Ruiz", [])
    assert [row["condition_name"] for row in services.list_items("conditions", int(person["id"]), db_path=db_path)] == ["Asthma"]


def test_people_a_fhir_file_does_not_name_can_still_be_told_apart(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    entry = [{"resource": {"resourceType": "Patient", "id": one}} for one in ("p8", "p9")]
    fhir.import_bundle(json.dumps({"resourceType": "Bundle", "entry": entry}), db_path=db_path)
    assert sorted(person["name"] for person in services.list_people(db_path=db_path)) == ["FHIR Patient p8", "FHIR Patient p9"]


@pytest.mark.parametrize(
    ("importer", "text", "table"),
    [
        (
            imports_exports.import_labs_csv,
            "test_name,result_value,lab_date\nLDL,120,2026-03-01\nHDL,50,2026-02-30\nA1c,5.6,2026-03-01\n,7,2026-03-01\n",
            "lab_results",
        ),
        (
            imports_exports.import_wearables_csv,
            "metric_type,value,unit,timestamp\nSteps,7500,steps,2026-03-01\nSteps,many,steps,2026-03-02\nWeight,70,kg,2026-03-01\nWeight,71,kg,\n",
            "wearable_records",
        ),
    ],
)
def test_a_spreadsheet_import_counts_what_it_saved_and_names_the_rows_it_left_out(tmp_path, importer, text, table):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    alice, bob = (services.create_person({"name": name}, db_path=db_path) for name in ("Alice", "Bob"))
    answer = importer(StringIO(text), alice, db_path=db_path)
    assert (answer["imported"], [item["row"] for item in answer["skipped"]]) == (2, [3, 5])
    assert len(services.list_items(table, alice, db_path=db_path)) == 2
    assert services.list_items(table, bob, db_path=db_path) == []


def test_a_backup_typed_by_hand_keeps_its_numbers_and_its_blanks(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    tables = {
        "people": [{"id": 1, "name": "Fictional Person"}],
        "lab_results": [
            {"id": 1, "person_id": 1, "test_name": "LDL", "lab_date": "2026-01-01", "numeric_value": "120", "reference_low": "", "reference_high": "99.5"},
            {"id": 2, "person_id": 1, "test_name": "HDL", "lab_date": "2026-01-02"},
        ],
        "wearable_records": [{"id": 1, "person_id": 1, "metric_type": "Steps", "value": "7500", "timestamp": "2026-01-01"}],
        "health_entries": [
            {"id": 1, "person_id": 1, "title": "Headache", "entry_date": "2026-01-01", "severity": "4.0"},
            {"id": 2, "person_id": 1, "title": "Dizzy", "entry_date": "2026-01-01", "severity": ""},
            {"id": 3, "person_id": 1, "title": "Cough", "entry_date": "2026-01-01"},
        ],
    }
    imports_exports.import_json_backup(json.dumps(tables), db_path=db_path)

    def kept(table, *columns):
        return [tuple(row[column] for column in columns) for row in services.list_items(table, 1, order_by="id", descending=False, db_path=db_path)]

    assert kept("lab_results", "test_name", "numeric_value", "reference_low", "reference_high") == [("LDL", 120, None, 99.5), ("HDL", None, None, None)]
    assert kept("wearable_records", "metric_type", "value") == [("Steps", 7500)]
    assert kept("health_entries", "title", "severity") == [("Headache", 4), ("Dizzy", None), ("Cough", None)]


def test_a_backup_with_one_bad_row_names_that_row_and_changes_nothing(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    tables = {"people": [{"id": 1, "name": "First"}, {"id": 2, "name": "Second"}, {"id": 3, "name": ""}]}
    with pytest.raises(ValueError, match="Backup table 'people' row 3 is invalid: Name is required"):
        imports_exports.import_json_backup(json.dumps(tables), db_path=db_path)
    assert services.list_people(db_path=db_path) == []


def _imported_as(tmp_path, *patients):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    asthma = {"resourceType": "Condition", "id": "c1", "code": {"text": "Asthma"}, "subject": {"reference": "Patient/p1"}}
    entry = [{"resource": {"resourceType": "Patient", "id": "p1"} | patient} for patient in patients]
    answer = fhir.import_bundle(json.dumps({"resourceType": "Bundle", "entry": [*entry, {"resource": asthma}]}), db_path=db_path)
    return len(services.list_people(db_path=db_path)), answer["imported"]["conditions"], answer["skipped"]


def test_one_patient_listed_twice_in_a_fhir_file_is_one_person(tmp_path):
    ana = {"name": [{"text": "Ana Ruiz"}], "birthDate": "1980-01-02"}
    assert _imported_as(tmp_path, ana, ana) == (1, 1, [])


@pytest.mark.parametrize(
    "other",
    [{"name": [{"text": "Ana Ruiz"}], "birthDate": "2010-01-02"}, {"name": [{"text": "Bo Ruiz"}], "birthDate": "1980-01-02"}, {"birthDate": "1980-01-02"}],
    ids=["another birth date", "another name", "no name"],
)
def test_a_record_that_could_belong_to_two_people_goes_to_neither(tmp_path, other):
    lost = {"resourceType": "Condition", "id": "c1", "reason": "No matching Patient resource."}
    assert _imported_as(tmp_path, {"name": [{"text": "Ana Ruiz"}], "birthDate": "1980-01-02"}, other) == (2, 0, [lost])


def test_a_fhir_import_lists_each_record_it_left_out_by_kind_and_reason(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    left_out = [
        {"resourceType": "Condition", "id": "c1", "code": {}},
        {"resourceType": "CarePlan", "id": "c2"},
        {"resourceType": "Procedure", "id": "c3", "status": "not-done", "code": {"text": "Biopsy"}},
        {"resourceType": "Condition", "id": "c4", "code": {"text": "Gout"}, "subject": {"reference": "Patient/none"}},
    ]
    entry = [{"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Ana Ruiz"}]}}, *({"resource": item} for item in left_out)]
    answer = fhir.import_bundle(json.dumps({"resourceType": "Bundle", "entry": entry}), db_path=db_path)
    assert [(item["resourceType"], item["id"], item["reason"]) for item in answer["skipped"]] == [
        ("Condition", "c1", "Condition name is required."),
        ("CarePlan", "c2", "Unsupported FHIR resource."),
        ("Procedure", "c3", "The source says this was not done."),
        ("Condition", "c4", "No matching Patient resource."),
    ]
    assert services.list_items("conditions", int(services.list_people(db_path=db_path)[0]["id"]), db_path=db_path) == []


def test_a_fhir_appointment_goes_to_the_patient_who_attends_and_not_the_doctor(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    people = [("urn:uuid:1", "Patient", "Ana Ruiz"), ("urn:uuid:2", "Patient", "Bo Field"), ("urn:uuid:3", "Practitioner", "Dr. Example")]
    entry = [{"fullUrl": address, "resource": {"resourceType": kind, "name": [{"text": name}]}} for address, kind, name in people]
    attending = [{"actor": {"reference": "urn:uuid:3", "display": "Dr. Example"}}, {"actor": {"reference": "urn:uuid:2"}}]
    visit = {"resourceType": "Appointment", "status": "booked", "description": "Checkup", "start": "2026-02-04", "participant": attending}
    fhir.import_bundle(json.dumps({"resourceType": "Bundle", "entry": [*entry, {"fullUrl": "urn:uuid:4", "resource": visit}]}), db_path=db_path)
    found = {person["name"]: services.list_items("appointments", int(person["id"]), db_path=db_path) for person in services.list_people(db_path=db_path)}
    assert {name: [(row["title"], row["provider"]) for row in rows] for name, rows in found.items()} == {
        "Ana Ruiz": [],
        "Bo Field": [("Checkup", "Dr. Example")],
    }


def test_another_hospitals_patient_number_never_stands_for_a_person_kept_here(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    person = services.create_person({"name": "Ana Ruiz", "notes": "Imported from FHIR."}, db_path=db_path)
    before = db.export_all_tables(db_path=db_path)
    stranger = {"resourceType": "Patient", "name": [{"text": "Ana Ruiz"}], "identifier": [{"system": "urn:hospital:mrn", "value": str(person)}]}
    with pytest.raises(ValueError, match="profiles this bundle does not contain"):
        fhir.import_bundle(json.dumps(stranger), clear_existing=True, db_path=db_path)
    assert db.export_all_tables(db_path=db_path) == before


def test_the_page_says_which_row_of_a_spreadsheet_was_left_out_and_why(home):
    client, alice, bob, db_path = home
    text = "test_name,result_value,lab_date\nLDL,120,2026-03-01\nHDL,50,2026-02-30\n"
    answer = client.post(f"/api/people/{alice}/import/labs", content=text)
    assert answer.json() == {"counts": {"records": 1}, "skipped": ["Row 3: Lab date must be a valid YYYY-MM-DD date."]}
    assert [row["test_name"] for row in services.list_items("lab_results", alice, db_path=db_path)] == ["LDL"]
    assert services.list_items("lab_results", bob, db_path=db_path) == []


@pytest.fixture
def one_person(tmp_path):
    db_path = tmp_path / "phr.db"
    db.init_db(db_path)
    return services.create_person({"name": "Ana Ruiz"}, db_path=db_path), db_path


def test_a_spreadsheet_row_is_named_by_the_line_it_is_on(one_person):
    written = '\n\ntest_name,result_value,lab_date,notes\nLDL,120,2026-03-01,"two\nlines"\n\n\nHDL,50,bad,\nALT,20,worse,\n'
    for content in (StringIO(written), BytesIO(b"\xef\xbb\xbf" + written.encode())):
        answer = imports_exports.import_labs_csv(content, one_person[0], db_path=one_person[1])
        assert (answer["imported"], [item["row"] for item in answer["skipped"]]) == (1, [8, 9])


def test_a_spreadsheet_row_with_no_result_or_no_day_is_refused(one_person):
    person, db_path = one_person
    labs = imports_exports.import_labs_csv(StringIO("test_name,result,lab_date\nLDL,120,2026-03-01\n"), person, db_path=db_path)
    assert labs == {"imported": 0, "skipped": [{"row": 2, "errors": ["There is no result. The column must be called result_value."]}]}
    only_number = "test_name,numeric_value,lab_date\nLDL,120,2026-03-01\n"
    assert imports_exports.import_labs_csv(StringIO(only_number), person, db_path=db_path)["imported"] == 1
    steps = "metric_type,value,unit,timestamp\nSteps,7500,steps,last tuesday\nSteps,7500,steps,2026-03-01 08:00\nSteps,7500,steps,\n"
    answer = imports_exports.import_wearables_csv(StringIO(steps), person, db_path=db_path)
    assert (answer["imported"], [item["row"] for item in answer["skipped"]]) == (1, [2, 4])


def test_a_restored_file_keeps_ones_own_words_and_drops_what_a_hospital_denies(one_person):
    person, db_path = one_person
    services.create_item("allergies", person, {"allergen": "No known allergies"}, db_path=db_path)
    ours = fhir.export_bundle("R4", db_path=db_path)
    fhir.import_bundle(ours, clear_existing=True, db_path=db_path)
    assert [row["allergen"] for row in db.list_records("allergies", db_path=db_path)] == ["No known allergies"]
    theirs = json.loads(ours) | {"id": "hospital"}
    canceled = {"resourceType": "Appointment", "status": "entered-in-error", "description": "Surgery", "start": "2027-05-01"}
    theirs["entry"].append({"resource": canceled})
    answer = fhir.import_bundle(json.dumps(theirs), db_path=db_path)
    assert (answer["imported"]["allergies"], answer["imported"]["appointments"]) == (0, 0)
    assert [item["reason"] for item in answer["skipped"]] == ["The source says there is no known allergy.", "The source has retracted this record."]


def test_what_a_restore_leaves_out_is_told_in_words(home):
    client, *_ = home
    plans = [{"resource": {"resourceType": "CarePlan", "id": number}} for number in ("c1", [None], None)]
    answer = client.post("/api/import/fhir", content=json.dumps({"resourceType": "Bundle", "entry": plans}))
    assert answer.json()["skipped"] == ["CarePlan c1: No matching Patient resource.", *["CarePlan: No matching Patient resource."] * 2]
