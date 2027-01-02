from __future__ import annotations

import base64
import json
import zipfile
import zlib
from datetime import date
from io import BytesIO

import pytest

import ccda
import db
import fhir
import hospital_records
import incoming
import services
from backend import transfer
from models import is_source_flagged

DAY = "20260105"


def loinc(code, name, extra=""):
    shown = f' displayName="{name}"' if name else ""
    return f'<code code="{code}" codeSystem="2.16.840.1.113883.6.1"{shown}>{extra}</code>'


def section(code, title, *entries, text=""):
    return f'<component><section><code code="{code}"/><title>{title}</title><text>{text}</text>{"".join(f"<entry>{e}</entry>" for e in entries)}</section></component>'


def summary(*sections, name=("Alice", "Example"), born="19800501", header=""):
    birth = f'<birthTime value="{born}"/>' if born else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{header}<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f'xmlns:sdtc="urn:hl7-org:sdtc"><recordTarget><patientRole><patient><name><given>{name[0]}</given><family>{name[1]}</family></name>{birth}'
        f"</patient></patientRole></recordTarget><component><structuredBody>{''.join(sections)}</structuredBody></component></ClinicalDocument>"
    ).encode()


def observation(code, value, *, when=DAY, status="completed", flag="", ranges=""):
    marked = f'<interpretationCode code="{flag}"/>' if flag else ""
    time = f'<effectiveTime value="{when}"/>' if when else ""
    return f'<observation classCode="OBS" moodCode="EVN">{code}<statusCode code="{status}"/>{time}{value}{marked}{ranges}</observation>'


def panel(*observations, when=DAY):
    return f'<organizer><statusCode code="completed"/><effectiveTime><low value="{when}"/></effectiveTime>{"".join(f"<component>{o}</component>" for o in observations)}</organizer>'


def number(value, unit):
    return f'<value xsi:type="PQ" value="{value}" unit="{unit}"/>'


def span(low="", high="", inclusive="true"):
    ends = "".join(f'<{side} value="{value}" unit="mg/dL" inclusive="{inclusive}"/>' for side, value in (("low", low), ("high", high)) if value)
    return f'<value xsi:type="IVL_PQ">{ends}</value>'


def usual(low="", high=""):
    return f"<referenceRange><observationRange>{span(low, high)}</observationRange></referenceRange>"


def labs(*observations, **about):
    return section("30954-2", "Results", panel(*observations), **about)


def medicine(name, status="active", *, start="20250210", end="", extra="", negated="false"):
    until = f'<high value="{end}"/>' if end else '<high nullFlavor="NI"/>'
    return (
        f'<substanceAdministration negationInd="{negated}">{extra}<statusCode code="{status}"/><effectiveTime xsi:type="IVL_TS"><low value="{start}"/>{until}</effectiveTime>'
        f'<effectiveTime xsi:type="PIVL_TS"><period value="12" unit="h"/></effectiveTime><doseQuantity value="1"/><consumable><manufacturedProduct>'
        f"<manufacturedMaterial>{loinc('1', name)}<lotNumberText>L7</lotNumberText></manufacturedMaterial></manufacturedProduct></consumable></substanceAdministration>"
    )


def allergy(allergen, *, negated="false"):
    severity = f'<entryRelationship typeCode="SUBJ"><observation>{loinc("SEV", "Severity")}<value xsi:type="CD" displayName="Moderate"/></observation></entryRelationship>'
    reaction = f'<entryRelationship typeCode="MFST"><observation>{loinc("ASSERTION", "")}<value xsi:type="CD" displayName="Hives"/>{severity}</observation></entryRelationship>'
    return (
        f'<act><statusCode code="active"/><entryRelationship typeCode="SUBJ"><observation negationInd="{negated}"><value xsi:type="CD" displayName="Allergy to substance"/>'
        f'<participant typeCode="CSM"><participantRole><playingEntity>{allergen}</playingEntity></participantRole></participant>{reaction}</observation></entryRelationship></act>'
    )


def problem(name, *, onset="20240301", negated="false"):
    return (
        f'<act><entryRelationship typeCode="SUBJ"><observation negationInd="{negated}">{loinc("55607006", "Problem")}<statusCode code="completed"/>'
        f'<effectiveTime><low value="{onset}"/></effectiveTime><value xsi:type="CD" displayName="{name}"/></observation></entryRelationship></act>'
    )


def rows(person, table, db_path):
    return services.list_items(table, person, order_by="id", descending=False, db_path=db_path)


def zipped(**files):
    target = BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for name, content in files.items():
            archive.writestr(name.replace("__", "/").replace("_", "."), content)
    return target.getvalue()


def patient(**about):
    return {"resourceType": "Patient", "id": "p", "name": [{"text": "Alice Example"}], "birthDate": "1980-05-01"} | about


def bundle(*resources, **about):
    mine = [{"subject": {"reference": "Patient/p"}} | item for item in resources]
    return {"resourceType": "Bundle", "entry": [{"resource": item} for item in (patient(**about), *mine)]}


def coded(name, code="", system="http://loinc.org"):
    return {"text": name, "coding": [{"system": system, "code": code}]}


@pytest.fixture
def take(home):
    _, alice, _, db_path = home
    services.update_person(alice, {"date_of_birth": "1980-05-01"}, db_path=db_path)

    def run(content, person=alice):
        written = json.dumps(content).encode() if isinstance(content, dict) else content
        return hospital_records.import_file(written, person, db_path=db_path), lambda table: rows(person, table, db_path)

    return run


def test_a_lab_result_keeps_its_number_range_flag_and_date(take):
    answer, kept = take(
        summary(
            labs(observation(loinc("13457-7", "LDL CHOL CALC (NIH)"), number("146", "mg/dL"), when="202601051430-0500", flag="H", ranges=usual(high="100")))
        )
    )
    [lab] = kept("lab_results")
    assert (lab["test_name"], lab["result_value"], lab["numeric_value"], lab["unit"]) == ("LDL Cholesterol", "146", 146, "mg/dL")
    assert (lab["reference_low"], lab["reference_high"], lab["flag"], lab["lab_date"]) == (None, 100, "High", "2026-01-05")
    assert lab["notes"] == "The source calls it LDL CHOL CALC (NIH)."
    assert (answer["patient"], answer["added"], answer["skipped"]) == ("Alice Example born 1980-05-01", 1, [])


@pytest.mark.parametrize(
    ("value", "written"),
    [
        (span("0", "5"), "0 to 5"),
        (span(high="5"), "<=5"),
        (span(high="5", inclusive="false"), "<5"),
        (span(low="90"), ">=90"),
        ('<value xsi:type="ST">Not detected</value>', "Not detected"),
    ],
)
def test_a_result_that_is_not_one_number_is_kept_as_written_and_never_as_a_number(take, value, written):
    _, kept = take(summary(labs(observation(loinc("x", "Assay"), value, when=""))))
    [lab] = kept("lab_results")
    assert (lab["result_value"], lab["numeric_value"], lab["lab_date"]) == (written, None, "2026-01-05")


def test_a_range_in_words_is_kept_as_words(take):
    words = "<referenceRange><observationRange><text>{}</text></observationRange></referenceRange>"
    _, kept = take(
        summary(
            labs(
                observation(
                    loinc("x", "Titer"), '<value xsi:type="ST">1:80</value>', ranges=words.format("Negative, less than 1:80") + words.format("Borderline 1:80")
                )
            )
        )
    )
    [lab] = kept("lab_results")
    assert (lab["reference_low"], lab["reference_high"]) == (None, None)
    assert lab["notes"] == "The lab's range: Negative, less than 1:80; Borderline 1:80."


def test_a_name_only_in_the_readable_part_is_found(take):
    pointed = '<originalText><reference value="#r1"/></originalText>'
    _, kept = take(
        summary(
            labs(observation(loinc("x", "", pointed), number("4", "1")), text='<table><tr><td ID="r1">Ferritin</td></tr></table>'),
            section("48765-2", "Allergies", allergy(f'<code nullFlavor="OTH">{pointed}</code>'), text='<content ID="r1">Trial drug 7</content>'),
        )
    )
    assert [(lab["test_name"], lab["unit"]) for lab in kept("lab_results")] == [("Ferritin", None)]
    *_, found = kept("allergies")
    assert (found["allergen"], found["reaction"], found["severity"]) == ("Trial drug 7", "Hives", "Moderate")


def test_vital_signs_become_readings_that_pair_up(take):
    vitals = panel(
        observation(loinc("8480-6", "Systolic"), number("128", "mm[Hg]"), when="20260105143000"),
        observation(loinc("8462-4", "Diastolic"), number("82", "mm[Hg]"), when="20260105143000"),
        observation(loinc("8867-4", "Heart rate"), number("70", "/min")),
        observation(loinc("8867-4", "Heart rate"), '<value xsi:type="PQ" nullFlavor="UNK"/>'),
    )
    answer, kept = take(summary(section("8716-3", "Vital signs", vitals)))
    found = [(row["metric_type"], row["value"], row["unit"], row["timestamp"]) for row in kept("wearable_records")]
    assert found == [
        ("Blood Pressure Systolic", 128, "mmHg", "2026-01-05 14:30:00"),
        ("Blood Pressure Diastolic", 82, "mmHg", "2026-01-05 14:30:00"),
        ("Heart Rate", 70, "bpm", "2026-01-05"),
    ]
    assert answer["skipped"] == ["1 measurement(s) with no number."]


@pytest.mark.parametrize(
    ("status", "end", "expected"),
    [("active", "", "Active"), ("active", "20250601", "Completed"), ("completed", "", "Unknown"), ("aborted", "", "Stopped"), ("suspended", "", "Paused")],
)
def test_a_medicine_is_active_only_when_the_source_says_so(take, status, end, expected):
    told = '<text><reference value="#sig"/></text>'
    content = summary(
        section("10160-0", "Medications", medicine("Lisinopril 10 MG", status, end=end, extra=told), text='<td ID="sig">1 tablet every morning</td>')
    )
    [found] = take(content)[1]("medications")
    assert (found["name"], found["dose"], found["start_date"], found["status"]) == ("Lisinopril 10 MG", "1 tablet every morning", "2025-02-10", expected)


def test_what_the_source_denies_or_takes_back_is_reported_and_never_saved(home, take):
    before = db.export_all_tables(db_path=home[3])
    answer, _ = take(
        summary(
            section("48765-2", "Allergies", allergy('<code nullFlavor="NA"/>', negated="true")),
            section("11450-4", "Problems", problem("Asthma", negated="true")),
            section("10160-0", "Medications", medicine("Warfarin", negated="true")),
            section("11369-6", "Immunizations", medicine("Influenza", "completed", negated="true")),
            labs(observation(loinc("x", "Sodium"), number("140", "mmol/L"), status="aborted")),
            section("29762-2", "Social history", observation(loinc("x", "Smoking"), number("1", "1"))),
        )
    )
    assert db.export_all_tables(db_path=home[3]) == before
    assert sorted(answer["skipped"]) == [
        "1 allergy entries that say there is no allergy.",
        "1 lab result(s) the source stopped early.",
        "1 medicine(s) the source says are not taken.",
        "1 problem(s) the source says are not there.",
        "1 section this app does not keep: Social history.",
        "1 vaccine(s) the source says were not given.",
    ]


def test_problems_vaccines_procedures_and_visits_are_kept(take):
    done = f'<procedure>{loinc("x", "Colonoscopy")}<statusCode code="completed"/><effectiveTime value="20230704"/></procedure>'
    given = medicine("Influenza vaccine", "completed").replace(
        '<effectiveTime xsi:type="IVL_TS">', f'<effectiveTime value="{DAY}"/><effectiveTime xsi:type="IVL_TS">'
    )
    seen = (
        f'<encounter>{loinc("99213", "Office visit")}<effectiveTime><low value="20251201"/></effectiveTime><performer><assignedEntity><assignedPerson><name><given>Ana</given> '
        '<family>Ruiz</family></name></assignedPerson></assignedEntity></performer><participant typeCode="LOC"><participantRole><playingEntity><name>Main Clinic</name>'
        "</playingEntity></participantRole></participant></encounter>"
    )
    _, kept = take(
        summary(
            section("11450-4", "Problems", problem("Hypertension"), problem("Migraine", onset="2019")),
            section("11369-6", "Immunizations", given),
            section("47519-4", "Procedures", done),
            section("46240-8", "Encounters", seen),
        )
    )
    assert [(row["condition_name"], row["noted_date"]) for row in kept("conditions")] == [("Hypertension", "2024-03-01"), ("Migraine", None)]
    assert [(row["title"], row["entry_date"], row["note"]) for row in kept("health_entries")] == [
        ("Vaccine: Influenza vaccine", "2026-01-05", "Lot L7."),
        ("Procedure: Colonoscopy", "2023-07-04", None),
    ]
    [visit] = kept("appointments")
    assert (visit["title"], visit["provider"], visit["location"], visit["status"]) == ("Office visit", "Ana Ruiz", "Main Clinic", "Completed")


def test_importing_again_or_twice_in_one_zip_adds_nothing_and_touches_nobody_else(home, take):
    _, _, bob, db_path = home
    bobs = {table: rows(bob, table, db_path) for table in db.TABLES[1:]}
    one = summary(labs(observation(loinc("2823-3", "Potassium"), number("4.1", "mmol/L"))))
    answer, kept = take(zipped(DOC1_XML=one, IHE__DOC2_XML=one, readme_json="{}", page_html="<p>"))
    assert (answer["added"], answer["already_there"]) == (1, 1)
    assert answer["skipped"] == ["1 file(s) in the zip that are not health records."]
    assert take(one)[0]["added"] == 0
    assert len(kept("lab_results")) == 1
    assert {table: rows(bob, table, db_path) for table in db.TABLES[1:]} == bobs


def fhir_lab(**about):
    lab = {"resourceType": "Observation", "id": "1", "status": "final", "category": [{"coding": [{"code": "laboratory"}]}], "effectiveDateTime": "2026-01-05"}
    return lab | {"code": coded("Troponin", "10839-9"), "valueQuantity": {"value": 0.01, "comparator": "<", "unit": "ng/mL"}} | about


def test_a_fhir_file_from_a_hospital_brings_every_kind_of_record(take):
    def vital(code, name, **about):
        return {
            "resourceType": "Observation",
            "category": [{"coding": [{"code": "vital-signs"}]}],
            "code": coded(name, code),
            "effectiveDateTime": "2026-01-05T14:30:00Z",
        } | about

    pair = [{"code": coded("", code), "valueQuantity": {"value": value, "unit": "mm[Hg]"}} for code, value in (("8480-6", 128), ("8462-4", 82))]
    answer, kept = take(
        bundle(
            fhir_lab(),
            fhir_lab(id="2", code=coded("COVID-19"), valueQuantity=None, valueCodeableConcept={"text": "Not detected"}),
            vital("85354-9", "Blood pressure", component=pair),
            vital("8310-5", "Body temperature", valueQuantity={"value": 39.4, "unit": "Cel"}),
            {"resourceType": "Medication", "id": "m1", "code": {"text": "Metformin 500 mg"}},
            {
                "resourceType": "MedicationRequest",
                "status": "active",
                "intent": "order",
                "authoredOn": "2025-02-10",
                "medicationReference": {"reference": "Medication/m1"},
                "dosageInstruction": [{"text": "Twice a day"}],
            },
            {"resourceType": "MedicationRequest", "status": "active", "intent": "plan", "medicationCodeableConcept": {"text": "Insulin"}},
            {
                "resourceType": "Immunization",
                "status": "completed",
                "vaccineCode": {"text": "Influenza"},
                "occurrenceDateTime": "2025-10-01",
                "patient": {"reference": "Patient/p"},
            },
            {"resourceType": "Immunization", "status": "not-done", "vaccineCode": {"text": "Tetanus"}, "occurrenceDateTime": "2025-10-01"},
            {"resourceType": "Procedure", "status": "completed", "code": {"text": "Appendectomy"}, "performedPeriod": {"start": "2010-02-03T10:00:00Z"}},
            {
                "resourceType": "DiagnosticReport",
                "status": "final",
                "code": {"text": "Chest X-ray"},
                "effectiveDateTime": "2026-01-05",
                "conclusion": "No change.",
            },
            {"resourceType": "DiagnosticReport", "status": "final", "code": {"text": "Lipid panel"}, "effectiveDateTime": "2026-01-05"},
            {"resourceType": "Encounter", "status": "finished", "type": [{"text": "Office visit"}], "period": {"start": "2026-01-05T09:00:00Z"}},
        )
    )
    assert [(row["test_name"], row["result_value"], row["numeric_value"]) for row in kept("lab_results")] == [
        ("Troponin I", "<0.01", None),
        ("COVID-19", "Not detected", None),
    ]
    assert [(row["metric_type"], row["value"], row["unit"]) for row in kept("wearable_records")] == [
        ("Blood Pressure Systolic", 128, "mmHg"),
        ("Blood Pressure Diastolic", 82, "mmHg"),
        ("Temperature", 39.4, "°C"),
    ]
    assert [(row["name"], row["dose"], row["start_date"], row["status"]) for row in kept("medications")] == [
        ("Metformin 500 mg", "Twice a day", "2025-02-10", "Active")
    ]
    assert [(row["title"], row["entry_date"]) for row in kept("health_entries")] == [
        ("Vaccine: Influenza", "2025-10-01"),
        ("Procedure: Appendectomy", "2010-02-03"),
        ("Report: Chest X-ray", "2026-01-05"),
    ]
    assert [(row["title"], row["status"]) for row in kept("appointments")] == [("Office visit", "Completed")]
    assert sorted(answer["skipped"]) == [
        "1 DiagnosticReport (Lipid panel): This report has no written conclusion. Its results are read on their own.",
        "1 Immunization (Tetanus): The source says this was not done.",
        "1 MedicationRequest (Insulin): This medicine was only proposed.",
    ]


def card(content):
    squeezer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    packed = squeezer.compress(json.dumps(content).encode()) + squeezer.flush()
    middle = base64.urlsafe_b64encode(packed).decode().rstrip("=")
    return {"verifiableCredential": [f"e30.{middle}.c2ln"]}


def test_a_health_card_brings_its_vaccines(take):
    shot = {"resourceType": "Immunization", "status": "completed", "vaccineCode": {"coding": [{"display": "COVID-19"}]}, "occurrenceDateTime": "2025-10-01"}
    _, kept = take(card({"vc": {"credentialSubject": {"fhirBundle": bundle(shot)}}}))
    assert [row["title"] for row in kept("health_entries")] == ["Vaccine: COVID-19"]


LAB = labs(observation(loinc("x", "Sodium"), number("140", "mmol/L")))


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (summary(LAB, born="19900101"), "someone born on 1990-01-01"),
        (bundle(fhir_lab(), birthDate="1990-01-01"), "someone born on 1990-01-01"),
        (zipped(a_xml=summary(LAB), b_xml=summary(LAB, born="19900101")), "more than one patient"),
        (zipped(a_xml=summary(LAB, born=""), b_xml=summary(LAB, born="", name=("Bob", "Example"))), "more than one patient"),
        ({"resourceType": "Bundle", "entry": [{"resource": patient()}, {"resource": patient(id="q")}]}, "more than one patient"),
        (zipped(a_xml=summary(LAB), b_xml=summary(LAB, born="", name=("Bob", "Example"))), "more than one patient"),
        (zipped(a_xml=summary(LAB), b_xml=summary(LAB, name=("Bob", "Example"))), "more than one patient"),
        (zipped(a_json=json.dumps(bundle()), b_json=json.dumps(fhir_lab(subject={"reference": "Patient/bob"}))), "more than one patient"),
        (summary(LAB, born="", name=("Bob", "Example")), "This file is for Bob Example, and this profile is Alice"),
        (summary(LAB, header='<!DOCTYPE x [<!ENTITY a "b">]>'), "its own XML rules"),
        (summary("<a>" * 300 + "</a>" * 300), "nested far deeper"),
        (summary(LAB)[:-40], "damaged or incomplete"),
        (b"<HealthData></HealthData>", "Apple Health box"),
        (zipped(apple__health__export_xml="<HealthData/>").replace(b"apple/health/", b"apple_health_"), "not a health record"),
        (b"<html></html>", "not a health record"),
        (b"name,value\nx,1", "not a health record"),
        (b"", "not a health record"),
        (b"[]", "not a health record"),
        (zipped(a_txt="x"), "not a health record"),
        (zipped(a_xml=summary(LAB))[:80], "damaged or incomplete"),
    ],
    ids=[
        "born",
        "fhir born",
        "two births",
        "two names",
        "two patients",
        "unborn",
        "twins",
        "someone else's result",
        "another name",
        "entity",
        "deep",
        "cut",
        "apple",
        "apple zip",
        "html",
        "csv",
        "empty",
        "list",
        "no record",
        "torn zip",
    ],
)
def test_the_wrong_persons_file_or_a_broken_one_changes_nothing(home, take, content, reason):
    client, alice, _, db_path = home
    assert take
    before = db.export_all_tables(db_path=db_path)
    written = json.dumps(content).encode() if isinstance(content, dict) else content
    answer = client.post(f"/api/people/{alice}/import/health-record", content=written)
    assert answer.status_code == 422, answer.text
    assert reason in answer.json()["detail"]
    assert db.export_all_tables(db_path=db_path) == before


def test_a_card_or_zip_that_unpacks_too_far_is_refused(take, monkeypatch):
    monkeypatch.setattr(hospital_records, "MOST_CARD_BYTES", 50)
    with pytest.raises(ValueError, match="more than a card should"):
        take(card({"vc": {"credentialSubject": {"fhirBundle": bundle()}}}))
    monkeypatch.setattr(incoming, "MOST_ENTRIES", 0)
    with pytest.raises(ValueError, match="unpacks to far more"):
        take(zipped(a_xml="<a/>"))


def test_a_locked_profile_takes_no_records(home, take):
    client, alice, bob, db_path = home
    assert take
    client.put(f"/api/people/{bob}/password", json={"password": "secret-words"})
    client.post(f"/api/people/{bob}/lock")
    assert client.post(f"/api/people/{bob}/import/health-record", content=summary(LAB, born="")).status_code == 423
    assert rows(bob, "lab_results", db_path) == rows(alice, "lab_results", db_path) == []


def test_words_in_separate_cells_never_run_together(take):
    told = '<text><reference value="#sig"/></text>'
    sheet = '<table><tr ID="sig"><td>Take 1</td><td>0.5 mg tablet</td></tr></table>'
    _, kept = take(summary(section("10160-0", "Medications", medicine("Prednisone", extra=told), text=sheet)))
    assert [row["dose"] for row in kept("medications")] == ["Take 1 0.5 mg tablet"]


def test_the_worst_reaction_is_never_understated(home, take):
    def reaction(name, severity):
        nested = f'<entryRelationship><observation>{loinc("SEV", "")}<value xsi:type="CD" displayName="{severity}"/></observation></entryRelationship>'
        return f'<entryRelationship typeCode="MFST"><observation><value xsi:type="CD" displayName="{name}"/>{nested}</observation></entryRelationship>'

    whole = allergy(loinc("1", "Latex"))
    start = whole.index('<entryRelationship typeCode="MFST">')
    both = whole[:start] + reaction("Rash", "Mild") + reaction("Anaphylaxis", "Life threatening severity") + "</observation></entryRelationship></act>"
    take(summary(section("48765-2", "Allergies", both)))
    _, kept = take(
        bundle(
            {
                "resourceType": "AllergyIntolerance",
                "code": {"text": "Peanut"},
                "patient": {"reference": "Patient/p"},
                "reaction": [{"manifestation": [{"text": "Rash"}], "severity": "mild"}, {"manifestation": [{"text": "Anaphylaxis"}], "severity": "severe"}],
            }
        )
    )
    assert [(row["reaction"], row["severity"]) for row in kept("allergies")[-2:]] == [("Rash, Anaphylaxis", "Severe")] * 2


def test_vaccines_known_only_by_number_keep_apart(take):
    def shot(code):
        coding = [{"system": "http://hl7.org/fhir/sid/cvx", "code": code}]
        return {"resourceType": "Immunization", "status": "completed", "vaccineCode": {"coding": coding}, "occurrenceDateTime": "2025-10-01"}

    answer, kept = take(card({"vc": {"credentialSubject": {"fhirBundle": bundle(shot("208"), shot("150"), shot("9999"))}}}))
    assert [row["title"] for row in kept("health_entries")] == ["Vaccine: COVID-19 (Pfizer)", "Vaccine: Flu", "Vaccine: name not given"]
    assert "source code 9999" in kept("health_entries")[-1]["note"]
    assert answer["already_there"] == 0


def test_a_patient_named_by_address_and_by_id_is_one_patient(take):
    whole = bundle(fhir_lab(subject={"reference": "urn:uuid:11"}))
    whole["entry"][0]["fullUrl"] = "urn:uuid:11"
    assert take(whole)[0]["added"] == 1


def test_a_medicine_with_only_a_year_is_kept_with_the_year_in_words(take):
    _, kept = take(summary(section("10160-0", "Medications", medicine("Warfarin", start="2019"))))
    [found] = kept("medications")
    assert (found["start_date"], found["status"], found["notes"]) == (None, "Active", "The source gives the start only as 2019.")


def test_nothing_is_lost_without_being_named(take):
    wrapped = f"<act><entryRelationship>{medicine('Warfarin')}</entryRelationship></act>"
    answer, _ = take(
        summary(
            section("48765-2", "Allergies", text="Penicillin"),
            section("10160-0", "Medications", wrapped),
            section("11369-6", "Immunizations", medicine("Tetanus", "completed", start="2019")),
            labs(observation(loinc("x", "Ferritin"), "")),
        )
    )
    assert sorted(answer["skipped"]) == [
        "1 entry this app could not read under Medications.",
        "1 lab result not saved (Ferritin): The source gives no result that can be read.",
        "1 section written only as text, which this app cannot sort into records: Allergies.",
        "1 vaccine not saved (Vaccine: Tetanus): Entry date must be a valid YYYY-MM-DD date.",
    ]


@pytest.mark.parametrize(
    ("value", "written"),
    [
        ('<value xsi:type="RTO_PQ_PQ"><numerator value="1"/><denominator value="640"/></value>', "1:640"),
        ('<value xsi:type="CD" code="10828004"/>', "10828004"),
        ('<value xsi:type="ED"><reference value="#r1"/></value>', "Growth of E. coli"),
        ('<value xsi:type="CD" nullFlavor="OTH"><originalText>Positive</originalText></value>', "Positive"),
        ('<value xsi:type="IVL_INT"><high value="5" inclusive="false"/></value>', "<5"),
    ],
)
def test_unusual_kinds_of_result_are_still_read(take, value, written):
    _, kept = take(summary(labs(observation(loinc("x", "Assay"), value), text='<content ID="r1">Growth of E. coli</content>')))
    assert [(lab["result_value"], lab["numeric_value"]) for lab in kept("lab_results")] == [(written, None)]


@pytest.mark.parametrize(
    ("mark", "flag"),
    [
        ('code="POS"', "POS"),
        ('code="DET" displayName="Detected"', "Detected"),
        ('code="HH"', "Critical"),
        ('code="NEG"', "NEG"),
        ('code="ND" displayName="Not detected"', "Not detected"),
    ],
)
def test_a_flag_keeps_the_sources_word(take, mark, flag):
    made = observation(loinc("x", "Culture"), number("1", "1")).replace("</observation>", f"<interpretationCode {mark}/></observation>")
    assert [lab["flag"] for lab in take(summary(labs(made)))[1]("lab_results")] == [flag]
    assert is_source_flagged(flag) is (flag not in {"NEG", "Not detected"})


def test_a_problem_that_ended_says_when_and_its_rank_is_no_problem(take):
    ended = problem("Pneumonia", onset="").replace('<low value=""/>', '<low nullFlavor="UNK"/><high value="20100201"/>')
    rank = '<entryRelationship typeCode="REFR"><observation><value xsi:type="CD" displayName="High priority"/></observation></entryRelationship>'
    _, kept = take(summary(section("11450-4", "Problems", ended.replace("</act>", f"{rank}</act>"))))
    assert [(row["condition_name"], row["noted_date"], row["notes"]) for row in kept("conditions")] == [
        ("Pneumonia", None, "The source gives an end date of 2010-02-01.")
    ]


def test_parts_of_one_fhir_test_and_odd_ids_are_read(take):
    parts = [
        {"code": {"text": "Hemoglobin"}, "valueQuantity": {"value": 6.1, "unit": "g/dL"}, "interpretation": [{"coding": [{"code": "LL"}]}]},
        {"code": {"text": "Platelets"}},
    ]
    pressure = [{"code": coded("", code), "valueQuantity": {"value": value, "unit": "mm[Hg]"}} for code, value in (("8480-6", 190), ("8462-4", 125))]
    answer, kept = take(
        bundle(
            fhir_lab(code={"text": "Blood count"}, valueQuantity=None, component=parts),
            {"resourceType": "Observation", "id": "eLaBq7", "code": coded("BP", "85354-9"), "effectiveDateTime": "2026-01-05T10:00:00Z", "component": pressure},
        )
    )
    assert [(lab["test_name"], lab["numeric_value"], lab["flag"]) for lab in kept("lab_results")] == [("Hemoglobin", 6.1, "Critical")]
    assert [row["value"] for row in kept("wearable_records")] == [190, 125]
    assert answer["skipped"] == ["1 Observation (Blood count): The source gives no result that can be read."]


def test_no_known_allergy_is_not_an_allergy(take):
    answer, _ = take(bundle({"resourceType": "AllergyIntolerance", "code": {"text": "No known allergies"}, "patient": {"reference": "Patient/p"}}))
    assert answer["skipped"] == ["1 AllergyIntolerance (No known allergies): The source says there is no known allergy."]


def test_one_prescription_on_its_own_is_read_and_a_warning_not_to_take_it_is_not(take):
    asked = {
        "resourceType": "MedicationRequest",
        "status": "active",
        "intent": "order",
        "medicationReference": {"reference": "Medication/9", "display": "Lisinopril 10 mg"},
    }
    assert take(asked | {"doNotPerform": True})[0]["added"] == 0
    assert [row["name"] for row in take(asked)[1]("medications")] == ["Lisinopril 10 mg"]


def test_the_same_reading_in_two_formats_is_one_and_different_ones_are_not(take):
    def pulse(value, when):
        return observation(loinc("8867-4", "Heart rate"), number(value, "/min"), when=when)

    readings = section("8716-3", "Vital signs", panel(pulse("60", "20260105"), pulse("131", "20260105"), pulse("72", "202601051430-0500")))
    potassium = labs(observation(loinc("2823-3", "Potassium"), number("4.10", "mmol/L")))
    same = {
        "resourceType": "Observation",
        "category": [{"coding": [{"code": "vital-signs"}]}],
        "code": coded("HR", "8867-4"),
        "effectiveDateTime": "2026-01-05T19:30:00Z",
    }
    take(summary(readings, potassium))
    answer, kept = take(
        bundle(same | {"valueQuantity": {"value": 72, "unit": "/min"}}, fhir_lab(code=coded("K", "2823-3"), valueQuantity={"value": 4.1, "unit": "mmol/L"}))
    )
    assert (answer["added"], answer["already_there"]) == (0, 2)
    assert [row["value"] for row in kept("wearable_records")] == [60, 131, 72]


def test_what_is_only_planned_or_canceled_is_not_saved_as_done(take):
    planned = medicine("Flu", "active").replace("<substanceAdministration ", '<substanceAdministration moodCode="INT" ')
    visit = f'<encounter moodCode="INT">{loinc("1", "Visit")}<effectiveTime value="20270601"/></encounter>'
    dropped = f'<encounter>{loinc("1", "Visit")}<statusCode code="cancelled"/><effectiveTime value="{DAY}"/></encounter>'
    answer, kept = take(summary(section("11369-6", "Immunizations", planned), section("46240-8", "Encounters", visit, dropped)))
    assert answer["added"] == 0 and kept("appointments") == []
    assert sorted(answer["skipped"]) == ["1 vaccine(s) the source says were not given.", "2 visit(s) planned or canceled."]


def test_different_tests_never_share_one_line(take):
    made = [
        observation(loinc(code, name), number(value, "x")) for code, name, value in (("62292-8", "25-OH vitamin D", "32"), ("1989-3", "25-OH vitamin D3", "18"))
    ]
    assert [lab["test_name"] for lab in take(summary(labs(*made)))[1]("lab_results")] == ["Vitamin D", "25-OH vitamin D3"]


def test_replacing_everything_never_empties_a_kind_of_record(home):
    _, alice, _, db_path = home
    services.create_item("health_entries", alice, {"title": "Headache", "entry_date": "2026-01-01"}, db_path=db_path)
    before = db.export_all_tables(db_path=db_path)
    for swap in (
        {"resourceType": "DiagnosticReport", "status": "final", "code": {"text": "Panel"}},
        {
            "resourceType": "Procedure",
            "status": "completed",
            "code": {"text": "X"},
            "performedDateTime": "2020-01-01",
            "subject": {"reference": "Patient/none"},
        },
    ):
        whole = json.loads(fhir.export_bundle(db_path=db_path))
        whole["entry"] = [item for item in whole["entry"] if item["resource"].get("code", {}).get("text") != "Headache"] + [{"resource": swap}]
        with pytest.raises(ValueError):
            fhir.import_bundle(json.dumps(whole), clear_existing=True, db_path=db_path)
        assert db.export_all_tables(db_path=db_path) == before


@pytest.mark.parametrize(
    ("value", "written", "unit"),
    [
        ({"valueRatio": {"numerator": {"value": 1}, "denominator": {"value": 320}}}, "1:320", None),
        ({"valueRange": {"low": {"value": 2, "unit": "/HPF"}, "high": {"value": 5, "unit": "/HPF"}}}, "2 to 5", "/HPF"),
        ({"valueRange": {"low": {"value": 0, "unit": "/HPF"}, "high": {"value": 5, "unit": "/HPF"}}}, "0 to 5", "/HPF"),
        ({"valueRange": {"high": {"value": 5, "unit": "/HPF"}}}, "<=5", "/HPF"),
        ({"valueRange": {"low": {"value": 60, "unit": "mL/min"}}}, ">=60", "mL/min"),
        ({"valueQuantity": {"value": 90, "comparator": ">=", "unit": "mL/min"}}, ">=90", "mL/min"),
        ({"valueString": "Trace"}, "Trace", None),
        ({"valueCodeableConcept": {"coding": [{"code": "10828004"}]}}, "10828004", None),
    ],
)
def test_a_fhir_result_that_is_not_one_number_keeps_its_signs_and_both_ends(take, value, written, unit):
    _, kept = take(bundle(fhir_lab(code={"text": "Assay"}, valueQuantity=None) | value))
    assert [(lab["result_value"], lab["numeric_value"], lab["unit"]) for lab in kept("lab_results")] == [(written, None, unit)]


@pytest.mark.parametrize("value", [{"valueRatio": {"numerator": {"value": 1}}}, {"valueRatio": {"denominator": {"value": 320}}}, {"valueRange": {"low": {}}}])
def test_half_a_fhir_result_is_listed_and_not_saved(take, value):
    answer, kept = take(bundle(fhir_lab(code={"text": "Titer"}, valueQuantity=None) | value))
    assert kept("lab_results") == []
    assert answer["skipped"] == ["1 Observation (Titer): The source gives no result that can be read."]


def test_a_range_with_neither_end_given_is_listed_and_not_saved(take):
    empty = '<value xsi:type="IVL_PQ"><low nullFlavor="UNK"/></value>'
    answer, kept = take(summary(labs(observation(loinc("x", "Ferritin"), empty))))
    assert kept("lab_results") == []
    assert answer["skipped"] == ["1 lab result not saved (Ferritin): The source gives no result that can be read."]


@pytest.mark.parametrize(
    "about",
    [
        {"category": [{"text": "Laboratory"}], "code": {"text": "Potassium"}},
        {"category": [{"coding": [{"code": "laboratory"}]}], "code": {"text": "Potassium"}},
        {"category": [], "code": coded("Potassium", "2823-3")},
    ],
    ids=["said in words", "said in a code", "known by its test code"],
)
def test_a_lab_result_is_known_however_the_hospital_marks_it(take, about):
    _, kept = take(bundle(fhir_lab(valueQuantity={"value": 4.1, "unit": "mmol/L"}) | about))
    assert [(lab["test_name"], lab["numeric_value"], lab["unit"]) for lab in kept("lab_results")] == [("Potassium", 4.1, "mmol/L")]
    assert kept("health_entries") == []


def test_what_a_hospital_noted_about_someone_keeps_its_number_unit_or_words(take):
    def noted(name, **about):
        return {"resourceType": "Observation", "code": {"text": name}, "effectiveDateTime": "2026-01-05"} | about

    _, kept = take(
        bundle(
            noted("Head circumference", valueQuantity={"value": 52, "unit": "cm"}),
            noted("Pain score", valueQuantity={"value": 4}),
            noted("Smoking status", valueCodeableConcept={"coding": [{"code": "266919005", "display": "Never smoked"}]}, note=[{"text": "Asked at check-in."}]),
            noted("Gait", note=[{"text": "Walks with a cane."}]),
        )
    )
    assert [(row["title"], row["note"]) for row in kept("health_entries")] == [
        ("Head circumference", "52 cm"),
        ("Pain score", "4"),
        ("Smoking status", "Never smoked"),
        ("Gait", "Walks with a cane."),
    ]


def test_an_allergy_or_problem_that_is_over_says_so(take):
    def allergic(allergen, status, **about):
        named = {"resourceType": "AllergyIntolerance", "code": {"text": allergen}, "patient": {"reference": "Patient/p"}}
        return named | {"clinicalStatus": {"coding": [{"code": status}]}} | about

    _, kept = take(
        bundle(
            allergic("Amoxicillin", "resolved", note=[{"text": "Passed a test dose."}]),
            allergic("Latex", "inactive"),
            allergic("Peanut", "active", reaction=[{"manifestation": [{"coding": [{"code": "39579001", "display": "Anaphylaxis"}]}], "severity": "severe"}]),
            {"resourceType": "Condition", "code": {"text": "Gout"}, "abatementDateTime": "2021-06-01T10:00:00Z"},
            {"resourceType": "Condition", "code": {"text": "Pneumonia"}, "abatementPeriod": {"end": "2019-03-04"}},
            {"resourceType": "Condition", "code": {"text": "Asthma"}, "recordedDate": "2018-02-03"},
        )
    )
    assert [(row["allergen"], row["notes"]) for row in kept("allergies")[-3:]] == [
        ("Amoxicillin", "Passed a test dose. The source lists this as resolved."),
        ("Latex", "The source lists this as inactive."),
        ("Peanut", None),
    ]
    assert (kept("allergies")[-1]["reaction"], kept("allergies")[-1]["severity"]) == ("Anaphylaxis", "Severe")
    assert [(row["condition_name"], row["noted_date"], row["notes"]) for row in kept("conditions")] == [
        ("Gout", None, "The source gives an end date of 2021-06-01."),
        ("Pneumonia", None, "The source gives an end date of 2019-03-04."),
        ("Asthma", "2018-02-03", None),
    ]


def test_a_fhir_visit_keeps_why_where_and_whom(take):
    _, kept = take(
        bundle(
            {
                "resourceType": "Encounter",
                "status": "finished",
                "reasonCode": [{"text": "Chest pain"}],
                "period": {"start": "2026-01-05T09:00:00Z"},
                "participant": [{"individual": {"reference": "Practitioner/3"}}, {"actor": {"display": "Dr. Ana Ruiz"}}],
                "location": [{"location": {"reference": "Location/4"}}, {"location": {"display": "Main Clinic"}}],
            },
            {
                "resourceType": "Encounter",
                "status": "planned",
                "actualPeriod": {"start": "2026-02-05"},
                "participant": [{"individual": {"display": "Dr. Sam Field"}}],
            },
            {"resourceType": "Encounter", "status": "cancelled", "type": [{"text": "Eye exam"}], "period": {"start": "2026-02-06"}},
        )
    )
    assert [(row["title"], row["appointment_date"], row["provider"], row["location"], row["status"]) for row in kept("appointments")] == [
        ("Chest pain", "2026-01-05", "Dr. Ana Ruiz", "Main Clinic", "Completed"),
        ("Visit", "2026-02-05", "Dr. Sam Field", None, "Scheduled"),
        ("Eye exam", "2026-02-06", None, None, "Canceled"),
    ]


def test_a_kind_of_record_the_app_does_not_keep_is_listed_and_the_rest_is_saved(take):
    answer, kept = take(bundle({"resourceType": "CarePlan", "status": "active", "code": {"text": "Diabetes plan"}}, fhir_lab()))
    assert answer["skipped"] == ["1 CarePlan (Diabetes plan): Unsupported FHIR resource."]
    assert len(kept("lab_results")) == 1


def test_a_procedure_that_was_not_done_is_listed_and_not_saved(take):
    def done(name, *, kind="procedure", about="", status="completed"):
        return f'<{kind} {about}>{loinc("x", name)}<statusCode code="{status}"/><effectiveTime value="{DAY}"/></{kind}>'

    answer, kept = take(
        summary(
            section(
                "47519-4",
                "Procedures",
                done("Colonoscopy"),
                done("Wound care", kind="act"),
                done("Heart tracing", kind="observation"),
                done("Hip replacement", about='negationInd="true"'),
                done("Cataract surgery", about='moodCode="INT"'),
                done("Biopsy", status="aborted"),
            )
        )
    )
    assert [row["title"] for row in kept("health_entries")] == ["Procedure: Colonoscopy", "Procedure: Wound care", "Procedure: Heart tracing"]
    assert answer["skipped"] == ["3 procedure(s) not finished."]


def test_a_medicine_keeps_its_amount_and_dates_wherever_the_file_puts_them(take):
    def given(name, times, dose):
        return (
            f'<substanceAdministration><statusCode code="active"/>{times}<doseQuantity {dose}/><consumable><manufacturedProduct><manufacturedMaterial>'
            f"{loinc('1', name)}</manufacturedMaterial></manufacturedProduct></consumable></substanceAdministration>"
        )

    often = '<effectiveTime xsi:type="PIVL_TS"><period value="12" unit="h"/></effectiveTime>'
    both = f'{often}<effectiveTime xsi:type="IVL_TS"><low value="20200110"/><high value="20200120"/></effectiveTime>'
    only_end = f'{often}<effectiveTime xsi:type="IVL_TS"><high value="20200120"/></effectiveTime>'
    only_start = f'{often}<effectiveTime xsi:type="IVL_TS"><low value="20200110"/></effectiveTime>'
    _, kept = take(
        summary(
            section(
                "10160-0",
                "Medications",
                given("Amoxicillin", both, 'value="500" unit="mg"'),
                given("Codeine", only_end, 'value="15" unit="mg"'),
                given("Metformin", only_start, 'value="2"'),
            )
        )
    )
    assert [(row["name"], row["dose"], row["start_date"], row["end_date"], row["status"]) for row in kept("medications")] == [
        ("Amoxicillin", "500 mg", "2020-01-10", "2020-01-20", "Completed"),
        ("Codeine", "15 mg", None, "2020-01-20", "Completed"),
        ("Metformin", "2", "2020-01-10", None, "Active"),
    ]


def test_a_reaction_is_kept_in_the_words_of_the_record(take):
    said = '<value xsi:type="CD" displayName="Angioedema"><originalText>Throat swelled shut</originalText></value>'
    whole = allergy(loinc("1", "Shellfish")).replace('<value xsi:type="CD" displayName="Hives"/>', said)
    _, kept = take(summary(section("48765-2", "Allergies", whole)))
    assert [(row["allergen"], row["reaction"]) for row in kept("allergies")[-1:]] == [("Shellfish", "Throat swelled shut")]


def test_breaths_are_not_called_heartbeats_and_equal_readings_at_two_times_are_both_kept(take):
    def measured(code, name, value, when, unit="/min"):
        return observation(loinc(code, name), number(value, unit), when=when)

    again = panel(
        measured("9279-1", "Breathing", "16", "20260105080000"),
        measured("8867-4", "Heart rate", "72", "20260105080000"),
        measured("8867-4", "Heart rate", "72", "20260105200000"),
        measured("8310-5", "Temperature", "36.8", "20260105200000", "Cel"),
    )
    answer, kept = take(summary(section("8716-3", "Vital signs", again)))
    assert [(row["metric_type"], row["value"], row["unit"], row["timestamp"]) for row in kept("wearable_records")] == [
        ("Breathing Rate", 16, "breaths a minute", "2026-01-05 08:00:00"),
        ("Heart Rate", 72, "bpm", "2026-01-05 08:00:00"),
        ("Heart Rate", 72, "bpm", "2026-01-05 20:00:00"),
        ("Temperature", 36.8, "°C", "2026-01-05 20:00:00"),
    ]
    assert (answer["added"], answer["already_there"]) == (4, 0)


def test_a_name_written_in_one_piece_still_says_whose_file_it_is(take):
    parts = "<name><given>Alice</given><family>Example</family></name>"
    whole = summary(LAB, born="").decode()
    with pytest.raises(ValueError, match="This file is for Bob Example, and this profile is Alice"):
        take(whole.replace(parts, "<name>Bob Example</name>").encode())
    answer, _ = take(whole.replace(parts, "<name><prefix>Dr.</prefix><family>Example</family><given>Alice</given><suffix>III</suffix></name>").encode())
    assert (answer["patient"], answer["added"]) == ("Alice Example", 1)


def test_a_middle_name_on_either_side_does_not_make_someone_else(home, take):
    _, alice, _, db_path = home
    assert take(summary(LAB, born="", name=("Alice", "Marie Example")))[0]["added"] == 1
    services.update_person(alice, {"name": "Alice Marie Example"}, db_path=db_path)
    assert take(summary(LAB, born=""))[0]["already_there"] == 1


def test_a_file_with_only_a_name_or_only_a_birth_date_still_counts_as_theirs(take):
    def one(test, **about):
        return summary(labs(observation(loinc("x", test), number("5", "x"))), **about)

    answer, kept = take(
        zipped(a_xml=one("Ferritin"), b_xml=one("Zinc", born=""), c_xml=one("Copper", name=("", "")), d_json=json.dumps(fhir_lab(code={"text": "Iron"})))
    )
    assert sorted(lab["test_name"] for lab in kept("lab_results")) == ["Copper", "Ferritin", "Zinc"]
    assert answer["skipped"] == ["1 file(s) in the zip that do not say whose records they hold."]


def test_a_file_in_a_zip_that_is_too_large_is_counted_and_the_rest_is_read(take, monkeypatch):
    small, large = summary(LAB), summary(labs(observation(loinc("x", "Ferritin"), number("5", "ng/mL")))) + b" " * 2000
    monkeypatch.setattr(incoming, "MOST_RECORD_BYTES", len(small))
    answer, kept = take(zipped(a_xml=small, b_xml=large))
    assert [lab["test_name"] for lab in kept("lab_results")] == ["Sodium"]
    assert answer["skipped"] == ["1 file(s) in the zip too large to read."]


def test_an_apple_export_is_sent_to_its_own_box_and_nothing_in_it_is_saved(home, take):
    before = db.export_all_tables(db_path=home[3])
    inside = {"apple_health_export/clinical-records/lab.json": json.dumps(fhir_lab()), "apple_health_export/export.xml": "<HealthData/>"}
    target = BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for path, content in inside.items():
            archive.writestr(path, content)
    with pytest.raises(ValueError, match="Use the Apple Health box"):
        take(target.getvalue())
    assert db.export_all_tables(db_path=home[3]) == before


def test_a_file_larger_than_the_limit_is_refused_before_it_is_read(home, take, monkeypatch):
    client, alice, _, db_path = home
    content = summary(LAB)
    monkeypatch.setattr(transfer, "MAX_FILE_BYTES", len(content) - 1)
    refused = client.post(f"/api/people/{alice}/import/health-record", content=content)
    assert (refused.status_code, refused.json()["detail"]) == (413, "This file is larger than 100 MB")
    assert rows(alice, "lab_results", db_path) == []
    monkeypatch.setattr(transfer, "MAX_FILE_BYTES", len(content))
    assert client.post(f"/api/people/{alice}/import/health-record", content=content).json()["added"] == 1


def test_a_name_is_found_wherever_the_summary_keeps_it(take):
    said, also = "<originalText>{}</originalText>", '<translation code="9" displayName="{}"/>'
    code = '<code nullFlavor="OTH">{}</code>'
    no_code = medicine("x").replace(loinc("1", "x"), "<name>Aspirin 81 MG</name>")
    entries = [medicine("x").replace(loinc("1", "x"), code.format(told)) for told in (said.format("Fish oil"), also.format("Warfarin 5 MG"))]
    _, kept = take(
        summary(
            labs(
                observation(code.format(also.format("Ferritin")), number("50", "ng/mL")),
                observation(loinc("x", "ZN SERPL", said.format("Zinc")), number("80", "ug/dL")),
            ),
            section("10160-0", "Medications", *entries, no_code),
            section("48765-2", "Allergies", allergy(loinc("1", "Sulfonamide", said.format("Sulfa drugs"))), allergy("<name>Bee venom</name>")),
        )
    )
    assert [lab["test_name"] for lab in kept("lab_results")] == ["Ferritin", "Zinc"]
    assert [row["name"] for row in kept("medications")] == ["Fish oil", "Warfarin 5 MG", "Aspirin 81 MG"]
    assert [row["allergen"] for row in kept("allergies")[-2:]] == ["Sulfa drugs", "Bee venom"]


def test_a_result_or_reading_taken_over_a_span_keeps_the_day_it_began(take):
    span_of = {"effectiveDateTime": None, "effectivePeriod": {"start": "2026-01-05T22:00:00-05:00", "end": "2026-01-06T06:00:00-05:00"}}
    pulse = {"resourceType": "Observation", "code": coded("HR", "8867-4"), "valueQuantity": {"value": 58, "unit": "/min"}}
    _, kept = take(bundle(fhir_lab(**span_of), pulse | span_of))
    assert [lab["lab_date"] for lab in kept("lab_results")] == ["2026-01-05"]
    assert [(row["value"], row["timestamp"]) for row in kept("wearable_records")] == [(58, "2026-01-05T22:00:00-05:00")]


@pytest.mark.parametrize(
    ("mark", "flag"),
    [({"text": "H"}, "High"), ({"coding": [{"code": "LL"}], "text": "Very low"}, "Critical"), ({"text": "Reactive"}, "Reactive"), ({}, None)],
)
def test_a_fhir_flag_means_the_same_in_a_code_or_in_words(take, mark, flag):
    _, kept = take(bundle(fhir_lab(interpretation=[mark])))
    assert [lab["flag"] for lab in kept("lab_results")] == [flag]


def test_a_medicine_taken_back_or_only_ordered_is_listed_and_one_still_to_be_taken_is_kept(take):
    def mood(code, name):
        return medicine(name).replace("<substanceAdministration ", f'<substanceAdministration moodCode="{code}" ')

    given = [medicine("Warfarin", "nullified"), mood("RQO", "Insulin"), mood("PRP", "Codeine"), mood("PRMS", "Aspirin"), mood("INT", "Metformin")]
    answer, kept = take(summary(section("10160-0", "Medications", *given)))
    assert [(row["name"], row["status"]) for row in kept("medications")] == [("Metformin", "Active")]
    assert answer["skipped"] == ["4 medicine(s) the source says are not taken."]


def test_a_medicine_kept_apart_from_its_prescription_is_found_by_any_address(take):
    def asked(reference, **about):
        return {"resourceType": "MedicationRequest", "status": "active", "intent": "order", "medicationReference": {"reference": reference}} | about

    whole = bundle(
        asked("Medication/m1"),
        asked("https://hospital.example/r4/Medication/m2"),
        asked("urn:uuid:33"),
        asked("#inside", contained=[{"resourceType": "Medication", "id": "inside", "code": {"text": "Codeine"}}]),
        asked("Medication/missing"),
    )
    for name, code, address in (("Warfarin", "m1", None), ("Metformin", "m2", None), ("Aspirin", "m3", "urn:uuid:33")):
        whole["entry"].append({"fullUrl": address, "resource": {"resourceType": "Medication", "id": code, "code": {"text": name}}})
    whole["entry"].append({"resource": {"resourceType": "Medication", "id": "missing"}})
    answer, kept = take(whole)
    assert [row["name"] for row in kept("medications")] == ["Warfarin", "Metformin", "Aspirin", "Codeine"]
    assert answer["skipped"] == ["1 MedicationRequest: Medication name is required."]


def test_two_results_of_one_test_on_one_day_are_both_kept_when_they_differ(take):
    def grew(value):
        return observation(loinc("x", "Culture"), f'<value xsi:type="ST">{value}</value>')

    sugar = [observation(loinc("2345-7", "Glucose"), number(value, unit)) for value, unit in (("95", "mg/dL"), ("131", "mg/dL"), ("5.3", "mmol/L"))]
    answer, kept = take(summary(labs(grew("E. coli"), grew("Klebsiella"), *sugar, sugar[0])))
    assert [(lab["test_name"], lab["result_value"]) for lab in kept("lab_results")] == [
        ("Culture", "E. coli"),
        ("Culture", "Klebsiella"),
        ("Glucose", "95"),
        ("Glucose", "131"),
        ("Glucose", "5.3"),
    ]
    assert (answer["added"], answer["already_there"]) == (5, 1)


def test_a_health_card_of_any_length_is_read(take):
    for length in range(20):
        shot = {"resourceType": "Immunization", "status": "completed", "vaccineCode": {"text": f"Flu {length}"}, "occurrenceDateTime": "2025-10-01"}
        lot = "Q7x2Kp9Zr4Wm1Tb8Ny3L"[:length]
        answer, kept = take(card({"vc": {"credentialSubject": {"fhirBundle": bundle(shot | {"lotNumber": lot})}}}))
        assert answer["added"] == 1
        assert kept("health_entries")[-1]["note"] == (f"Lot {lot}." if lot else None)


def test_years_of_results_in_one_summary_are_all_read(take):
    answer, kept = take(summary(labs(*(observation(loinc("x", "Glucose"), number(str(value), "mg/dL")) for value in range(60, 360)))))
    assert (answer["added"], answer["skipped"]) == (300, [])
    assert [lab["numeric_value"] for lab in kept("lab_results")] == list(range(60, 360))


def test_a_part_of_a_fhir_test_never_borrows_the_value_flag_or_range_of_the_whole(take):
    parts = [{"code": {"text": "Potassium"}, "valueQuantity": {"value": 4.1, "unit": "mmol/L"}}, {"code": {"text": "Sodium"}}]
    whole = {"interpretation": [{"coding": [{"code": "HH"}]}], "referenceRange": [{"low": {"value": 1}, "high": {"value": 2}}]}
    answer, kept = take(bundle(fhir_lab(code={"text": "Blood salts"}, valueQuantity=None, valueString="See the parts", component=parts, **whole)))
    assert [(lab["test_name"], lab["result_value"], lab["flag"], lab["reference_low"], lab["reference_high"]) for lab in kept("lab_results")] == [
        ("Blood salts", "See the parts", "Critical", 1, 2),
        ("Potassium", "4.1", None, None, None),
    ]
    assert answer["skipped"] == ["1 Observation (Blood salts): The source gives no result that can be read."]


def test_whatever_a_hospital_entered_in_error_is_listed_and_not_saved(home, take):
    before = db.export_all_tables(db_path=home[3])
    wrong = {"status": "entered-in-error"}
    answer, _ = take(
        bundle(
            {"resourceType": "MedicationStatement", "medicationCodeableConcept": {"text": "Warfarin"}} | wrong,
            {"resourceType": "MedicationRequest", "intent": "order", "medicationCodeableConcept": {"text": "Insulin"}} | wrong,
            {"resourceType": "Appointment", "description": "Surgery", "start": "2027-05-01"} | wrong,
            {"resourceType": "Encounter", "type": [{"text": "Office visit"}], "period": {"start": "2026-01-05"}} | wrong,
            {"resourceType": "Immunization", "vaccineCode": {"text": "Flu"}, "occurrenceDateTime": "2025-10-01"} | wrong,
            {"resourceType": "Procedure", "code": {"text": "Biopsy"}, "performedDateTime": "2025-10-01"} | wrong,
            {"resourceType": "DiagnosticReport", "code": {"text": "Chest X-ray"}, "conclusion": "Mass.", "effectiveDateTime": "2026-01-05"} | wrong,
            {"resourceType": "Condition", "code": {"text": "Asthma"}, "verificationStatus": {"coding": [{"code": "entered-in-error"}]}},
            fhir_lab(**wrong),
        )
    )
    assert db.export_all_tables(db_path=home[3]) == before
    assert len(answer["skipped"]) == 9 and all("has retracted this record" in reason for reason in answer["skipped"])


def test_a_range_with_only_a_lower_or_an_upper_end_is_kept(take):
    made = [observation(loinc("x", name), number("50", "mg/dL"), ranges=ends) for name, ends in (("HDL", usual(low="40")), ("LDL", usual(high="100")))]
    _, kept = take(summary(labs(*made)))
    assert [(lab["test_name"], lab["reference_low"], lab["reference_high"], lab["notes"]) for lab in kept("lab_results")] == [
        ("HDL", 40, None, None),
        ("LDL", None, 100, None),
    ]


def test_a_medicine_in_a_summary_is_taken_through_its_last_day(take, monkeypatch):
    class PiDay(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 14)

    monkeypatch.setattr(ccda, "date", PiDay)
    ends = (("Warfarin", "20260313"), ("Aspirin", "20260314"), ("Codeine", "20260315"))
    _, kept = take(summary(section("10160-0", "Medications", *(medicine(name, end=end) for name, end in ends))))
    assert [(row["name"], row["status"]) for row in kept("medications")] == [("Warfarin", "Completed"), ("Aspirin", "Active"), ("Codeine", "Active")]


def test_a_fhir_file_with_patient_numbers_and_split_names_is_read_for_its_one_patient(take):
    number = [{"system": "urn:hospital:mrn", "value": "0042"}]
    report = {"resourceType": "DiagnosticReport", "status": "final", "conclusion": "No change."}
    answer, kept = take(
        bundle(
            {"resourceType": "Practitioner", "id": "d", "identifier": number, "name": [{"text": "Dr. Example"}]},
            fhir_lab(identifier=number, performer=[{"identifier": {"system": "urn:lab", "value": "7"}}]),
            report | {"code": {"text": "Chest X-ray"}, "effectivePeriod": {"start": "2026-01-05", "end": "2026-01-06"}, "issued": "2026-01-09T08:00:00Z"},
            report | {"code": {"text": "Knee X-ray"}, "issued": "2026-01-09T08:00:00Z"},
            report | {"code": {"text": "Head scan"}, "effectiveDateTime": "2026-01-07", "issued": "2026-01-09T08:00:00Z"},
            identifier=number,
            name=[{"given": ["Alice", "Marie"], "family": "Example"}],
        )
    )
    assert (answer["patient"], answer["skipped"]) == ("Alice Marie Example born 1980-05-01", [])
    assert len(kept("lab_results")) == 1
    assert [(row["title"], row["entry_date"]) for row in kept("health_entries")] == [
        ("Report: Chest X-ray", "2026-01-05"),
        ("Report: Knee X-ray", "2026-01-09"),
        ("Report: Head scan", "2026-01-07"),
    ]


def _vital(code, **about):
    return {
        "resourceType": "Observation",
        "category": [{"coding": [{"code": "vital-signs"}]}],
        "code": coded("Oxygen", code),
        "effectiveDateTime": "2026-01-05",
    } | about


@pytest.mark.parametrize(
    ("words", "is_saved"),
    [
        ("No known allergies", False),
        ("No Known Drug Allergies (NKDA)", False),
        ("NKDA", False),
        ("No drug allergies", False),
        ("None", False),
        ("Denies latex allergy", False),
        ("No known drug, food, or environmental allergies", False),
        ("No known drug allergies except penicillin", True),
        ("No known allergies, but penicillin gives a rash", True),
        ("No active disease, history of melanoma", True),
        ("No light perception", True),
        ("Nonoxynol", True),
        ("Nickel", True),
    ],
)
def test_an_entry_that_says_there_is_none_is_named_and_never_saved(take, words, is_saved):
    written = summary(
        section("48765-2", "Allergies", allergy(f'<code displayName="{words}"/>')),
        section("11450-4", "Problems", problem(words)),
        section("10160-0", "Medications", medicine(words)),
    )
    sent = bundle(
        {"resourceType": "AllergyIntolerance", "code": {"text": words}},
        {"resourceType": "Condition", "code": {"text": words}},
        {"resourceType": "MedicationStatement", "status": "active", "medicationCodeableConcept": {"text": words}},
    )
    for content in (written, sent):
        answer, kept = take(content)
        named = {"allergies": "allergen", "conditions": "condition_name", "medications": "name"}
        assert [words in {row[name] for row in kept(table)} for table, name in named.items()] == [is_saved] * 3
        said = [line for line in answer["skipped"] if "The source says there is no known " in line]
        assert len(said) == (0 if is_saved else 3)


@pytest.mark.parametrize("gone", ['<act><statusCode code="nullified"/>', '<act negationInd="true">'])
def test_an_entry_taken_back_as_a_whole_is_not_saved(take, gone):
    taken_back = problem("Asthma").replace("<act>", gone, 1)
    answer, kept = take(summary(section("11450-4", "Problems", taken_back, problem("Eczema"))))
    assert [row["condition_name"] for row in kept("conditions")] == ["Eczema"]
    assert answer["skipped"] == ["1 problem(s) the source says are not there."]


def test_a_panel_taken_back_or_a_test_not_done_leaves_no_result(take):
    ferritin = observation(loinc("x", "Ferritin"), number("5", "ng/mL"))
    retracted = labs(ferritin).replace('<organizer><statusCode code="completed"/>', '<organizer><statusCode code="nullified"/>')
    not_done = labs(ferritin.replace("<observation ", '<observation negationInd="true" '))
    for written, reason in ((retracted, "the source has retracted"), (not_done, "the source says were not done")):
        answer, kept = take(summary(written))
        assert (kept("lab_results"), answer["skipped"]) == ([], [f"1 lab result(s) {reason}."])


def test_a_limit_or_half_a_measurement_is_never_a_reading(take):
    pressure = [{"code": coded("", "8480-6"), "valueQuantity": {"value": 128, "unit": "mmHg"}}, {"code": coded("", "8462-4")}]
    answer, kept = take(bundle(_vital("59408-5", valueQuantity={"value": 70, "comparator": "<", "unit": "%"}), _vital("85354-9", component=pressure)))
    assert [(row["metric_type"], row["value"]) for row in kept("wearable_records")] == [("Blood Pressure Systolic", 128)]
    assert [(row["title"], row["note"]) for row in kept("health_entries")] == [("Oxygen", "<70 %")]
    assert answer["skipped"] == ["1 Observation (Oxygen): One of its numbers was missing or only a limit."]


def test_every_part_of_a_dose_is_kept(take):
    taper = "Take 4 tablets a day for 3 days, then 3 a day for 3 days, then 2 a day for 3 days, then 1 a day for 3 days, then stop. Take with food."
    long = medicine("Prednisone 10 MG", extra='<text><reference value="#s"/></text>')
    _, kept = take(summary(section("10160-0", "Medications", long, text=f'<td ID="s">{taper}</td>')))
    assert [(row["dose"], row["notes"]) for row in kept("medications")] == [(None, f"The source writes: {taper}")]

    def asked(name, *instructions):
        return {
            "resourceType": "MedicationRequest",
            "status": "active",
            "intent": "order",
            "medicationCodeableConcept": {"text": name},
            "dosageInstruction": [*instructions],
        }

    measured = {"doseAndRate": [{"doseQuantity": {"value": 10, "unit": "units"}}], "timing": {"code": {"text": "twice daily"}}}
    _, kept = take(bundle(asked("Insulin", {"text": "10 units in the morning"}, {"text": "20 units at night"}), asked("Heparin", measured), asked("Zinc")))
    assert [row["dose"] for row in kept("medications")][1:] == ["10 units in the morning; 20 units at night", "10 units twice daily", None]


def test_results_kept_inside_a_report_are_read_unless_the_report_was_taken_back(take):
    def report(status):
        inside = {"resourceType": "Observation", "code": coded("Ferritin"), "valueQuantity": {"value": 5, "code": "ng/mL"}}
        lab = [{"coding": [{"code": "LAB"}]}]
        return {"resourceType": "DiagnosticReport", "status": status, "category": lab, "effectiveDateTime": "2026-01-05", "contained": [inside]}

    _, kept = take(bundle(report("entered-in-error"), report("cancelled")))
    assert kept("lab_results") == []
    _, kept = take(bundle(report("final")))
    assert [(row["test_name"], row["result_value"], row["unit"], row["lab_date"]) for row in kept("lab_results")] == [("Ferritin", "5", "ng/mL", "2026-01-05")]


def test_no_part_of_a_result_is_lost(take):
    grown = '<value xsi:type="ST">E. coli</value><value xsi:type="ST">Klebsiella</value>'
    _, kept = take(summary(labs(observation(loinc("x", "Culture"), grown))))
    assert [row["result_value"] for row in kept("lab_results")] == ["E. coli; Klebsiella"]
    parts = [{"code": {"text": "Color"}, "valueInteger": 2}, {"code": {"text": "Pulse"}, "valueQuantity": {"value": 90, "unit": "bpm"}}]
    _, kept = take(bundle({"resourceType": "Observation", "code": {"text": "Apgar"}, "effectiveDateTime": "2026-01-05", "component": parts}))
    assert [row["note"] for row in kept("health_entries")] == ["Color: 2. Pulse: 90 bpm."]
    _, kept = take(bundle(fhir_lab(valueQuantity=None, valueRange={"low": {"value": 0}, "high": {"value": 5, "unit": "/HPF"}})))
    assert [(row["result_value"], row["unit"]) for row in kept("lab_results")][1:] == [("0 to 5", "/HPF")]


def test_one_of_several_ranges_is_never_picked_and_the_gravest_flag_is_kept(take):
    ranges = [{"text": "Men", "low": {"value": 10}, "high": {"value": 40}}, {"text": "Women", "low": {"value": 30}}, {"high": {"value": 400, "unit": "pg/mL"}}]
    flags = [{"coding": []}, {"coding": [{"code": "H"}]}, {"coding": [{"code": "HH"}]}]
    _, kept = take(bundle(fhir_lab(code={"text": "Estradiol"}, referenceRange=ranges, interpretation=flags)))
    [row] = kept("lab_results")
    assert (row["reference_low"], row["reference_high"], row["flag"]) == (None, None, "Critical")
    assert "The lab's range: Men 10 to 40; Women from 30; up to 400 pg/mL." in row["notes"]


def test_the_usual_range_is_kept_beside_another_kind(take):
    ranges = [
        {"type": {"coding": [{"code": "therapeutic"}]}, "low": {"value": 2}, "high": {"value": 3}},
        {"type": {"coding": [{"code": "normal"}]}, "low": {"value": 1}, "high": {"value": 5}},
    ]
    _, kept = take(bundle(fhir_lab(code={"text": "INR"}, referenceRange=ranges)))
    assert [(row["reference_low"], row["reference_high"]) for row in kept("lab_results")] == [(1, 5)]


def test_a_patient_named_by_web_address_is_not_the_doctor(take):
    actors = [{"display": "Dr. Example"}, {"reference": "https://hospital.example/Patient/p", "display": "Alice Example"}]
    booked = {
        "resourceType": "Appointment",
        "status": "booked",
        "description": "MRI",
        "start": "2026-01-05",
        "participant": [{"actor": actor} for actor in actors],
    }
    _, kept = take(bundle(booked))
    assert [row["provider"] for row in kept("appointments")] == ["Dr. Example"]


def test_an_unfinished_procedure_and_a_section_of_only_words_are_named(take):
    stopped = {"resourceType": "Procedure", "status": "stopped", "code": {"text": "Colonoscopy"}, "performedDateTime": "2026-01-05"}
    answer, kept = take(bundle(stopped))
    assert (kept("health_entries"), answer["skipped"]) == ([], ["1 Procedure (Colonoscopy): The source says this was not finished."])
    answer, _ = take(summary(section("10183-2", "Discharge medications", text="Warfarin 5 mg daily"), section("1-8", "Empty")))
    assert answer["skipped"] == ["1 section this app does not keep: Discharge medications."]


@pytest.mark.parametrize("word", ["Inactive", "Resolved", "Active"])
def test_a_problem_the_source_calls_over_says_so(take, word):
    status = f'<entryRelationship><observation><code code="33999-4"/><value displayName="{word}"/></observation></entryRelationship></observation>'
    _, kept = take(summary(section("11450-4", "Problems", problem("Asthma").replace("</observation>", status, 1))))
    assert [row["notes"] for row in kept("conditions")] == [None if word == "Active" else f"The source lists this as {word.lower()}."]


def test_a_measurement_on_a_day_that_does_not_exist_is_refused(take):
    answer, kept = take(bundle(_vital("8867-4", effectiveDateTime="2026-02-30", valueQuantity={"value": 70, "unit": "bpm"})))
    assert kept("wearable_records") == []
    assert "Timestamp must be a valid YYYY-MM-DD date." in answer["skipped"][0]


@pytest.mark.parametrize("side", ["low", "high"])
def test_a_range_with_one_end_keeps_that_end(take, side):
    _, kept = take(bundle(fhir_lab(referenceRange=[{side: {"value": 7}}])))
    [row] = kept("lab_results")
    assert (row["reference_low"], row["reference_high"]) == ((7, None) if side == "low" else (None, 7))
    assert "range" not in (row["notes"] or "")


def test_a_measurement_the_source_says_was_not_taken_is_not_a_reading(take):
    pulse = observation(loinc("8867-4", "Heart rate"), number("70", "/min")).replace("<observation ", '<observation negationInd="true" ')
    answer, kept = take(summary(section("8716-3", "Vital signs", f"<organizer>{pulse}</organizer>")))
    assert (kept("wearable_records"), answer["skipped"]) == ([], ["1 measurement(s) the source did not finish."])


@pytest.mark.parametrize(
    ("kind", "is_kept"),
    [
        ({"text": "Normal Range"}, True),
        ({"coding": [{"display": "Reference range"}]}, True),
        ({}, True),
        ({"text": "Therapeutic"}, False),
        ({"coding": [{"code": "treatment"}]}, False),
    ],
)
def test_a_range_that_calls_itself_normal_is_the_labs_range(take, kind, is_kept):
    limits = {"type": kind, "low": {"value": 3.5}, "high": {"value": 5.1}}
    _, kept = take(bundle(fhir_lab(code={"text": "Potassium"}, referenceRange=[limits])))
    [row] = kept("lab_results")
    assert (row["reference_low"], row["reference_high"]) == ((3.5, 5.1) if is_kept else (None, None))


@pytest.mark.parametrize(
    ("earlier", "now", "is_new"),
    [
        (None, "1 tablet twice a day", False),
        ("5 mg on Monday", "5 mg on Monday; 2.5 mg other days", False),
        ("1 tablet", None, False),
        ("5 mg", "50 mg", True),
        ("5 mg on Monday", "2.5 mg other days", True),
    ],
)
def test_a_medicine_kept_in_fewer_words_before_is_not_added_twice(home, take, earlier, now, is_new):
    _, alice, _, db_path = home
    services.create_item("medications", alice, {"name": "Warfarin", "start_date": "2026-01-05", "dose": earlier, "status": "Active"}, db_path=db_path)
    dosage = [{"text": now}] if now else []
    order = {
        "resourceType": "MedicationRequest",
        "status": "active",
        "authoredOn": "2026-01-05",
        "medicationCodeableConcept": {"text": "Warfarin"},
        "dosageInstruction": dosage,
    }
    answer, kept = take(bundle(order))
    assert [row["dose"] for row in kept("medications")] == ([earlier, now] if is_new else [earlier])
    assert answer["already_there"] == (not is_new)
    assert ("1 of the medications already here with other details. Nothing was changed." in answer["skipped"]) == (not is_new and now is not None)


def test_two_doses_of_one_medicine_in_a_file_are_both_kept(take):
    def order(words):
        return {
            "resourceType": "MedicationRequest",
            "status": "active",
            "authoredOn": "2026-01-05",
            "medicationCodeableConcept": {"text": "Warfarin"},
            "dosageInstruction": words,
        }

    _, kept = take(bundle(order([]), order([{"text": "5 mg"}]), order([{"text": "5 mg at night"}])))
    assert [row["dose"] for row in kept("medications")] == [None, "5 mg", "5 mg at night"]


def test_the_gravest_flag_is_never_the_normal_one(take):
    flags = [{"coding": [{"code": "N"}]}, {"coding": [{"code": "H"}]}]
    _, kept = take(bundle(fhir_lab(code={"text": "Ferritin"}, interpretation=flags)))
    assert [row["flag"] for row in kept("lab_results")] == ["High"]


def test_a_report_that_begins_like_an_earlier_one_keeps_its_new_words(take):
    def said(conclusion):
        return bundle(
            {
                "resourceType": "DiagnosticReport",
                "status": "final",
                "code": {"text": "Chest X-ray"},
                "effectiveDateTime": "2026-01-05",
                "conclusion": conclusion,
            }
        )

    take(said("No change"))
    _, kept = take(said("No change on the left. New mass on the right."))
    assert [row["note"] for row in kept("health_entries")] == ["No change", "No change on the left. New mass on the right."]
