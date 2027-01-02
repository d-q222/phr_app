import json
import zipfile
from io import BytesIO

import pytest

import apple_health
import db
import incoming
import services

DTD = """<!DOCTYPE HealthData [
<!-- HealthKit Export Version: 12 -->
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout|ClinicalRecord)*)>
<!ATTLIST Record
  type CDATA #REQUIRED
  sourceName CDATA #REQUIRED
>
<!ATTLIST Workout CDATA #IMPLIED scrambled the way iOS 16 scrambled it>
]>"""
QUANTITY = "HKQuantityTypeIdentifier"
WATCH, PHONE = "Watch", "iPhone"


def quantity(kind, value, day="2026-01-31", *, unit="count", at="08:00:00", source=WATCH, zone="-0500"):
    moment = f"{day} {at} {zone}"
    return (
        f'<Record type="{QUANTITY}{kind}" sourceName="{source}" unit="{unit}" creationDate="{moment}" startDate="{moment}" endDate="{moment}" value="{value}"/>'
    )


def sleep(start, end, stage="AsleepCore", source=WATCH):
    return (
        f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{source}" creationDate="{end} -0500" '
        f'startDate="{start} -0500" endDate="{end} -0500" value="HKCategoryValueSleepAnalysis{stage}"/>'
    )


def export(*records, header=DTD):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{header}\n<HealthData locale="en_US">\n{"".join(records)}\n</HealthData>'.encode()


def zipped(xml, clinical=None, name="apple_health_export/export.xml"):
    files = {"apple_health_export/export_cda.xml": b"<ClinicalDocument/>", name: xml}
    files |= {f"apple_health_export/clinical-records/{file}": content for file, content in (clinical or {}).items()}
    target = BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content if isinstance(content, (bytes, str)) else json.dumps(content))
    return target.getvalue()


def lab(**changes):
    return {
        "resourceType": "Observation",
        "id": "glucose-1",
        "status": "final",
        "category": [{"text": "Laboratory"}],
        "code": {"text": "Glucose"},
        "subject": {"reference": "Patient/hospital-7"},
        "effectiveDateTime": "2026-01-15",
        "valueQuantity": {"value": 95, "unit": "mg/dL"},
    } | changes


@pytest.fixture
def importing(home):
    _, alice, bob, db_path = home
    others = db.list_records("wearable_records", bob, db_path=db_path), db.list_records("allergies", bob, db_path=db_path)

    def run(content):
        return apple_health.import_export(BytesIO(content), alice, db_path=db_path)

    def readings():
        rows = services.list_items("wearable_records", alice, order_by="id", descending=False, db_path=db_path)
        return [(row["metric_type"], row["timestamp"], row["value"], row["unit"]) for row in rows]

    yield run, readings
    assert (db.list_records("wearable_records", bob, db_path=db_path), db.list_records("allergies", bob, db_path=db_path)) == others
    assert [person["name"] for person in db.list_people(db_path)] == ["Alice", "Bob"]


def test_each_metric_becomes_one_reading_a_day(importing):
    run, readings = importing
    answer = run(
        zipped(
            export(
                quantity("StepCount", 3000, at="08:00:00"),
                quantity("StepCount", 4000, at="18:00:00"),
                quantity("StepCount", 6500, source=PHONE),
                quantity("AppleExerciseTime", 1, unit="min", at="09:00:00"),
                quantity("AppleExerciseTime", 1, unit="min", at="09:01:00"),
                quantity("RestingHeartRate", 58, unit="count/min"),
                quantity("HeartRate", 142, unit="count/min"),
                quantity("HeartRateVariabilitySDNN", 40.5, unit="ms", at="02:00:00"),
                quantity("HeartRateVariabilitySDNN", 50, unit="ms", at="03:00:00"),
                quantity("OxygenSaturation", 0.96, unit="%", at="02:00:00"),
                quantity("OxygenSaturation", 98, unit="%", at="03:00:00"),
                quantity("BodyMass", 154.6, unit="lb", at="21:00:00"),
                quantity("BodyMass", 156, unit="lb", at="07:00:00"),
                quantity("DietaryWater", 200, unit="mL"),
            )
        )
    )
    day = "2026-01-31"
    assert sorted(readings()) == [
        ("Active Minutes", day, 2, "min"),
        ("Heart Rate Variability", day, 45.25, "ms"),
        ("Oxygen Saturation", day, 97, "%"),
        ("Resting Heart Rate", day, 58, "bpm"),
        ("Steps", day, 7000, "steps"),
        ("Weight", f"{day}T21:00:00-05:00", 154.6, "lb"),
    ]
    assert (answer["added"], answer["updated"], answer["already_there"], answer["skipped"]) == (6, 0, 0, [])
    assert set(answer["imported"].values()) == {1}


def test_a_reading_keeps_the_day_it_was_taken_on(importing):
    run, readings = importing
    answer = run(
        export(
            quantity("StepCount", 10, "2026-01-30", at="23:50:00", zone="-0800"),
            quantity("StepCount", 20, "2026-01-31", at="00:10:00", zone="+0900"),
        )
    )
    assert [(day, value) for _, day, value, _ in readings()] == [("2026-01-30", 10), ("2026-01-31", 20)]
    assert (answer["first_day"], answer["last_day"]) == ("2026-01-30", "2026-01-31")


def test_a_night_is_counted_once_and_given_to_the_morning(importing):
    run, readings = importing
    run(
        export(
            sleep("2026-01-30 22:00:00", "2026-01-31 07:00:00", "InBed"),
            sleep("2026-01-30 22:30:00", "2026-01-30 23:30:00", "AsleepDeep"),
            sleep("2026-01-30 23:30:00", "2026-01-31 02:30:00", "AsleepREM"),
            sleep("2026-01-31 02:30:00", "2026-01-31 03:00:00", "Awake"),
            sleep("2026-01-31 03:00:00", "2026-01-31 06:00:00"),
            sleep("2026-01-30 23:00:00", "2026-01-31 02:00:00", "Asleep", PHONE),
            sleep("2026-01-31 05:30:00", "2026-01-31 06:30:00", "AsleepUnspecified", PHONE),
            sleep("2026-01-31 13:00:00", "2026-01-31 13:30:00"),
        )
    )
    assert readings() == [("Sleep", "2026-01-31", 8, "hours")]


def test_every_blood_pressure_is_kept_as_a_pair(importing):
    run, readings = importing
    pair = [quantity("BloodPressureSystolic", 121, unit="mmHg"), quantity("BloodPressureDiastolic", 79, unit="mmHg")]
    evening = [quantity("BloodPressureSystolic", 130, unit="mmHg", at="20:15:00"), quantity("BloodPressureDiastolic", 85, unit="mmHg", at="20:15:00")]
    again = f'<Correlation type="HKCorrelationTypeIdentifierBloodPressure">{"".join(pair)}</Correlation>'
    run(export(*pair, *evening, again))
    morning, night = "2026-01-31T08:00:00-05:00", "2026-01-31T20:15:00-05:00"
    assert sorted(readings()) == [
        ("Blood Pressure Diastolic", morning, 79, "mmHg"),
        ("Blood Pressure Diastolic", night, 85, "mmHg"),
        ("Blood Pressure Systolic", morning, 121, "mmHg"),
        ("Blood Pressure Systolic", night, 130, "mmHg"),
    ]


def test_an_unreadable_row_is_counted_and_never_guessed(importing):
    run, readings = importing
    answer = run(
        export(
            quantity("StepCount", 100),
            quantity("StepCount", "many"),
            quantity("StepCount", 100, "2026-02-30"),
            quantity("StepCount", -5),
            quantity("RestingHeartRate", 1, unit="count/s"),
            quantity("OxygenSaturation", 140, unit="%"),
            quantity("BodyMass", 70, unit=""),
            sleep("2026-01-31 07:00:00", "2026-01-30 23:00:00"),
            sleep("2026-01-30 23:00:00", "2026-01-31 07:00:00", "Dozing"),
            f'<Record type="{QUANTITY}StepCount"/>',
        )
    )
    assert readings() == [("Steps", "2026-01-31", 100, "steps")]
    assert sorted(answer["skipped"]) == [
        "1 Oxygen Saturation reading(s) that could not be read.",
        "1 Resting Heart Rate reading(s) that could not be read.",
        "1 Weight reading(s) that could not be read.",
        "2 Sleep reading(s) that could not be read.",
        "4 Steps reading(s) that could not be read.",
    ]


def test_a_newer_export_replaces_changed_days_and_repeats_nothing(home):
    _, alice, _, db_path = home
    mine = {"metric_type": "Steps", "value": 1, "unit": "steps", "timestamp": "2026-01-31", "source": "Manual"}
    services.create_item("wearable_records", alice, mine, db_path=db_path)
    pressure = [quantity("BloodPressureSystolic", 121, unit="mmHg"), quantity("BloodPressureDiastolic", 79, unit="mmHg")]
    first = export(quantity("StepCount", 5000), quantity("StepCount", 6000, "2026-01-30"), *pressure)
    newer = export(quantity("StepCount", 9000), quantity("StepCount", 6000, "2026-01-30"), quantity("StepCount", 700, "2026-02-01"), *pressure)

    def counted(content):
        answer = apple_health.import_export(BytesIO(content), alice, db_path=db_path)
        return answer["added"], answer["updated"], answer["already_there"]

    assert counted(first) == (4, 0, 0)
    before = db.export_all_tables(db_path=db_path)
    assert counted(first) == (0, 0, 4)
    assert db.export_all_tables(db_path=db_path) == before
    assert counted(newer) == (1, 1, 3)
    assert counted(first) == (0, 0, 4)
    rows = services.list_items("wearable_records", alice, {"metric_type": "Steps"}, order_by="timestamp", descending=False, db_path=db_path)
    assert [(row["timestamp"], row["value"], row["source"]) for row in rows] == [
        ("2026-01-30", 6000, "Apple Health"),
        ("2026-01-31", 1, "Manual"),
        ("2026-01-31", 9000, "Apple Health"),
        ("2026-02-01", 700, "Apple Health"),
    ]


def test_hospital_records_go_to_the_open_profile_once(home):
    _, alice, bob, db_path = home
    two_people = {"resourceType": "Bundle", "entry": [{"resource": lab()}, {"resource": lab(subject={"reference": "Patient/other"})}]}
    listed = '<ClinicalRecord type="Condition" fhirVersion="1.0.2" resourceFilePath="/clinical-records/old.json"/>'
    content = zipped(
        export(listed),
        {
            "lab.json": lab(performer=[{"reference": "Organization/1"}]),
            "condition.json": {
                "resourceType": "Condition",
                "code": {"text": "Asthma"},
                "subject": {"reference": "https://hospital.example/r4/Patient/hospital-7"},
            },
            "refuted.json": {"resourceType": "Condition", "code": {"text": "Gout"}, "verificationStatus": {"text": "refuted"}},
            "retracted.json": lab(status="entered-in-error", code={"text": "Sodium"}),
            "room.json": lab(subject={"reference": "Location/4"}),
            "patient.json": {"resourceType": "Patient", "id": "hospital-7", "name": [{"text": "Bob"}]},
            "mixed.json": two_people,
            "hosts.json": lab(performer=[{"reference": "https://a.example/Patient/hospital-7"}], subject={"reference": "https://b.example/Patient/hospital-7"}),
            "old.json": {"resourceType": "Condition", "code": {"text": "Old format"}},
            "request.json": {"resourceType": "MedicationRequest", "subject": {"reference": "Patient/hospital-7"}},
            "torn.json": '{"resourceType": ',
        },
    )
    bobs = {table: services.list_items(table, bob, db_path=db_path) for table in db.TABLES[1:]}
    answer = apple_health.import_export(BytesIO(content), alice, db_path=db_path)
    assert answer["imported"] == {"lab_results": 1, "conditions": 1}
    assert sorted(answer["skipped"]) == [
        "1 Condition: Condition verificationStatus is 'refuted': the source states this condition was ruled out.",
        "1 MedicationRequest: Medication name is required.",
        "1 Observation: The record is not about a patient.",
        "1 Observation: The source has retracted this record.",
        "1 Patient: Profile details are not taken from this file.",
        "1 health record file(s) that could not be read.",
        "1 health record file(s) written in FHIR 1.0.2. Only FHIR R4 is read.",
        "2 health record file(s) naming more than one patient.",
    ]
    [glucose] = services.list_items("lab_results", alice, db_path=db_path)
    assert (glucose["test_name"], glucose["numeric_value"], glucose["lab_date"]) == ("Glucose", 95, "2026-01-15")

    again = apple_health.import_export(BytesIO(content), alice, db_path=db_path)
    assert (again["added"], again["already_there"]) == (0, 2)
    assert len(services.list_items("lab_results", alice, db_path=db_path)) == 1
    assert {table: services.list_items(table, bob, db_path=db_path) for table in db.TABLES[1:]} == bobs
    assert [person["name"] for person in db.list_people(db_path)] == ["Alice", "Bob"]


def test_a_changed_hospital_record_is_reported_and_left_alone(home):
    _, alice, _, db_path = home
    medicine = {"resourceType": "MedicationStatement", "status": "active", "medicationCodeableConcept": {"text": "Metformin"}}
    apple_health.import_export(BytesIO(zipped(export(), {"m.json": medicine})), alice, db_path=db_path)
    answer = apple_health.import_export(BytesIO(zipped(export(), {"m.json": medicine | {"status": "stopped"}})), alice, db_path=db_path)
    assert answer["skipped"] == ["1 of the medications already here with other details. Nothing was changed."]
    assert [row["status"] for row in services.list_items("medications", alice, db_path=db_path)] == ["Active"]


GOOD = export(quantity("StepCount", 100))
ENTITY = DTD.replace("]>", '<!ENTITY lol "ha">]>')


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (export(quantity("StepCount", 100), header=ENTITY), "entities"),
        (zipped(export(quantity("StepCount", 100), header=ENTITY)), "entities"),
        (export(quantity("StepCount", "&lol;")), "damaged"),
        (GOOD[:-20], "damaged"),
        (zipped(GOOD)[:-30], "damaged"),
        (zipped(GOOD).replace(b"PK\x03\x04", b"PK\x03\x05"), "damaged"),
        (zipped(GOOD, name="../export.xml"), "outside"),
        (zipped(GOOD, name="/tmp/export.xml"), "outside"),
        (zipped(GOOD, name="C:\\export.xml"), "outside"),
        (zipped(b"<ClinicalDocument/>"), "not an Apple Health export"),
        (b"", "not an Apple Health export"),
    ],
    ids=["entity", "zipped-entity", "undeclared", "cut-xml", "cut-zip", "torn-zip", "parent", "root", "drive", "other-xml", "empty"],
)
def test_an_unsafe_or_broken_file_leaves_nothing_behind(home, content, reason):
    client, alice, _, db_path = home
    before = db.export_all_tables(db_path=db_path)
    answer = client.post(f"/api/people/{alice}/import/apple-health", content=content)
    assert answer.status_code == 422
    assert reason in answer.json()["detail"]
    assert db.export_all_tables(db_path=db_path) == before


@pytest.mark.parametrize(("limit", "value"), [("MOST_BYTES", 500), ("MOST_ENTRIES", 1), (None, None)])
def test_a_zip_bomb_is_refused_before_it_is_opened(home, monkeypatch, limit, value):
    _, alice, _, db_path = home
    bomb = {} if limit else {"bomb.json": b"0" * (incoming.ALWAYS_ALLOWED_BYTES + 1)}
    if limit:
        monkeypatch.setattr(incoming, limit, value)
    monkeypatch.setattr(apple_health, "_parse", lambda *_: pytest.fail("the zip was opened"))
    with pytest.raises(ValueError, match="unpacks to far more"):
        apple_health.import_export(BytesIO(zipped(GOOD, bomb)), alice, db_path=db_path)


def test_a_failure_while_saving_undoes_what_was_saved(home, monkeypatch):
    _, alice, _, db_path = home
    before = db.export_all_tables(db_path=db_path)
    create, calls = services.create_item, []

    def failing(*args, **kwargs):
        calls.append(create(*args, **kwargs))
        if len(calls) == 2:
            raise db.RecordRejected("disk full")

    monkeypatch.setattr(services, "create_item", failing)
    with pytest.raises(db.RecordRejected):
        apple_health.import_export(BytesIO(export(quantity("StepCount", 1), quantity("StepCount", 2, "2026-02-01"))), alice, db_path=db_path)
    assert db.export_all_tables(db_path=db_path) == before


def test_the_route_answers_for_one_open_profile_only(home):
    client, alice, bob, db_path = home
    answer = client.post(f"/api/people/{alice}/import/apple-health", content=zipped(GOOD, name="apple_health_export/Export.xml"))
    assert answer.json() == {
        "counts": {"Steps": 1},
        "skipped": [],
        "added": 1,
        "updated": 0,
        "already_there": 0,
        "first_day": "2026-01-31",
        "last_day": "2026-01-31",
    }
    client.put(f"/api/people/{bob}/password", json={"password": "correct horse"})
    refused = client.post(f"/api/people/{bob}/import/apple-health", content=GOOD)
    assert refused.status_code == 423
    assert services.list_items("wearable_records", bob, db_path=db_path) == []
    with db.limit_access({alice}), pytest.raises(db.AccessDenied):
        apple_health.import_export(BytesIO(GOOD), bob, db_path=db_path)
    assert client.post("/api/people/999/import/apple-health", content=GOOD).status_code == 404


def test_a_full_hundred_percent_and_a_sleep_of_one_day_are_the_most_it_believes(importing):
    run, readings = importing
    answer = run(
        export(
            quantity("OxygenSaturation", 1, unit="%"),
            quantity("OxygenSaturation", 100, "2026-02-01", unit="%"),
            quantity("OxygenSaturation", 100.5, "2026-02-02", unit="%"),
            sleep("2026-01-10 08:00:00", "2026-01-11 08:00:00"),
            sleep("2026-01-20 08:00:00", "2026-01-21 08:00:01"),
            sleep("2026-01-25 08:00:00", "2026-01-25 08:00:00"),
        )
    )
    assert sorted(readings()) == [
        ("Oxygen Saturation", "2026-01-31", 100, "%"),
        ("Oxygen Saturation", "2026-02-01", 100, "%"),
        ("Sleep", "2026-01-11", 24, "hours"),
    ]
    assert sorted(answer["skipped"]) == ["1 Oxygen Saturation reading(s) that could not be read.", "1 Sleep reading(s) that could not be read."]


def test_a_nap_far_from_the_night_is_added_to_the_day_it_ended(importing):
    run, readings = importing
    run(
        export(
            sleep("2026-01-30 16:30:00", "2026-01-30 17:30:00"),
            sleep("2026-01-30 21:00:00", "2026-01-30 23:00:00"),
            sleep("2026-01-31 01:30:00", "2026-01-31 06:00:00"),
        )
    )
    assert sorted(readings()) == [("Sleep", "2026-01-30", 1, "hours"), ("Sleep", "2026-01-31", 6.5, "hours")]


def test_the_days_a_blood_pressure_file_covers_are_named_as_days(importing):
    run, _ = importing
    answer = run(
        export(
            quantity("BloodPressureSystolic", 121, "2026-01-30", unit="mmHg"),
            quantity("BloodPressureDiastolic", 79, "2026-01-30", unit="mmHg"),
            quantity("BloodPressureSystolic", 118, "2026-02-02", unit="mmHg"),
        )
    )
    assert (answer["first_day"], answer["last_day"]) == ("2026-01-30", "2026-02-02")


def test_a_hospital_file_that_is_too_large_is_counted_and_the_rest_is_read(home, monkeypatch):
    _, alice, _, db_path = home
    small, large = json.dumps(lab()), json.dumps(lab(code={"text": "Sodium"})) + " " * 100
    monkeypatch.setattr(incoming, "MOST_RECORD_BYTES", len(small))
    answer = apple_health.import_export(BytesIO(zipped(export(), {"a.json": small, "b.json": large})), alice, db_path=db_path)
    assert [row["test_name"] for row in services.list_items("lab_results", alice, db_path=db_path)] == ["Glucose"]
    assert answer["skipped"] == ["1 health record file(s) too large to read."]


def test_a_day_with_no_active_minutes_is_a_zero_and_not_an_unreadable_row(importing):
    run, readings = importing
    assert run(export(quantity("AppleExerciseTime", 0, unit="min")))["skipped"] == []
    assert readings() == [("Active Minutes", "2026-01-31", 0, "min")]


def test_a_reading_written_in_another_time_zone_is_the_same_reading(importing):
    send, readings = importing
    for zone, at in (("-0500", "08:00:00"), ("-0800", "05:00:00")):
        send(export(quantity("BloodPressureSystolic", 121, unit="mmHg", at=at, zone=zone)))
    assert [value for _, _, value, _ in readings()] == [121]


def test_an_older_export_never_replaces_a_later_weight(importing):
    send, readings = importing
    morning, evening = (quantity("BodyMass", value, unit="kg", at=at) for value, at in ((70, "07:00:00"), (72, "21:00:00")))
    for content in (export(morning), export(morning, evening), export(morning)):
        send(content)
    assert [value for _, _, value, _ in readings()] == [72]
