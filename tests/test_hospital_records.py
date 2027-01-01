from __future__ import annotations

import base64
import json
import zipfile
import zlib
from io import BytesIO

import pytest

import db
import fhir
import hospital_records
import incoming
import services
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
