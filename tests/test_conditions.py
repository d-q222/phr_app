from __future__ import annotations

import json
from pathlib import Path

import pytest

import condition_config
import db
import services
from backend.demo import SAMPLE_DATA_PATH, create_demo_database
from backend.records import RECORD_TYPES
from condition_services import get_records_for_condition

WEB = Path(__file__).resolve().parent.parent / "web/src"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "conditions.db"
    db.init_db(path)
    return path


def _person(db_path, name="Person A"):
    return services.create_person({"name": name}, db_path=db_path)


def _add(table, person_id, data, db_path):
    return services.create_item(table, person_id, data, db_path=db_path)


def test_condition_lookup_is_case_and_whitespace_insensitive():
    assert condition_config.get_condition_record_mapping("  diabetes  ") == (
        condition_config.get_condition_record_mapping("Diabetes")
    )
    assert condition_config.get_condition_record_mapping("HYPERTENSION") != {}


def test_unknown_condition_maps_to_nothing_without_raising():
    assert condition_config.get_condition_record_mapping("Not A Tracked Condition") == {}
    assert condition_config.get_condition_record_mapping("") == {}
    assert condition_config.get_condition_record_mapping(None) == {}


def test_matching_is_exact_not_substring():
    assert condition_config.get_condition_record_mapping("Diabetes insipidus") == {}
    assert condition_config.get_condition_record_mapping("Pre-diabetes") == {}


def test_diabetes_mapping_asserts_no_treatment_relationship():
    diabetes = condition_config.get_condition_record_mapping("Diabetes")

    assert "medications" not in diabetes
    assert set(diabetes) == {"lab_results", "wearable_records"}


def test_records_for_condition_returns_only_the_selected_profile(db_path):
    selected = _person(db_path, "Selected")
    other = _person(db_path, "Other")
    for person_id in (selected, other):
        _add("lab_results", person_id, {"test_name": "Hemoglobin A1c", "lab_date": "2026-01-01"}, db_path)

    result = get_records_for_condition(selected, "Diabetes", db_path=db_path)

    assert set(result) == {"lab_results"}
    assert [row["person_id"] for row in result["lab_results"]] == [selected]


def test_records_for_condition_ignores_unmapped_record_names(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "Hemoglobin A1c", "lab_date": "2026-01-01"}, db_path)
    _add("lab_results", person_id, {"test_name": "Troponin I", "lab_date": "2026-01-02"}, db_path)

    result = get_records_for_condition(person_id, "Diabetes", db_path=db_path)

    assert [row["test_name"] for row in result["lab_results"]] == ["Hemoglobin A1c"]


def test_records_for_unmapped_condition_is_empty_not_an_error(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "Hemoglobin A1c", "lab_date": "2026-01-01"}, db_path)

    assert get_records_for_condition(person_id, "Scurvy", db_path=db_path) == {}


def test_records_for_condition_omits_tables_with_no_matches(db_path):
    person_id = _person(db_path)
    _add("lab_results", person_id, {"test_name": "Hemoglobin A1c", "lab_date": "2026-01-01"}, db_path)

    result = get_records_for_condition(person_id, "Diabetes", db_path=db_path)

    assert "wearable_records" not in result


DEMO_BUNDLE = Path(__file__).resolve().parent.parent / "demo_data" / "devon_marsh_fhir_bundle.json"
DETAIL_SECTIONS = [
    "Measurement trends",
    "First and most recent",
    "Source-flag history",
    "Monitoring cadence",
    "Variability",
    "Recorded symptom severity",
    "All tracked conditions",
    "Linked records",
]


def test_noted_date_is_not_prefilled_with_today():
    starts_today = {field.name: field.starts_today for kind in RECORD_TYPES if kind.table == "conditions" for field in kind.fields}

    assert starts_today["noted_date"] is False


def test_a_condition_saved_without_a_date_keeps_a_blank_date(db_path):
    person_id = _person(db_path)
    record_id = _add("conditions", person_id, {"condition_name": "Asthma", "noted_date": ""}, db_path)

    row = services.tracked_conditions(person_id, db_path=db_path)[0]

    assert row["id"] == record_id
    assert not row["noted_date"]


def _user_facing_condition_text():
    sources = [WEB / "pages/Conditions.tsx", WEB / "charts/Charts.tsx", WEB / "charts/data.ts"]
    return " ".join(path.read_text(encoding="utf-8") for path in sources).lower()


def test_user_facing_condition_copy_makes_no_currency_or_attachment_claim():
    text = _user_facing_condition_text()

    assert "ongoing" not in text
    assert "matching this condition" not in text
    assert "relevant to" not in text


def test_user_facing_condition_copy_passes_no_judgement_on_any_value():
    text = _user_facing_condition_text()

    for word in ("improved", "improving", "worsened", "worsening", "well controlled", "well-managed", "healthy", "concerning"):
        assert word not in text, f"user-facing condition copy passes judgement with {word!r}"


RECORD_NAME_COLUMNS = {
    "lab_results": "test_name",
    "medications": "name",
    "wearable_records": "metric_type",
    "health_entries": "title",
}
DEMO_BUNDLE_PATH = Path(__file__).resolve().parent.parent / "demo_data" / "devon_marsh_fhir_bundle.json"


def _sample_tables():
    return json.loads(Path(SAMPLE_DATA_PATH).read_text(encoding="utf-8"))["tables"]


def _record_names_from_backup(tables):
    return {
        table: {row.get(column) for row in tables.get(table, [])}
        for table, column in RECORD_NAME_COLUMNS.items()
    }


def _demo_bundle_resources():
    return [
        entry["resource"]
        for entry in json.loads(DEMO_BUNDLE_PATH.read_text(encoding="utf-8"))["entry"]
        if entry.get("resource")
    ]


def _record_names_from_bundle(resources):
    names = {table: set() for table in RECORD_NAME_COLUMNS}
    for resource in resources:
        text = (resource.get("code") or {}).get("text")
        if resource.get("resourceType") == "MedicationStatement":
            names["medications"].add((resource.get("medicationCodeableConcept") or {}).get("text"))
        elif resource.get("resourceType") == "Observation":
            category = " ".join((item.get("text") or "") for item in resource.get("category", [])).lower()
            if "laboratory" in category:
                names["lab_results"].add(text)
            elif "wearable" in category:
                names["wearable_records"].add(text)
            else:
                names["health_entries"].add(text)
    return names


def test_every_seeded_condition_has_a_mapping():
    bundle_conditions = [
        (resource.get("code") or {}).get("text")
        for resource in _demo_bundle_resources()
        if resource.get("resourceType") == "Condition"
    ]
    seeded = [row["condition_name"] for row in _sample_tables().get("conditions", [])]
    for name in seeded + bundle_conditions:
        assert condition_config.get_condition_record_mapping(name), f"{name} has no mapping"


def test_every_mapped_record_name_exists_in_a_shipped_dataset():
    from_backup = _record_names_from_backup(_sample_tables())
    from_bundle = _record_names_from_bundle(_demo_bundle_resources())
    missing = []
    for condition, mapping in condition_config.CONDITION_RECORD_MAPPINGS.items():
        for table, names in mapping.items():
            present = from_backup[table] | from_bundle[table]
            missing += [f"{condition}/{table}/{n}" for n in names if n not in present]
    assert missing == [], f"mapped names absent from every shipped dataset: {missing}"


def test_demo_bundle_conditions_resolve_inside_the_bundle_itself():
    from_bundle = _record_names_from_bundle(_demo_bundle_resources())
    bundle_conditions = [
        (resource.get("code") or {}).get("text")
        for resource in _demo_bundle_resources()
        if resource.get("resourceType") == "Condition"
    ]
    missing = []
    for condition in bundle_conditions:
        for table, names in condition_config.get_condition_record_mapping(condition).items():
            missing += [f"{condition}/{table}/{n}" for n in names if n not in from_bundle[table]]
    assert missing == [], f"bundle conditions with no backing records in the bundle: {missing}"


def test_every_primary_metric_is_in_its_conditions_mapping():
    for condition, (table, record_name) in condition_config.CONDITION_PRIMARY_METRIC.items():
        mapping = condition_config.get_condition_record_mapping(condition)
        assert record_name in mapping.get(table, ()), f"{condition} primary metric {record_name} is unmapped"


def test_every_mapped_condition_has_a_primary_metric():
    for condition in condition_config.CONDITION_RECORD_MAPPINGS:
        assert condition_config.get_condition_primary_metric(condition), f"{condition} has no primary metric"


def test_seeded_conditions_are_supported_by_the_profiles_own_records(tmp_path):
    demo_path = create_demo_database(tmp_path)
    for person in services.list_people(db_path=demo_path):
        person_id = int(person["id"])
        for row in services.tracked_conditions(person_id, db_path=demo_path):
            found = get_records_for_condition(person_id, row["condition_name"], db_path=demo_path)
            assert found, f"{person['name']} / {row['condition_name']} surfaces nothing"


def test_sample_data_makes_no_diabetes_claim():
    names = {row["condition_name"] for row in _sample_tables().get("conditions", [])}

    assert "Diabetes" not in names


def test_provider_summary_includes_only_this_profiles_conditions(db_path):
    selected = _person(db_path, "Selected")
    other = _person(db_path, "Other")
    _add("conditions", selected, {"condition_name": "Hypertension", "source": "Primary Care"}, db_path)
    _add("conditions", other, {"condition_name": "Prediabetes", "source": "Cardiologist"}, db_path)

    summary = services.generate_provider_summary(selected, db_path=db_path)

    assert "## Tracked Conditions" in summary
    assert "Hypertension (reported by Primary Care)" in summary
    assert "Prediabetes" not in summary


def test_emergency_snapshot_includes_only_this_profiles_conditions(db_path):
    selected = _person(db_path, "Selected")
    other = _person(db_path, "Other")
    _add("conditions", selected, {"condition_name": "Hypertension", "source": "Primary Care"}, db_path)
    _add("conditions", other, {"condition_name": "Prediabetes"}, db_path)

    snapshot = services.generate_emergency_snapshot(selected, db_path=db_path)

    assert "## Tracked Conditions" in snapshot
    assert "Hypertension" in snapshot
    assert "Prediabetes" not in snapshot
    assert snapshot.index("## Tracked Conditions") < snapshot.index("## Active Medications")


def test_summaries_report_no_conditions_without_implying_absence_of_illness(db_path):
    person_id = _person(db_path)

    summary = services.generate_provider_summary(person_id, db_path=db_path)
    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)

    for document in (summary, snapshot):
        section = document.split("## Tracked Conditions")[1].splitlines()[1]
        assert section == "None recorded."


def _bundle(*conditions):
    return json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                *(
                    {
                        "resource": {
                            "resourceType": "Condition",
                            "id": f"c{index}",
                            "subject": {"reference": "Patient/p1"},
                            "code": {"text": name},
                            **({"verificationStatus": {"coding": [{"code": status}]}} if status else {}),
                        }
                    }
                    for index, (name, status) in enumerate(conditions)
                ),
            ],
        }
    )


def test_a_refuted_condition_is_not_imported_as_a_tracked_condition(db_path):
    import imports_exports

    result = imports_exports.import_fhir_bundle(
        _bundle(("Cancer", "refuted"), ("Typo Condition", "entered-in-error"), ("Asthma", "confirmed")),
        db_path=db_path,
    )

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Asthma"]
    reasons = {entry["reason"] for entry in result["skipped"]}
    assert any("refuted" in reason for reason in reasons)
    assert any("entered-in-error" in reason for reason in reasons)
    assert result["imported"]["conditions"] == 1


def test_a_refuted_condition_never_reaches_the_emergency_snapshot(db_path):
    import imports_exports

    imports_exports.import_fhir_bundle(_bundle(("Cancer", "refuted")), db_path=db_path)
    person_id = services.list_people(db_path=db_path)[0]["id"]

    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)

    assert "Cancer" not in snapshot


def test_a_condition_with_no_verification_status_still_imports(db_path):
    import imports_exports

    imports_exports.import_fhir_bundle(_bundle(("Hypothyroidism", None)), db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Hypothyroidism"]


def test_a_condition_coded_only_by_number_is_skipped_not_named_after_its_code(db_path):
    import imports_exports

    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {
                    "resource": {
                        "resourceType": "Condition",
                        "id": "c1",
                        "subject": {"reference": "Patient/p1"},
                        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006"}]},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Condition",
                        "id": "c2",
                        "subject": {"reference": "Patient/p1"},
                        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "Diabetes"}]},
                    }
                },
            ],
        }
    )

    result = imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Diabetes"]
    assert [entry["id"] for entry in result["skipped"]] == ["c1"]
    assert "44054006" not in services.generate_emergency_snapshot(person_id, db_path=db_path)


def test_a_refused_condition_reports_the_refusal_not_the_missing_patient(db_path):
    import imports_exports

    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {"resource": {"resourceType": "Patient", "id": "p2", "name": [{"text": "Second Person"}]}},
                {
                    "resource": {
                        "resourceType": "Condition",
                        "id": "c1",
                        "subject": {"reference": "Patient/ghost"},
                        "code": {"text": "Cancer"},
                        "verificationStatus": {"coding": [{"code": "refuted"}]},
                    }
                },
            ],
        }
    )

    result = imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    reason = next(entry["reason"] for entry in result["skipped"] if entry["id"] == "c1")
    assert "refuted" in reason
    assert "No matching Patient" not in reason


def test_uncertain_conditions_are_refused_along_with_the_negated_ones(db_path):
    import imports_exports

    result = imports_exports.import_fhir_bundle(
        _bundle(
            ("Provisional Thing", "provisional"),
            ("Differential Thing", "differential"),
            ("Unconfirmed Thing", "unconfirmed"),
            ("Asthma", "confirmed"),
        ),
        db_path=db_path,
    )

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Asthma"]
    assert len(result["skipped"]) == 3


def test_a_bare_terminology_code_becomes_a_placeholder_name_and_a_provenance_note(db_path):
    import imports_exports

    penicillin = {"coding": [{"system": "http://snomed.info/sct", "code": "7980"}]}
    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {
                    "resource": {
                        "resourceType": "AllergyIntolerance",
                        "id": "a1",
                        "patient": {"reference": "Patient/p1"},
                        "code": penicillin,
                        "reaction": [{"description": "Hives", "severity": "severe"}],
                    }
                },
                {
                    "resource": {
                        "resourceType": "MedicationStatement",
                        "id": "m1",
                        "subject": {"reference": "Patient/p1"},
                        "medicationCodeableConcept": penicillin,
                        "status": "active",
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "entry-1",
                        "subject": {"reference": "Patient/p1"},
                        "category": [{"coding": [{"code": "survey"}]}],
                        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "267036007"}]},
                        "effectiveDateTime": "2026-01-03",
                    }
                },
            ],
        }
    )

    imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    allergy = services.list_items("allergies", person_id, db_path=db_path)[0]
    assert allergy["allergen"] == "Unknown allergen"
    assert "7980" in allergy["notes"] and "snomed" in allergy["notes"].lower()
    medication = services.list_items("medications", person_id, db_path=db_path)[0]
    assert medication["name"] == "Unknown medication"
    assert "7980" in medication["notes"]
    entry = services.list_items("health_entries", person_id, db_path=db_path)[0]
    assert entry["title"] == "FHIR observation"
    assert "267036007" in entry["note"]
    assert entry["body_system"] is None
    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)
    assert "- 7980" not in snapshot


def test_a_refuted_allergy_is_refused_like_a_refuted_condition(db_path):
    import imports_exports

    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {
                    "resource": {
                        "resourceType": "AllergyIntolerance",
                        "id": "a1",
                        "patient": {"reference": "Patient/p1"},
                        "code": {"text": "Penicillin"},
                        "verificationStatus": {"coding": [{"code": "refuted"}]},
                    }
                },
                {
                    "resource": {
                        "resourceType": "AllergyIntolerance",
                        "id": "a2",
                        "patient": {"reference": "Patient/p1"},
                        "code": {"text": "Latex"},
                    }
                },
            ],
        }
    )

    result = imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["allergen"] for row in services.list_items("allergies", person_id, db_path=db_path)] == ["Latex"]
    assert [entry["id"] for entry in result["skipped"]] == ["a1"]
    assert "Penicillin" not in services.generate_emergency_snapshot(person_id, db_path=db_path)


def test_a_text_only_verification_status_is_matched_too(db_path):
    import imports_exports

    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {
                    "resource": {
                        "resourceType": "Condition",
                        "id": "c1",
                        "subject": {"reference": "Patient/p1"},
                        "code": {"text": "Cancer"},
                        "verificationStatus": {"text": "refuted"},
                    }
                },
            ],
        }
    )

    result = imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert services.tracked_conditions(person_id, db_path=db_path) == []
    assert len(result["skipped"]) == 1
    assert "Cancer" not in services.generate_emergency_snapshot(person_id, db_path=db_path)


def test_no_imported_record_is_ever_named_after_a_bare_terminology_code(db_path):
    import imports_exports

    coded = {"coding": [{"system": "http://snomed.info/sct", "code": "227493005"}]}
    bundle = json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"text": "Fictional Person"}]}},
                {"resource": {"resourceType": "AllergyIntolerance", "id": "a1", "patient": {"reference": "Patient/p1"}, "code": coded}},
                {
                    "resource": {
                        "resourceType": "MedicationStatement",
                        "id": "m1",
                        "subject": {"reference": "Patient/p1"},
                        "medicationCodeableConcept": coded,
                        "status": "active",
                    }
                },
            ],
        }
    )

    imports_exports.import_fhir_bundle(bundle, db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["allergen"] for row in services.list_items("allergies", person_id, db_path=db_path)] == ["Unknown allergen"]
    assert [row["name"] for row in services.list_items("medications", person_id, db_path=db_path)] == ["Unknown medication"]
    assert "227493005" not in services.generate_emergency_snapshot(person_id, db_path=db_path)
