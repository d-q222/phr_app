"""What an independent review of the API found, one test each."""

from __future__ import annotations

import json

import pytest

import db
import imports_exports
import services
from tests.test_records_api import VALID, home, url  # noqa: F401 (home is a fixture)

PATIENT = {"resourceType": "Patient", "id": "p1", "name": [{"text": "Pat"}]}


def _bundle(*resources, **extra):
    return json.dumps({"resourceType": "Bundle", "entry": [{"resource": resource} for resource in resources], **extra}).encode()


def _names(client):
    return [person["name"] for person in client.get("/api/people").json()]


@pytest.mark.parametrize("content", [{}, {"results": [1]}, {"tables": {}}, {"tables": {"people": []}}, json.loads(_bundle(PATIENT))])
def test_a_file_that_is_no_backup_cannot_replace_everything(home, content):  # noqa: F811
    client, _, _, db_path = home
    before = db.export_all_tables(db_path=db_path)
    answer = client.post("/api/import/backup?clear_existing=true", content=json.dumps(content))
    assert answer.status_code == 422
    assert db.export_all_tables(db_path=db_path) == before


def test_a_backup_from_another_install_adds_its_people(home, tmp_path):  # noqa: F811
    """Both installs number people from 1, so the same id is not the same person."""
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


def test_restoring_your_own_backup_adds_no_duplicates(home):  # noqa: F811
    client, alice, _, db_path = home
    backup = client.get("/api/export/backup").content
    client.patch(f"/api/people/{alice}", json={"name": "Renamed"})
    assert client.post("/api/import/backup", content=backup).status_code == 200
    assert db.export_all_tables(db_path=db_path) == json.loads(backup)["tables"]


@pytest.mark.sqlite_only
def test_one_odd_profile_does_not_hide_the_others(home):  # noqa: F811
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


def test_a_compact_date_shows_in_its_own_month(home):  # noqa: F811
    client, alice, _, _ = home
    csv = "test_name,result_value,flag,lab_date\nPotassium,7.1,Critical,20260428\n"
    assert client.post(f"/api/people/{alice}/import/labs", content=csv).json()["counts"] == {"records": 1}
    client.post(url(alice, "lab_results"), json=VALID["lab_results"] | {"lab_date": 20260427, "test_name": "Sodium"})
    client.post(url(alice, "wearable_records"), json=VALID["wearable_records"] | {"timestamp": "2026-04-30T09:00:00", "value": 4321})
    summary = client.get(f"/api/people/{alice}/provider-summary?start=2026-04-01&end=2026-04-30").text
    assert "Potassium" in summary and "Sodium" in summary and "4321" in summary
    for page in ("dashboard", "emergency-snapshot"):
        assert client.get(f"/api/people/{alice}/{page}").status_code == 200, page


@pytest.mark.parametrize(
    "patient",
    [{"identifier": {"value": "999"}, "display": "Somebody Else"}, {"reference": "Practitioner/p1"}, {"reference": "Patient/p2"}, {"display": "Pat"}],
)
def test_a_record_that_names_someone_else_is_not_given_to_the_only_patient(home, patient):  # noqa: F811
    client, _, _, db_path = home
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Not theirs"}, "patient": patient}
    answer = client.post("/api/import/fhir", content=_bundle(PATIENT, allergy)).json()
    assert answer["counts"]["allergies"] == 0 and len(answer["skipped"]) == 1
    assert "Not theirs" not in str(db.export_all_tables(db_path=db_path)["allergies"])


def test_an_identifier_that_looks_like_an_id_takes_nobodys_records(home):  # noqa: F811
    client, _, _, db_path = home
    first = PATIENT | {"id": "1", "name": [{"text": "First"}]}
    second = PATIENT | {"id": "2", "name": [{"text": "Second"}], "identifier": [{"value": "1"}]}
    allergy = {"resourceType": "AllergyIntolerance", "code": {"text": "Dust"}, "patient": {"reference": "http://ehr.example/fhir/Patient/1"}}
    assert client.post("/api/import/fhir", content=_bundle(first, second, allergy)).status_code == 200
    tables = db.export_all_tables(db_path=db_path)
    [owner] = [row["person_id"] for row in tables["allergies"] if row["allergen"] == "Dust"]
    assert [person["name"] for person in tables["people"] if person["id"] == owner] == ["First"]


@pytest.mark.parametrize("route", ["import/backup?clear_existing=true", "import/fhir", "people/{id}/import/labs"])
def test_a_lock_set_while_a_file_is_arriving_still_counts(home, route):  # noqa: F811
    client, alice, _, db_path = home
    before = db.export_all_tables(db_path=db_path)

    def slow_file():
        with db.limit_access(None):
            services.update_person(alice, {"profile_password_enabled": 1, "profile_password_hash": "x"}, db_path=db_path)
        yield b"test_name,lab_date\nX,2026-01-01\n"

    assert client.post(f"/api/{route.format(id=alice)}", content=slow_file()).status_code == 423
    assert db.export_all_tables(db_path=db_path)["lab_results"] == before["lab_results"]


def test_a_locked_names_place_in_the_list_says_nothing(home):  # noqa: F811
    client, alice, bob, _ = home
    client.put(f"/api/people/{alice}/password", json={"password": "secret"})
    client.post("/api/people", json={"name": "AAA"})
    client.post("/api/people", json={"name": "zzz"})
    assert _names(client) == ["AAA", "Bob", "zzz", "Protected profile"]


def test_correcting_a_result_replaces_its_number(home):  # noqa: F811
    client, alice, _, _ = home
    lab = client.post(url(alice, "lab_results"), json=VALID["lab_results"]).json()
    changed = client.patch(url(alice, "lab_results", lab["id"]), json={"result_value": "7.1"}).json()
    assert changed["numeric_value"] == 7.1
    changed = client.patch(url(alice, "lab_results", lab["id"]), json={"result_value": "<0.01", "numeric_value": 0.01}).json()
    exported = client.get(f"/api/people/{alice}/export/fhir").text
    assert '"valueString": "<0.01"' in exported and '"value": 0.01' not in exported


def test_a_medication_without_a_status_stays_on_the_active_list(home):  # noqa: F811
    client, alice, _, _ = home
    for status in ("", None):
        drug = client.post(url(alice, "medications"), json={"name": "Quietol", "status": status}).json()
        assert drug["status"] == "Active"
        client.patch(url(alice, "medications", drug["id"]), json={"status": status})
    assert client.get(f"/api/people/{alice}/emergency-snapshot").text.count("Quietol") == 2


@pytest.mark.parametrize(
    ("table", "wrong"),
    [
        ("health_entries", '"severity": 5.9'), ("health_entries", '"severity": 1e999'), ("health_entries", '"severity": true'),
        ("wearable_records", '"value": true'), ("wearable_records", '"value": "inf"'), ("wearable_records", '"value": 1' + "0" * 400),
        ("allergies", r'"allergen": "\ud800"'),
    ],
)  # fmt: skip
def test_a_number_or_text_that_cannot_be_kept_is_refused(home, table, wrong):  # noqa: F811
    client, alice, _, _ = home
    body = json.dumps(VALID[table])[:-1] + f", {wrong}}}"
    assert client.post(url(alice, table), content=body, headers={"content-type": "application/json"}).status_code == 422


def test_malformed_requests_are_explained(home):  # noqa: F811
    client, alice, _, _ = home
    assert client.get(f"/api/people/{2**70}").status_code == 422
    for body in ('{"name": NaN}', r'{"name": "\ud800"}'):
        assert client.post("/api/people", content=body, headers={"content-type": "application/json"}).status_code == 422
    huge = json.dumps({"tables": {"people": [{"id": 10**30, "name": "X"}]}})
    assert client.post("/api/import/backup", content=huge).status_code == 422


@pytest.mark.sqlite_only
def test_an_odd_birth_date_does_not_block_other_profile_edits(home):  # noqa: F811
    client, _, _, _ = home
    client.post("/api/import/fhir", content=_bundle(PATIENT | {"birthDate": "1980", "gender": "female"}))
    [person] = [person for person in client.get("/api/people").json() if person["name"] == "Pat"]
    edited = client.patch(f"/api/people/{person['id']}", json={"notes": "Moved"}).json()
    assert (edited["notes"], edited["date_of_birth"], edited["sex"]) == ("Moved", "1980", "Female")
    assert client.patch(f"/api/people/{person['id']}", json={"date_of_birth": "soon"}).status_code == 422
    assert client.patch(f"/api/people/{person['id']}", json={"name": ""}).status_code == 422


@pytest.mark.sqlite_only
def test_odd_flags_and_due_dates_are_not_reported_as_nothing(home):  # noqa: F811
    client, alice, bob, db_path = home
    services.create_item("lab_results", alice, {"test_name": "Sodium", "lab_date": "2026-01-01", "flag": "HH"}, db_path=db_path)
    services.create_item("reminders", alice, {"title": "Call", "reminder_type": "Lab", "due_date": "soon"}, db_path=db_path)
    assert [row["title"] for row in client.get(f"/api/people/{alice}/dashboard").json()["undated_reminders"]] == ["Call"]
    assert client.get(f"/api/people/{bob}/dashboard").json()["undated_reminders"] == []
    assert "Sodium" in client.get(f"/api/people/{alice}/emergency-snapshot").text
