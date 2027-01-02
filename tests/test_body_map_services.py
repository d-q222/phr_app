from __future__ import annotations

import pytest

import body_map_services
import db
import services
from body_map_services import get_records_for_body_part


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "body-map.db"
    db.init_db(path)
    return path


def _person(db_path, name="Person A"):
    return services.create_person({"name": name}, db_path=db_path)


def _add(table, person_id, data, db_path):
    return services.create_item(table, person_id, data, db_path=db_path)


@pytest.mark.parametrize(
    ("test_name", "body_part"),
    [("LDL", "heart"), ("creatinine", "kidneys"), ("ALT", "liver"), ("thyroid-stimulating hormone", "thyroid")],
)
def test_curated_lab_mappings(test_name, body_part, db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": test_name, "lab_date": "2026-01-01"}, db_path)

    assert [record.name for record in get_records_for_body_part(person_id, body_part, db_path)] == [test_name]


def test_unmapped_record_is_excluded(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "Unknown marker", "lab_date": "2026-01-01"}, db_path)

    assert get_records_for_body_part(person_id, "heart", db_path) == []


def test_stored_mapping_takes_precedence_without_mutating_source(db_path):
    person_id = _person(db_path)
    _add(
        "health_entries",
        person_id,
        {"title": "LDL", "entry_date": "2026-01-01", "body_part": "Lungs", "body_system": "Respiratory"},
        db_path,
    )
    source = services.list_items("health_entries", person_id, db_path=db_path)[0]

    assert get_records_for_body_part(person_id, "heart", db_path) == []
    record = get_records_for_body_part(person_id, "lungs", db_path)[0]
    assert record.mapping_source == "stored"
    assert record.body_parts == ("lungs",)
    assert source == services.list_items("health_entries", person_id, db_path=db_path)[0]


def test_explicit_system_mapping_is_honored_without_related_system_expansion(db_path):
    person_id = _person(db_path)
    _add(
        "health_entries",
        person_id,
        {"title": "Lung note", "entry_date": "2026-01-01", "body_system": "Respiratory"},
        db_path,
    )

    assert len(get_records_for_body_part(person_id, "lungs", db_path)) == 1
    assert get_records_for_body_part(person_id, "heart", db_path) == []


def test_explicit_body_part_does_not_expand_to_organs_sharing_its_system(db_path):
    person_id = _person(db_path)
    _add(
        "health_entries",
        person_id,
        {"title": "Thyroid note", "entry_date": "2026-01-01", "body_part": "Thyroid"},
        db_path,
    )

    assert len(get_records_for_body_part(person_id, "thyroid", db_path)) == 1
    assert get_records_for_body_part(person_id, "pancreas", db_path) == []


def test_explicit_cross_system_record_appears_once_under_each_part(db_path):
    person_id = _person(db_path)
    record_id = _add(
        "health_entries",
        person_id,
        {
            "title": "Cardiopulmonary follow-up",
            "entry_date": "2026-01-01",
            "body_part": "Heart, Lungs",
            "body_system": "Cardiovascular, Respiratory",
        },
        db_path,
    )

    for body_part in ("heart", "lungs"):
        records = get_records_for_body_part(person_id, body_part, db_path)
        assert [record.record_id for record in records] == [record_id]
        assert records[0].body_parts == ("heart", "lungs")
        assert records[0].body_systems == ("cardiovascular", "respiratory")


@pytest.mark.parametrize(
    ("table", "data", "body_part"),
    [
        ("lab_results", {"test_name": "LDL", "lab_date": "2026-01-01"}, "heart"),
        ("medications", {"name": "LDL", "status": "Active"}, "heart"),
        ("health_entries", {"title": "Entry", "entry_date": "2026-01-01", "body_part": "Heart"}, "heart"),
        ("appointments", {"title": "LDL", "appointment_date": "2026-01-01"}, "heart"),
        ("wearable_records", {"metric_type": "Glucose", "value": 100, "timestamp": "2026-01-01T10:00:00"}, "pancreas"),
    ],
)
def test_each_record_type_is_found_for_its_own_person_only(table, data, body_part, db_path):
    person_id, other = _person(db_path), _person(db_path, "Person B")
    record_id = _add(table, person_id, data, db_path)
    _add(table, other, data, db_path)

    [record] = get_records_for_body_part(person_id, body_part, db_path)

    assert (record.source_table, record.record_id, record.person_id) == (table, record_id, person_id)


def test_missing_optional_fields_stay_empty(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "LDL", "lab_date": "2026-01-01"}, db_path)

    record = get_records_for_body_part(str(person_id), "heart", db_path)[0]

    assert record.value is record.unit is record.status_flag is record.reference_range is record.summary_text is None
    assert record.body_parts == ("heart",)
    assert record.body_systems == ("cardiovascular",)


def test_only_a_lab_result_shows_the_range_its_lab_gave(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "LDL", "lab_date": "2026-01-01", "reference_low": 0, "reference_high": 100}, db_path)
    _add("wearable_records", person_id, {"metric_type": "Heart Rate", "timestamp": "2026-01-02", "value": 70, "unit": "bpm"}, db_path)
    found = {record.source_table: record.reference_range for record in get_records_for_body_part(person_id, "heart", db_path)}
    assert found["wearable_records"] is None
    assert "100" in str(found["lab_results"])


def test_different_source_records_are_not_collapsed(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "LDL", "lab_date": "2026-01-01"}, db_path)
    _add("appointments", person_id, {"title": "LDL", "appointment_date": "2026-01-01"}, db_path)

    assert len(get_records_for_body_part(person_id, "heart", db_path)) == 2


def test_invalid_body_part_id_is_rejected(db_path):
    with pytest.raises(ValueError, match="Unknown body part ID"):
        get_records_for_body_part(1, "chest", db_path)


def test_valid_body_part_with_no_records_returns_empty_list(db_path):
    person_id = _person(db_path)
    assert get_records_for_body_part(person_id, "brain", db_path) == []


def test_database_error_is_not_reported_as_no_data(db_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(body_map_services.services, "list_items", fail)
    with pytest.raises(RuntimeError, match="database unavailable"):
        get_records_for_body_part(1, "heart", db_path)


def test_a_whole_number_range_reads_as_the_lab_wrote_it():
    cases = ((0.0, 100.0), (3.5, None), (None, None))
    ranges = [body_map_services._reference_range({"reference_low": low, "reference_high": high}) for low, high in cases]
    assert ranges == ["0\u2013100", "3.5\u2013", None]


def test_a_result_kept_only_as_a_number_still_shows_its_value(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "LDL", "lab_date": "2026-01-01", "numeric_value": 106}, db_path)
    _add("lab_results", person_id, {"test_name": "LDL", "lab_date": "2026-01-02", "result_value": "<100", "numeric_value": 100}, db_path)

    assert [record.value for record in get_records_for_body_part(person_id, "heart", db_path)] == ["<100", 106]


def test_a_body_area_tells_a_flag_that_stands_from_one_that_has_passed(home):
    client, alice, bob, db_path = home
    for name, day, flag in (("HDL", "2026-01-02", "Low"), ("LDL", "2026-01-01", "Normal"), ("LDL", "2025-01-01", "High")):
        _add("lab_results", alice, {"test_name": name, "lab_date": day, "numeric_value": 50, "flag": flag}, db_path)
    _add("health_entries", alice, {"title": "Short walk", "entry_date": "2025-06-01", "body_part": "Heart"}, db_path)
    area, other = (client.get(f"/api/people/{person}/body-map/heart").json() for person in (alice, bob))

    assert [(record["name"], record["date"], record["flagged"]) for record in area["records"]] == [
        ("HDL", "2026-01-02", "current"),
        ("LDL", "2026-01-01", None),
        ("Short walk", "2025-06-01", None),
        ("LDL", "2025-01-01", "historical"),
    ]
    assert other["records"] == []


def test_a_body_area_gives_each_record_the_number_it_was_written_with(home):
    client, alice, _, db_path = home
    _add("lab_results", alice, {"test_name": "LDL", "lab_date": "2026-01-01", "result_value": "<100", "numeric_value": 100}, db_path)
    _add("wearable_records", alice, {"metric_type": "Heart Rate", "timestamp": "2026-01-02", "value": 70, "unit": "bpm"}, db_path)
    records = client.get(f"/api/people/{alice}/body-map/heart").json()["records"]

    assert [(record["name"], record["value"], record["numeric_value"]) for record in records] == [("Heart Rate", 70, 70), ("LDL", "<100", 100)]


def test_a_flag_without_a_readable_date_still_marks_its_part_of_the_body(home):
    client, alice, bob, db_path = home
    _add("lab_results", alice, {"test_name": "LDL", "lab_date": "last spring", "numeric_value": 190, "flag": "High"}, db_path)
    for lab_date, flag in (("2025-01-01", "High"), ("2026-01-01", "Normal")):
        _add("lab_results", alice, {"test_name": "ALT", "lab_date": lab_date, "numeric_value": 50, "flag": flag}, db_path)
    flagged, other = (
        {part["id"]: part["flagged"] for part in client.get(f"/api/people/{person}/body-map").json()["parts"] if part["flagged"]} for person in (alice, bob)
    )

    assert (flagged["heart"], flagged["liver"], other) == ("now", "earlier", {})
