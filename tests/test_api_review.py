from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

import db
import imports_exports
import services
import validation
from tests.test_records_api import VALID, url

SAMPLE = Path(__file__).parents[1] / "sample_test_data.json"
PATIENT = {"resourceType": "Patient", "id": "p1", "name": [{"text": "Pat"}]}


def _bundle(*resources, **extra):
    return json.dumps({"resourceType": "Bundle", "entry": [{"resource": resource} for resource in resources], **extra}).encode()


def _names(client):
    return [person["name"] for person in client.get("/api/people").json()]


@pytest.mark.parametrize("content", [{}, {"results": [1]}, {"tables": {}}, {"tables": {"people": []}}, json.loads(_bundle(PATIENT))])
def test_a_file_that_is_no_backup_cannot_replace_everything(home, content):
    client, _, _, db_path = home
    before = db.export_all_tables(db_path=db_path)
    answer = client.post("/api/import/backup?clear_existing=true", content=json.dumps(content))
    assert answer.status_code == 422
    assert db.export_all_tables(db_path=db_path) == before


def test_a_backup_from_another_install_adds_its_people(home, tmp_path):
    client, alice, _, db_path = home
    other = tmp_path / "other.db"
    db.init_db(other)
    zed = services.create_person({"name": "Zed"}, db_path=other)
    db.update_record("people", zed, {"created_at": "2020-01-01T00:00:00"}, db_path=other)
    services.create_item("allergies", zed, {"allergen": "Zed-latex"}, db_path=other)
    assert zed == alice
    before = db.export_all_tables(db_path=db_path)
    assert client.post("/api/import/backup", content=imports_exports.export_json_backup(other)).status_code == 200
    after = db.export_all_tables(db_path=db_path)
    assert after["people"][: len(before["people"])] == before["people"]
    assert after["allergies"][: len(before["allergies"])] == before["allergies"]
    [added] = [person for person in after["people"] if person["name"] == "Zed"]
    assert [row["allergen"] for row in services.list_items("allergies", added["id"], db_path=db_path)] == ["Zed-latex"]


def test_restoring_your_own_backup_adds_no_duplicates(home):
    client, alice, _, db_path = home
    backup = client.get("/api/export/backup").content
    client.patch(f"/api/people/{alice}", json={"name": "Renamed"})
    assert client.post("/api/import/backup", content=backup).status_code == 200
    assert db.export_all_tables(db_path=db_path) == json.loads(backup)["tables"]


@pytest.mark.sqlite_only
def test_one_odd_profile_does_not_hide_the_others(home):
    client, alice, _, db_path = home
    assert client.post("/api/import/fhir", content=_bundle(PATIENT | {"birthDate": 1980})).status_code == 200
    with db.get_connection(db_path) as connection:
        connection.exec_driver_sql(f"UPDATE people SET notes = CAST(x'4a6f73e9' AS TEXT) WHERE id = {alice}")
        connection.exec_driver_sql(f"UPDATE lab_results SET notes = x'ff00' WHERE person_id = {alice}")
        connection.commit()
    people = {person["name"]: person for person in client.get("/api/people").json()}
    assert people["Pat"]["date_of_birth"] == "1980"
    assert people["Alice"]["notes"] == "José"
    assert client.get(f"/api/people/{alice}/export/backup").status_code == 200
    assert client.get(f"/api/people/{alice}/export/fhir").status_code == 200


def test_a_compact_date_shows_in_its_own_month(home):
    client, alice, _, _ = home
    csv = "test_name,result_value,flag,lab_date\nPotassium,7.1,Critical,20260428\n"
    assert client.post(f"/api/people/{alice}/import/labs", content=csv).json()["counts"] == {"records": 1}
    client.post(url(alice, "lab_results"), json=VALID["lab_results"] | {"lab_date": 20260427, "test_name": "Sodium"})
    client.post(url(alice, "wearable_records"), json=VALID["wearable_records"] | {"timestamp": "2026-04-30T09:00:00", "value": 4321})
    summary = client.get(f"/api/people/{alice}/provider-summary?start=2026-04-01&end=2026-04-30").text
    assert "Potassium" in summary and "Sodium" in summary and "4321" in summary
    for page in ("home", "emergency-snapshot"):
        assert client.get(f"/api/people/{alice}/{page}").status_code == 200, page


@pytest.mark.parametrize(
    "patient",
    [{"identifier": {"value": "999"}, "display": "Somebody Else"}, {"reference": "Practitioner/p1"}, {"reference": "Patient/p2"}, {"display": "Pat"}],
)
def test_a_record_that_names_someone_else_is_not_given_to_the_only_patient(home, patient):
    client, _, _, db_path = home
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Not theirs"}, "patient": patient}
    answer = client.post("/api/import/fhir", content=_bundle(PATIENT, allergy)).json()
    assert answer["counts"]["allergies"] == 0 and len(answer["skipped"]) == 1
    assert "Not theirs" not in str(db.export_all_tables(db_path=db_path)["allergies"])


def test_an_identifier_that_looks_like_an_id_takes_nobodys_records(home):
    client, _, _, db_path = home
    first = PATIENT | {"id": "1", "name": [{"text": "First"}]}
    second = PATIENT | {"id": "2", "name": [{"text": "Second"}], "identifier": [{"value": "1"}]}
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Dust"}, "patient": {"reference": "http://ehr.example/fhir/Patient/1"}}
    assert client.post("/api/import/fhir", content=_bundle(first, second, allergy)).status_code == 200
    tables = db.export_all_tables(db_path=db_path)
    [owner] = [row["person_id"] for row in tables["allergies"] if row["allergen"] == "Dust"]
    assert [person["name"] for person in tables["people"] if person["id"] == owner] == ["First"]


@pytest.mark.parametrize(("system", "owner"), [("http://north.example", "North"), ("http://south.example", "South"), (None, None)])
def test_the_same_number_at_two_hospitals_is_two_people(home, system, owner):
    client, _, _, db_path = home
    people = [
        PATIENT | {"id": name, "name": [{"text": name}], "birthDate": born, "identifier": [{"system": f"http://{name.lower()}.example", "value": "77"}]}
        for name, born in (("North", "1980-01-01"), ("South", "1990-01-01"))
    ]
    identifier = {"value": "77"} | ({"system": system} if system else {})
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Dust"}, "patient": {"identifier": identifier}}
    assert client.post("/api/import/fhir", content=_bundle(*people, allergy)).status_code == 200
    tables = db.export_all_tables(db_path=db_path)
    names = {person["id"]: person["name"] for person in tables["people"]}
    assert [names[row["person_id"]] for row in tables["allergies"] if row["allergen"] == "Dust"] == ([owner] if owner else [])


def test_a_vital_sign_with_no_number_is_left_out(home):
    client, _, _, db_path = home
    code = {"coding": [{"system": "http://loinc.org", "code": "8867-4"}]}
    pulse = {
        "resourceType": "Observation",
        "status": "final",
        "subject": {"reference": f"Patient/{PATIENT['id']}"},
        "code": code,
        "effectiveDateTime": "2026-01-05",
    }
    pulses = [pulse | {"valueQuantity": quantity} for quantity in ({"value": 70, "unit": "/min"}, {"unit": "/min"})]
    assert client.post("/api/import/fhir", content=_bundle(PATIENT, *pulses)).status_code == 200
    assert [row["value"] for row in db.export_all_tables(db_path=db_path)["wearable_records"] if row["metric_type"] == "Heart Rate"] == [70]


@pytest.mark.parametrize("route", ["import/backup?clear_existing=true", "import/fhir", "people/{id}/import/labs"])
def test_a_lock_set_while_a_file_is_arriving_still_counts(home, route):
    client, alice, _, db_path = home
    before = db.export_all_tables(db_path=db_path)

    def slow_file():
        with db.limit_access(None):
            services.update_person(alice, {"profile_password_enabled": 1, "profile_password_hash": "x"}, db_path=db_path)
        yield b"test_name,lab_date\nX,2026-01-01\n"

    assert client.post(f"/api/{route.format(id=alice)}", content=slow_file()).status_code == 423
    assert db.export_all_tables(db_path=db_path)["lab_results"] == before["lab_results"]


def test_a_locked_names_place_in_the_list_says_nothing(home):
    client, alice, _bob, _ = home
    client.put(f"/api/people/{alice}/password", json={"password": "secret"})
    client.post("/api/people", json={"name": "AAA"})
    client.post("/api/people", json={"name": "zzz"})
    assert _names(client) == ["AAA", "Bob", "zzz", "Protected profile"]


def test_correcting_a_result_replaces_its_number(home):
    client, alice, _, _ = home
    lab = client.post(url(alice, "lab_results"), json=VALID["lab_results"]).json()
    changed = client.patch(url(alice, "lab_results", lab["id"]), json={"result_value": "7.1"}).json()
    assert changed["numeric_value"] == 7.1
    changed = client.patch(url(alice, "lab_results", lab["id"]), json={"result_value": "<0.01", "numeric_value": 0.01}).json()
    exported = client.get(f"/api/people/{alice}/export/fhir").text
    assert '"valueString": "<0.01"' in exported and '"value": 0.01' not in exported


def test_a_medication_without_a_status_stays_on_the_active_list(home):
    client, alice, _, _ = home
    for status in ("", None):
        drug = client.post(url(alice, "medications"), json={"name": "Quietol", "status": status}).json()
        assert drug["status"] == "Active"
        client.patch(url(alice, "medications", drug["id"]), json={"status": status})
    assert client.get(f"/api/people/{alice}/emergency-snapshot").text.count("Quietol") == 2


@pytest.mark.parametrize(
    ("table", "wrong"),
    [
        ("health_entries", '"severity": 5.9'),
        ("health_entries", '"severity": 1e999'),
        ("health_entries", '"severity": true'),
        ("wearable_records", '"value": true'),
        ("wearable_records", '"value": "inf"'),
        ("wearable_records", '"value": 1' + "0" * 400),
        ("allergies", r'"allergen": "\ud800"'),
    ],
)
def test_a_number_or_text_that_cannot_be_kept_is_refused(home, table, wrong):
    client, alice, _, _ = home
    body = json.dumps(VALID[table])[:-1] + f", {wrong}}}"
    assert client.post(url(alice, table), content=body, headers={"content-type": "application/json"}).status_code == 422


def test_malformed_requests_are_explained(home):
    client, _alice, _, _ = home
    assert client.get(f"/api/people/{2**70}").status_code == 422
    for body in ('{"name": NaN}', r'{"name": "\ud800"}'):
        assert client.post("/api/people", content=body, headers={"content-type": "application/json"}).status_code == 422
    huge = json.dumps({"tables": {"people": [{"id": 10**30, "name": "X"}]}})
    assert client.post("/api/import/backup", content=huge).status_code == 422


@pytest.mark.sqlite_only
def test_an_odd_birth_date_does_not_block_other_profile_edits(home):
    client, _, _, _ = home
    client.post("/api/import/fhir", content=_bundle(PATIENT | {"birthDate": "1980", "gender": "female"}))
    [person] = [person for person in client.get("/api/people").json() if person["name"] == "Pat"]
    edited = client.patch(f"/api/people/{person['id']}", json={"notes": "Moved"}).json()
    assert (edited["notes"], edited["date_of_birth"], edited["sex"]) == ("Moved", "1980", "Female")
    assert client.patch(f"/api/people/{person['id']}", json={"date_of_birth": "soon"}).status_code == 422
    assert client.patch(f"/api/people/{person['id']}", json={"name": ""}).status_code == 422


@pytest.mark.sqlite_only
def test_odd_flags_and_due_dates_are_not_reported_as_nothing(home):
    client, alice, bob, db_path = home
    services.create_item("lab_results", alice, {"test_name": "Sodium", "lab_date": "2026-01-01", "flag": "HH"}, db_path=db_path)
    services.create_item("reminders", alice, {"title": "Call", "reminder_type": "Lab", "due_date": "soon"}, db_path=db_path)
    assert [row["title"] for row in client.get(f"/api/people/{alice}/home").json()["to_do"] if row["when"] == "undated"] == ["Call"]
    assert client.get(f"/api/people/{bob}/home").json()["to_do"] == []
    assert "Sodium" in client.get(f"/api/people/{alice}/emergency-snapshot").text


def _install(tmp_path, name, people, stamp="2025-05-05T10:00:00"):
    path = tmp_path / f"{name}.db"
    db.init_db(path)
    for person, labs in people.items():
        owner = services.create_person({"name": person}, db_path=path)
        db.update_record("people", owner, {"created_at": stamp}, db_path=path)
        for lab in labs:
            services.create_item("lab_results", owner, {"test_name": lab, "lab_date": "2026-01-01"}, db_path=path)
    return path


def _labs_of(path):
    names = {person["id"]: person["name"] for person in services.list_people(db_path=path)}
    found = {name: [] for name in names.values()}
    for lab in db.export_all_tables(db_path=path)["lab_results"]:
        found[names[lab["person_id"]]].append(lab["test_name"])
    return {name: sorted(labs) for name, labs in found.items()}


def test_a_restore_never_writes_over_what_it_has_just_added(tmp_path):
    here = _install(tmp_path, "here", {"Alice": ["a1", "a2", "a3"]}, stamp="2024-01-01T00:00:00")
    there = _install(tmp_path, "there", {"Bob": ["b1", "b2"], "Carol": ["c1", "c2", "c3", "c4"]})
    backup = imports_exports.export_json_backup(db_path=there)
    expected = {"Alice": ["a1", "a2", "a3"], "Bob": ["b1", "b2"], "Carol": ["c1", "c2", "c3", "c4"]}
    for _ in range(3):
        imports_exports.import_json_backup(backup, db_path=here)
        assert _labs_of(here) == expected


def test_one_persons_backup_arrives_whole(tmp_path):
    here = _install(tmp_path, "here", {"Alice": ["a1", "a2", "a3"]}, stamp="2024-01-01T00:00:00")
    there = _install(tmp_path, "there", {"Zed": [], "Maya": ["m1", "m2", "m3", "m4", "m5", "m6"]})
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there, person_id=2), db_path=here)
    assert _labs_of(here) == {"Alice": ["a1", "a2", "a3"], "Maya": ["m1", "m2", "m3", "m4", "m5", "m6"]}


def test_two_copies_that_grew_apart_keep_both_records(tmp_path):
    first = _install(tmp_path, "first", {"Alice": ["shared"]})
    second = tmp_path / "second.db"
    db.init_db(second)
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=first), db_path=second)
    for path, name, stamp in ((first, "only first", "2025-06-01T00:00:00"), (second, "only second", "2025-06-02T00:00:00")):
        lab = services.create_item("lab_results", 1, {"test_name": name, "lab_date": "2026-02-02"}, db_path=path)
        db.update_record("lab_results", lab, {"created_at": stamp}, db_path=path, person_id=1)
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=second), db_path=first)
    assert _labs_of(first) == {"Alice": ["only first", "only second", "shared"]}


def test_identical_records_are_not_merged(tmp_path):
    path = _install(tmp_path, "here", {"Alice": ["same", "same"]})
    copy = _install(tmp_path, "copy", {"Zoe": []}, stamp="2020-01-01T00:00:00")
    for _ in range(2):
        imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=path), db_path=copy)
        assert _labs_of(copy) == {"Zoe": [], "Alice": ["same", "same"]}


@pytest.mark.parametrize("second", [PATIENT, PATIENT | {"meta": {"versionId": "2"}, "gender": "female"}])
def test_a_patient_listed_twice_is_one_person(home, second):
    client, _, _, _ = home
    before = len(_names(client))
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Dust"}, "patient": {"reference": "Patient/p1"}}
    answer = client.post("/api/import/fhir", content=_bundle(PATIENT, second, allergy)).json()
    assert (answer["counts"]["people"], answer["counts"]["allergies"], answer["skipped"]) == (1, 1, [])
    assert len(_names(client)) == before + 1


def test_two_servers_patients_with_one_id_stay_apart(home):
    client, _, _, _ = home
    entries = [{"fullUrl": f"http://{host}/Patient/p1", "resource": PATIENT | {"name": [{"text": host}]}} for host in ("a", "b")]
    answer = client.post("/api/import/fhir", content=json.dumps({"resourceType": "Bundle", "entry": entries})).json()
    assert answer["counts"]["people"] == 2


@pytest.mark.parametrize(
    ("actor", "kept"),
    [
        ({"display": "Dr. Lee"}, 1),
        ({"reference": "Practitioner/9"}, 1),
        ({"reference": "Patient/other"}, 0),
        ({"display": "Sam", "type": "Patient"}, 0),
        ({"reference": "urn:uuid:unknown"}, 0),
    ],
)
def test_a_doctor_on_an_appointment_is_not_another_patient(home, actor, kept):
    client, _, _, _ = home
    visit = {"resourceType": "Appointment", "status": "booked", "description": "Checkup", "start": "2026-05-01T09:00:00Z", "participant": [{"actor": actor}]}
    assert client.post("/api/import/fhir", content=_bundle(PATIENT, visit)).json()["counts"]["appointments"] == kept


@pytest.mark.parametrize(("written", "number"), [("1,200", 1200.0), ("5.6 (fasting)", 5.6), ("<0.01", 0.01), ("Positive", None)])
def test_a_written_result_keeps_its_unit_and_number_through_fhir(home, tmp_path, written, number):
    client, alice, _, db_path = home
    services.create_item(
        "lab_results", alice, {"test_name": "Odd", "result_value": written, "numeric_value": number, "unit": "mg/dL", "lab_date": "2026-01-01"}, db_path=db_path
    )
    other = tmp_path / "other.db"
    db.init_db(other)
    imports_exports.import_fhir_bundle(client.get(f"/api/people/{alice}/export/fhir").text, db_path=other)
    [lab] = [row for row in db.export_all_tables(db_path=other)["lab_results"] if row["test_name"] == "Odd"]
    assert (lab["result_value"], lab["numeric_value"], lab["unit"]) == (written, number, "mg/dL")


@pytest.mark.sqlite_only
def test_a_critical_result_is_found_whatever_its_date_or_flag_looks_like(home):
    client, alice, _, db_path = home
    labs = [
        ("K", "Normal", "sometime last year"),
        ("K", "Critical", "2026-05-01"),
        ("Na", "Normal", "2025-01-01"),
        ("Na", "HH", "04/28/2026"),
        ("Na", "Critical", "April 2026"),
    ]
    for name, flag, day in labs:
        services.create_item("lab_results", alice, {"test_name": name, "flag": flag, "lab_date": day}, db_path=db_path)
    snapshot = client.get(f"/api/people/{alice}/emergency-snapshot").text
    assert all(text in snapshot for text in ("2026-05-01: K", "04/28/2026: Na", "April 2026: Na"))
    summary = client.get(f"/api/people/{alice}/provider-summary?start=2026-05-01&end=2026-05-31").text
    assert "- **Na**: no result written [HH], 04/28/2026" in summary and "- **Na**: no result written [Critical], April 2026" in summary
    assert "January 1, 2025" not in summary


@pytest.mark.sqlite_only
@pytest.mark.parametrize("status", ["", None, "active", "Active"])
def test_a_medication_with_no_status_is_still_on_the_active_list(home, status):
    client, alice, _, db_path = home
    db.create_record("medications", {"person_id": alice, "name": "Warfarin", "status": status}, db_path=db_path)
    assert "Warfarin" in client.get(f"/api/people/{alice}/emergency-snapshot").text


def test_blanking_a_status_does_not_restart_a_medication(home):
    client, alice, _, _ = home
    made = client.post(url(alice, "medications"), json={"name": "Warfarin", "status": "Stopped"}).json()
    assert client.patch(url(alice, "medications", made["id"]), json={"status": ""}).status_code == 422
    assert "Warfarin" not in client.get(f"/api/people/{alice}/emergency-snapshot").text


@pytest.mark.parametrize(
    ("before", "after", "number"),
    [("5.6", "5.6 (fasting)", 5.6), ("1200", "1,200", 1200), ("5.6", "<5.6", None), ("5.6", "7.2", 7.2), ("5.6", "5.6-7.2", None)],
)
def test_a_correction_keeps_the_number_only_where_it_still_holds(home, before, after, number):
    client, alice, _, _ = home
    made = client.post(url(alice, "lab_results"), json=VALID["lab_results"] | {"result_value": before, "numeric_value": float(before)}).json()
    assert client.patch(url(alice, "lab_results", made["id"]), json={"result_value": after}).json()["numeric_value"] == number


@pytest.mark.parametrize(("code", "flag"), [("H", "High"), ("LL", "Critical"), ("N", "Normal")])
def test_the_standard_flag_codes_are_understood(home, code, flag):
    client, _, _, db_path = home
    lab = {
        "resourceType": "Observation",
        "code": {"text": "Potassium"},
        "effectiveDateTime": "2026-01-01",
        "valueQuantity": {"value": 6.2},
        "category": [{"coding": [{"code": "laboratory"}]}],
        "interpretation": [{"coding": [{"code": code}]}],
        "subject": {"reference": "Patient/7"},
    }
    entry = [{"fullUrl": "http://ehr.example/Patient/7", "resource": {"resourceType": "Patient", "name": [{"text": "Pat"}]}}, {"resource": lab}]
    assert client.post("/api/import/fhir", content=json.dumps({"resourceType": "Bundle", "entry": entry})).json()["skipped"] == []
    assert flag in [row["flag"] for row in db.export_all_tables(db_path=db_path)["lab_results"] if row["test_name"] == "Potassium"]


def test_people_created_in_one_second_are_not_merged(tmp_path):
    there = _install(tmp_path, "there", {"Bob": ["b1"], "Carol": ["c1", "c2"]})
    here = _install(tmp_path, "here", {"Alice": ["a1"]}, stamp="2024-01-01T00:00:00")
    for _ in range(2):
        for person in (1, 2):
            imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there, person_id=person), db_path=here)
        assert _labs_of(here) == {"Alice": ["a1"], "Bob": ["b1"], "Carol": ["c1", "c2"]}


def test_a_changed_source_never_writes_over_another_record(tmp_path):
    here = _install(tmp_path, "here", {"Alice": ["a1", "a2", "a3"]}, stamp="2024-01-01T00:00:00")
    there = _install(tmp_path, "there", {"Zed": [], "Maya": ["m1", "m2", "m3", "m4", "m5", "m6"]})
    with db.write_transaction(there) as connection:
        connection.exec_driver_sql("UPDATE lab_results SET created_at = '2025-05-05T10:00:00'")
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there, person_id=2), db_path=here)
    db.delete_record("lab_results", 1, db_path=there, person_id=2)
    mine = next(lab for lab in db.export_all_tables(db_path=here)["lab_results"] if lab["test_name"] == "m2")
    services.update_item("lab_results", person_id=mine["person_id"], record_id=mine["id"], data={"notes": "mine"}, db_path=here)
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there, person_id=2), db_path=here)
    labs = db.export_all_tables(db_path=here)["lab_results"]
    assert "mine" in [lab["notes"] for lab in labs]
    assert set(_labs_of(here)["Maya"]) == {"m1", "m2", "m3", "m4", "m5", "m6"}


def test_undoing_a_rename_finds_the_same_person(tmp_path):
    path = _install(tmp_path, "here", {"Alice": ["a1"]})
    backup = imports_exports.export_json_backup(db_path=path)
    services.update_person(1, {"name": "Renamed"}, db_path=path)
    imports_exports.import_json_backup(backup, db_path=path)
    assert _labs_of(path) == {"Alice": ["a1"]}


def test_restoring_beside_existing_ids_leaves_room_for_new_records(tmp_path):
    here = _install(tmp_path, "here", {"Alice": ["a1"]}, stamp="2024-01-01T00:00:00")
    there = _install(tmp_path, "there", {"Bob": ["b1"], "Carol": ["c1"], "Dan": ["d1"]})
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there), db_path=here)
    services.create_item("lab_results", 1, {"test_name": "new", "lab_date": "2026-01-01"}, db_path=here)
    assert _labs_of(here) == {"Alice": ["a1", "new"], "Bob": ["b1"], "Carol": ["c1"], "Dan": ["d1"]}


@pytest.mark.parametrize(
    "entries",
    [
        [{"fullUrl": f"http://{host}/Patient/1", "resource": {"resourceType": "Patient", "id": "1"}} for host in ("a", "b")],
        [{"fullUrl": "urn:uuid:0", "resource": {"resourceType": "Patient", "id": name, "name": [{"text": name}]}} for name in ("Ann", "Ben")],
    ],
)
def test_different_patients_are_not_merged(home, entries):
    client, _, _, _ = home
    assert client.post("/api/import/fhir", content=json.dumps({"resourceType": "Bundle", "entry": entries})).json()["counts"]["people"] == 2


@pytest.mark.sqlite_only
@pytest.mark.parametrize(
    ("concept", "flag"), [({"coding": [{"code": "HH", "display": "Critical high"}]}, "Critical"), ({"text": "Panic value"}, "Panic value")]
)
def test_a_flagged_lab_is_never_dropped_for_its_flags_wording(home, concept, flag):
    client, _, _, db_path = home
    lab = {
        "resourceType": "Observation",
        "code": {"text": "Potassium"},
        "effectiveDateTime": "2026-01-01",
        "valueQuantity": {"value": 6.2},
        "category": [{"coding": [{"code": "laboratory"}]}],
        "interpretation": [concept],
    }
    assert client.post("/api/import/fhir", content=_bundle(PATIENT, lab)).json()["skipped"] == []
    assert flag in [row["flag"] for row in db.export_all_tables(db_path=db_path)["lab_results"] if row["test_name"] == "Potassium"]


@pytest.mark.parametrize("after", ["less than 5.6", "below 5.6", "not 5.6", "5.6 or less"])
def test_words_that_change_a_number_clear_it(after):
    assert validation.number_after_edit(after, 5.6) is None


def test_a_hand_made_backup_cannot_store_true_as_a_number(tmp_path):
    path = _install(tmp_path, "here", {"Alice": ["a1"]})
    backup = json.loads(imports_exports.export_json_backup(db_path=path))
    backup["tables"]["lab_results"][0]["numeric_value"] = True
    with pytest.raises(ValueError, match="numeric"):
        imports_exports.import_json_backup(json.dumps(backup), db_path=path)


def test_a_course_that_ended_long_ago_is_not_active():
    assert not services.is_active({"status": None, "end_date": "2019-01-01"})
    assert services.is_active({"status": None, "end_date": None}) and services.is_active({"status": "Active", "end_date": "2019-01-01"})


def test_a_report_keeps_the_asterisks_in_a_record(home):
    client, alice, _, db_path = home
    services.create_item("allergies", alice, {"allergen": "Abacavir HLA-B*5701 and HLA-A*3101"}, db_path=db_path)
    for page in ("emergency-snapshot", "provider-summary"):
        assert r"HLA-B\*5701 and HLA-A\*3101" in client.get(f"/api/people/{alice}/{page}").text


@pytest.mark.parametrize("seed", range(12))
def test_no_restore_loses_moves_or_doubles_a_record(tmp_path, seed):
    rng = random.Random(seed)

    def install(tag, people):
        family = {f"{tag}{person}": [f"{tag}{person} test {rng.randint(0, 2)}" for _ in range(rng.randint(0, 4))] for person in range(people)}
        return family, _install(tmp_path, tag, family)

    def together(*families):
        return {name: sorted(labs) for family in families for name, labs in family.items()}

    def held(path):
        return {name: sorted(labs) for name, labs in _labs_of(path).items()}

    (theirs, there), (ours, here) = install("There", rng.randint(1, 3)), install("Here", rng.randint(1, 3))
    person = rng.randint(1, len(theirs))
    one = imports_exports.export_json_backup(db_path=there, person_id=person)
    for _ in range(2):
        imports_exports.import_json_backup(one, db_path=here)
        assert held(here) == together(ours, dict([list(theirs.items())[person - 1]]))
    for _ in range(2):
        imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there), db_path=here)
        assert held(here) == together(ours, theirs)
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=here), db_path=here)
    assert held(here) == together(ours, theirs)


def test_a_backup_brings_back_every_record_of_every_kind(tmp_path):
    there, here = tmp_path / "there.db", tmp_path / "here.db"
    for path in (there, here):
        db.init_db(path)
    imports_exports.import_json_backup(SAMPLE.read_text(), db_path=there)
    imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=there), db_path=here)
    sent, kept = json.loads(SAMPLE.read_text())["tables"], db.export_all_tables(db_path=here)
    assert {table: len(rows) for table, rows in kept.items()} == {table: len(sent[table]) for table in db.TABLES}
    assert all(rows for rows in kept.values())
    for table, rows in db.export_all_tables(db_path=there).items():
        assert kept[table] == rows
