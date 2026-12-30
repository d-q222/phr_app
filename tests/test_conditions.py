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


# --- condition_config: exact matching, and the mapping is a medical-safety surface ---------------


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
    """'Diabetes insipidus' is a different condition and must not inherit the Diabetes mapping."""
    assert condition_config.get_condition_record_mapping("Diabetes insipidus") == {}
    assert condition_config.get_condition_record_mapping("Pre-diabetes") == {}


def test_diabetes_mapping_asserts_no_treatment_relationship():
    """Regression on AGENTS.md section 5.

    Lisinopril is a blood-pressure drug and Atorvastatin is a statin. Listing either under Diabetes
    would have the app asserting a treatment relationship it has no basis for. Labs and wearables
    only -- no diabetes medication exists in the seed data.
    """
    diabetes = condition_config.get_condition_record_mapping("Diabetes")

    assert "medications" not in diabetes
    assert set(diabetes) == {"lab_results", "wearable_records"}


# --- condition_services: profile-scoped retrieval -------------------------------------------------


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


# --- the Tracked Conditions detail page ----------------------------------------------------------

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


# --- review follow-ups: the app must not invent data or overclaim --------------------------------


def test_noted_date_is_not_prefilled_with_today():
    """A form that starts on today would record a date the user never gave."""
    starts_today = {field.name: field.starts_today for kind in RECORD_TYPES if kind.table == "conditions" for field in kind.fields}

    assert starts_today["noted_date"] is False


def test_a_condition_saved_without_a_date_keeps_a_blank_date(db_path):
    person_id = _person(db_path)
    record_id = _add("conditions", person_id, {"condition_name": "Asthma", "noted_date": ""}, db_path)

    row = services.tracked_conditions(person_id, db_path=db_path)[0]

    assert row["id"] == record_id
    assert not row["noted_date"]


def _user_facing_condition_text():
    """The source of every screen that shows a condition or a chart, comments included."""
    sources = [WEB / "pages/Conditions.tsx", WEB / "charts/Charts.tsx", WEB / "charts/data.ts"]
    return " ".join(path.read_text(encoding="utf-8") for path in sources).lower()


def test_user_facing_condition_copy_makes_no_currency_or_attachment_claim():
    """Without a status column the app cannot claim a condition is ongoing, and the mapping is
    type-level, so no copy may say a specific record belongs to a condition."""
    text = _user_facing_condition_text()

    assert "ongoing" not in text
    assert "matching this condition" not in text
    assert "relevant to" not in text


def test_user_facing_condition_copy_passes_no_judgement_on_any_value():
    """Describing a trend is allowed; grading it is not.

    "decreased" is arithmetic over two stored numbers. "improved" is an opinion about whether that
    was good, which needs clinical context the app does not have. This guards the line between them
    now that charts make it much easier to cross.
    """
    text = _user_facing_condition_text()

    for word in ("improved", "improving", "worsened", "worsening", "well controlled", "well-managed", "healthy", "concerning"):
        assert word not in text, f"user-facing condition copy passes judgement with {word!r}"


# --- the demo data must not assert anything its own records contradict ---------------------------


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
    """Record names present in the JSON-backup-shaped seed file, keyed by table."""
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
    """Record names present in the FHIR-shaped demo bundle, keyed by the table each will land in.

    Mirrors `fhir._observation_from_resource`'s routing so the guard checks the table a name will
    actually occupy rather than where it looks like it belongs.
    """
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
    """A seeded condition with no mapping silently shows 'no records mapped' to the user."""
    bundle_conditions = [
        (resource.get("code") or {}).get("text")
        for resource in _demo_bundle_resources()
        if resource.get("resourceType") == "Condition"
    ]
    seeded = [row["condition_name"] for row in _sample_tables().get("conditions", [])]
    for name in seeded + bundle_conditions:
        assert condition_config.get_condition_record_mapping(name), f"{name} has no mapping"


def test_every_mapped_record_name_exists_in_a_shipped_dataset():
    """Guards the cross-agent contract: a renamed record silently stops appearing.

    Widened, not weakened, when the demo bundle arrived. The seed file and the bundle are two
    shipped datasets and neither can hold every mapped name on its own -- the Riveras are
    deliberately left untouched, so the conditions only Devon Marsh carries can never appear in the
    seed file. A name is satisfied by appearing in *either*; a name in neither is still a failure
    that names the exact triple.
    """
    from_backup = _record_names_from_backup(_sample_tables())
    from_bundle = _record_names_from_bundle(_demo_bundle_resources())
    missing = []
    for condition, mapping in condition_config.CONDITION_RECORD_MAPPINGS.items():
        for table, names in mapping.items():
            present = from_backup[table] | from_bundle[table]
            missing += [f"{condition}/{table}/{n}" for n in names if n not in present]
    assert missing == [], f"mapped names absent from every shipped dataset: {missing}"


def test_demo_bundle_conditions_resolve_inside_the_bundle_itself():
    """Stricter than the union guard: Devon's own conditions must be satisfied by his own records.

    The union guard would be happy if a name Devon needs happened to exist in Alex's seed data.
    That would still leave the imported profile's page empty, which is the thing being demoed.
    """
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
    """A sparkline must draw a series the condition's own record list also shows.

    Without this, `CONDITION_PRIMARY_METRIC` could name a record the condition does not map, and the
    at-a-glance chart would show a line that appears nowhere else on the page.
    """
    for condition, (table, record_name) in condition_config.CONDITION_PRIMARY_METRIC.items():
        mapping = condition_config.get_condition_record_mapping(condition)
        assert record_name in mapping.get(table, ()), f"{condition} primary metric {record_name} is unmapped"


def test_every_mapped_condition_has_a_primary_metric():
    """Otherwise the all-conditions sparkline panel is silently missing a facet."""
    for condition in condition_config.CONDITION_RECORD_MAPPINGS:
        assert condition_config.get_condition_primary_metric(condition), f"{condition} has no primary metric"


def test_seeded_conditions_are_supported_by_the_profiles_own_records(tmp_path):
    """Regression on the fabricated-diagnosis defect.

    Every seeded condition must actually surface records for the profile it is attached to. A label
    with nothing behind it is exactly the failure this replaced.
    """
    demo_path = create_demo_database(tmp_path)
    for person in services.list_people(db_path=demo_path):
        person_id = int(person["id"])
        for row in services.tracked_conditions(person_id, db_path=demo_path):
            found = get_records_for_condition(person_id, row["condition_name"], db_path=demo_path)
            assert found, f"{person['name']} / {row['condition_name']} surfaces nothing"


def test_sample_data_makes_no_diabetes_claim():
    """Alex's A1c results are 5.8/5.7/5.5/5.4, the last two source-flagged Normal.

    Labelling her diabetic asserts a diagnosis her own records contradict. Prediabetes is what the
    source-flagged values support.
    """
    names = {row["condition_name"] for row in _sample_tables().get("conditions", [])}

    assert "Diabetes" not in names


# --- conditions reach the two Markdown documents, profile-scoped ---------------------------------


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
    # Conditions belong above medications in an emergency document.
    assert snapshot.index("## Tracked Conditions") < snapshot.index("## Active Medications")


def test_summaries_report_no_conditions_without_implying_absence_of_illness(db_path):
    person_id = _person(db_path)

    summary = services.generate_provider_summary(person_id, db_path=db_path)
    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)

    for document in (summary, snapshot):
        section = document.split("## Tracked Conditions")[1].splitlines()[1]
        assert section == "None recorded."


# --- regressions from the 2026-08-04 independent review ---------------------------------------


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
    """`refuted` means a clinician considered it and ruled it out.

    Dropping `verificationStatus` is right for active-versus-resolved -- the schema has no column for
    it and inventing one would overclaim. It inverts for a negation: importing "Cancer / refuted" as
    a tracked condition asserts a diagnosis the source explicitly excluded, and the row then appeared
    in the Emergency Snapshot.
    """
    import imports_exports

    result = imports_exports.import_fhir_bundle(
        _bundle(("Cancer", "refuted"), ("Typo Condition", "entered-in-error"), ("Asthma", "confirmed")),
        db_path=db_path,
    )

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Asthma"]
    # Visible, not silent: the user can see what did not come in and why.
    reasons = {entry["reason"] for entry in result["skipped"]}
    assert any("refuted" in reason for reason in reasons)
    assert any("entered-in-error" in reason for reason in reasons)
    assert result["imported"]["conditions"] == 1


def test_a_refuted_condition_never_reaches_the_emergency_snapshot(db_path):
    """The document an emergency responder reads is the reason this matters most."""
    import imports_exports

    imports_exports.import_fhir_bundle(_bundle(("Cancer", "refuted")), db_path=db_path)
    person_id = services.list_people(db_path=db_path)[0]["id"]

    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)

    assert "Cancer" not in snapshot


def test_a_condition_with_no_verification_status_still_imports(db_path):
    """Real bundles routinely omit it, including this repository's own demo bundle."""
    import imports_exports

    imports_exports.import_fhir_bundle(_bundle(("Hypothyroidism", None)), db_path=db_path)

    person_id = services.list_people(db_path=db_path)[0]["id"]
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Hypothyroidism"]


def test_a_condition_coded_only_by_number_is_skipped_not_named_after_its_code(db_path):
    """`_text_from_codeable` falls back to `coding[].code`, which is right for a lab and wrong here.

    Machine-generated EHR exports routinely code a Condition as SNOMED `44054006` with no text and
    no display. The shared helper turned that into a tracked condition literally named "44054006",
    shown in the condition list and the Emergency Snapshot and matching no mapping -- the same
    failure the converter's "no fallback name" rule exists to prevent, arriving by another door.
    """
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
    # The one carrying a human-readable display still imports; only the bare code is refused.
    assert [row["condition_name"] for row in services.tracked_conditions(person_id, db_path=db_path)] == ["Diabetes"]
    assert [entry["id"] for entry in result["skipped"]] == ["c1"]
    assert "44054006" not in services.generate_emergency_snapshot(person_id, db_path=db_path)


def test_a_refused_condition_reports_the_refusal_not_the_missing_patient(db_path):
    """Precedence when a resource fails two ways at once.

    The verification-status refusal is intrinsic and terminal -- repairing the subject reference
    would not make the condition importable -- so it is the more useful reason to show.
    """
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
    """`provisional` and `differential` withhold the claim; storing them unqualified asserts it.

    There is no status column to carry "the source has not confirmed this", and the tracked list
    feeds the Emergency Snapshot, so an unqualified row states more than the bundle does.
    """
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
    """The name must be readable; the code must not vanish.

    A bare code is a bad medical name -- SNOMED 227493005 in an Emergency Snapshot tells a responder
    nothing. But dropping it is worse than showing it: SNOMED 7980 *is* Penicillin G, and replacing
    that with "Unknown allergen" loses the drug to avoid entirely, silently, in the document
    someone reads in an emergency. The placeholder names the row; the note keeps what was dropped.
    """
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
    # The standard lowercase `survey` category is a routing code, not a body system.
    assert entry["body_system"] is None
    # And no bare code is presented as a medical name anywhere a person reads.
    snapshot = services.generate_emergency_snapshot(person_id, db_path=db_path)
    assert "- 7980" not in snapshot


def test_a_refuted_allergy_is_refused_like_a_refuted_condition(db_path):
    """AllergyIntolerance carries the same verificationStatus value set and the same stakes.

    A false penicillin allergy in an Emergency Snapshot makes a clinician withhold a first-line
    drug, so a source saying "we ruled this out" must not arrive as a real allergy.
    """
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
    """`{"text": "refuted"}` is an ordinary shape -- this module's own exporter emits text-only
    CodeableConcepts -- and checking `coding[]` alone let it walk past the whole refusal set."""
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
    """Allergen, medication and health-entry titles reach the provider summary and the snapshot."""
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
