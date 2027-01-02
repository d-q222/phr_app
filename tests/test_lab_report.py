from __future__ import annotations

import string
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given
from hypothesis import strategies as st

import lab_report
import pdf_text
import services
from backend.config import Settings
from backend.main import create_app
from tests.test_api import LOCAL
from tests.test_basic import _two_profiles_with_allergies
from tests.test_pdf_text import SODIUM, _at, _pdf

REPORT = """Patient: RIVERA, ALICE   DOB: 06/14/1982
Collected: 03/14/2026 08:12 AM
GLUCOSE 115 H 65-99 mg/dL
CHOLESTEROL, TOTAL 187 <200 mg/dL
Glucose 102 95 mg/dL 70-99
Page 2 of 5"""


@pytest.fixture
def home(tmp_path):
    path, alice, bob, _ = _two_profiles_with_allergies(tmp_path)
    services.update_person(alice, {"name": "Alice Rivera", "date_of_birth": "1982-06-14"}, db_path=path)
    with TestClient(create_app(Settings(demo=False, db_path=path)), base_url=LOCAL) as client:
        yield client, alice, bob


def _labs(client, person):
    return client.get(f"/api/people/{person}/records/lab_results").json()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("GLUCOSE 115 H 65-99 mg/dL", ("GLUCOSE", "115", "High", "mg/dL", 65, 99)),
        ("CHOLESTEROL, TOTAL 187 <200 mg/dL", ("CHOLESTEROL, TOTAL", "187", "", "mg/dL", None, 200)),
        ("CHOLESTEROL, TOTAL 200 <200 mg/dL", ("CHOLESTEROL, TOTAL", "200", "", "mg/dL", None, None)),
        ("HDL CHOLESTEROL 40 > OR = 40 mg/dL", ("HDL CHOLESTEROL", "40", "", "mg/dL", 40, None)),
        ("HEMOGLOBIN A1c 5.9 H <5.7 % of total Hgb", ("HEMOGLOBIN A1c", "5.9", "High", "% of total Hgb", None, 5.7)),
        ("Glucose 01 102 High 95 03/14/2026 mg/dL 70-99", ("Glucose", "102", "High", "mg/dL", 70, 99)),
        ("Hemoglobin A1c 01 5.6 5.5 03/14/2026 % 4.8-5.6", ("Hemoglobin A1c", "5.6", "", "%", 4.8, 5.6)),
        ("Vitamin B12 450 232-1245 pg/mL", ("Vitamin B12", "450", "", "pg/mL", 232, 1245)),
        ("Vitamin D, 25-Hydroxy 32.1 30.0-100.0 ng/mL", ("Vitamin D, 25-Hydroxy", "32.1", "", "ng/mL", 30, 100)),
        ("eGFR 98 mL/min/1.73 >59", ("eGFR", "98", "", "mL/min/1.73", 59, None)),
        ("Platelets 1,250 High x10E3/uL 150-450", ("Platelets", "1,250", "High", "x10E3/uL", 150, 450)),
        ("TSH <0.01 L 0.40-4.50 mIU/L", ("TSH", "<0.01", "Low", "mIU/L", 0.4, 4.5)),
        ("Hep C Virus Ab Non Reactive Non Reactive", ("Hep C Virus Ab", "Non Reactive", "", "", None, None)),
        ("Potassium 6.9 HH mmol/L 3.5-5.2", ("Potassium", "6.9", "Critical", "mmol/L", 3.5, 5.2)),
        ("Albumin/Globulin Ratio 1.8 1.0-2.5 (calc)", ("Albumin/Globulin Ratio", "1.8", "", "", 1, 2.5)),
    ],
)
def test_a_line_is_read_as_the_lab_wrote_it(line, expected):
    row = lab_report.read_line(line)
    assert row is not None
    assert tuple(row[name] for name in ("test_name", "result_value", "flag", "unit", "reference_low", "reference_high")) == expected


@pytest.mark.parametrize(
    "line",
    [
        "Glucose 102 95 mg/dL 70-99",
        "Vitamin B 12 450 pg/mL 232-1245",
        "Your LDL was 130 last year and 110 mg/dL now",
        "For patients >49 years of age, the upper reference limit is approximately 13% higher.",
        "Urine volume 1.2 L",
        "Urine volume 1.2 L 1.0-2.0",
        "Hemoglobin A1c 5.7-6.4 Prediabetes",
        "Glucose 8.1 mmol/L 3.9-5.5 mg/dL",
        "Page 2 of 5",
        "Specimen 7781234567",
        "Collected: 03/14/2026 08:12 AM",
        f"{'Long name ' * 20} 115 H 65-99 mg/dL",
    ],
)
def test_a_line_that_could_mean_two_things_is_not_read(line):
    assert lab_report.read_line(line) is None


letters = st.text(string.ascii_letters + ",-/()", min_size=1, max_size=9).filter(lambda word: word[0].isalpha())
names = st.lists(letters, min_size=1, max_size=4).map(" ".join)
amounts = st.decimals(0, 9999, places=1).map(str)
units = st.sampled_from(["mg/dL", "mmol/L", "%", "x10E3/uL", "ng/mL", "IU/L"])
flags = st.sampled_from(["H", "L", "High", "Low", "Critical"])


@given(names, amounts, flags, amounts, amounts, units, amounts)
def test_every_result_it_reads_is_the_newest_one_on_the_line(name, value, flag, low, high, unit, before):
    for line in (f"{name} {value} {flag} {low}-{high} {unit}", f"{name} 01 {value} {flag} {before} 03/14/2026 {unit} {low}-{high}"):
        row = lab_report.read_line(line)
        if row:
            assert (row["test_name"], row["result_value"], row["unit"]) == (name.rstrip(" :"), value, unit)
            assert (row["reference_low"], row["reference_high"]) == (float(low), float(high))


pieces = st.one_of(letters, amounts, units, flags, st.sampled_from(["<", ">", "-", "03/14/2026", "Negative", "01", "(calc)", "1,234", "<5.7"]))


@example(["Glucose", "102", "95", "mg/dL"])
@given(st.lists(pieces, min_size=1, max_size=9))
def test_nothing_it_reads_was_made_up_or_passed_over(words):
    line = " ".join(words)
    row = lab_report.read_line(line)
    if row:
        rest = line.removeprefix(row["test_name"]).removeprefix(":")
        assert row["result_value"] in rest and row["unit"] in rest and row["range"] in rest
        assert rest.split(row["result_value"], 1)[0].strip() in {"", "01"}
        assert not any(word.strip("<>").replace(",", "").replace(".", "", 1).isdigit() for word in row["test_name"].split())


def test_reading_saves_nothing_and_names_what_it_could_not_read(home):
    client, alice, _ = home
    answer = client.post(f"/api/people/{alice}/read/lab-report", json={"text": REPORT})
    assert answer.status_code == 200, answer.text
    report = answer.json()
    assert (report["patient"], report["collected"]) == ("RIVERA, ALICE", "2026-03-14")
    assert [(row["line"], row["test_name"]) for row in report["rows"]] == [(2, "Glucose"), (3, "Total Cholesterol")]
    assert report["unread"] == ["Glucose 102 95 mg/dL 70-99", "Page 2 of 5"]
    assert _labs(client, alice) == []


def test_only_the_chosen_lines_are_saved_and_never_twice(home):
    client, alice, bob = home
    choice = {"text": REPORT, "collected": "2026-03-14", "lines": [2]}
    first = client.post(f"/api/people/{alice}/import/lab-report", json=choice).json()
    assert (first["added"], first["already_there"]) == (1, 0)
    [lab] = _labs(client, alice)
    assert (lab["test_name"], lab["result_value"], lab["numeric_value"], lab["unit"], lab["flag"]) == ("Glucose", "115", 115, "mg/dL", "High")
    assert (lab["lab_date"], lab["reference_low"], lab["reference_high"]) == ("2026-03-14", 65, 99)
    again = client.post(f"/api/people/{alice}/import/lab-report", json=choice | {"lines": [2, 3]}).json()
    assert (again["added"], again["already_there"]) == (1, 1)
    [cholesterol] = [row for row in _labs(client, alice) if row["test_name"] == "Total Cholesterol"]
    assert cholesterol["notes"] == "Read from a lab report. The source calls it CHOLESTEROL, TOTAL. Range as written: <200."
    assert _labs(client, bob) == []


def test_a_sample_taken_today_is_saved_and_its_notes_say_where_it_came_from(home):
    client, alice, _ = home
    text = "GLUCOSE 115 H 65-99 mg/dL\nFERRITIN 50 ng/mL"
    answer = client.post(f"/api/people/{alice}/import/lab-report", json={"text": text, "collected": date.today().isoformat(), "lines": [0, 1]})
    assert answer.status_code == 200, answer.text
    assert [(row["lab_date"], row["notes"]) for row in _labs(client, alice)] == [(date.today().isoformat(), "Read from a lab report.")] * 2


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"lines": [4]}, "Choose results"),
        ({"lines": []}, "Choose results"),
        ({"collected": (date.today() + timedelta(days=1)).isoformat()}, "cannot be in the future"),
        ({"text": REPORT.replace("1982", "1950")}, "someone born on 1950-06-14"),
        ({"text": REPORT + "\nDOB: 01/01/1950"}, "more than one patient"),
        ({"text": REPORT.replace("06/14/1982", "1950-06-14")}, "someone born on 1950-06-14"),
    ],
)
def test_a_wrong_line_day_or_person_saves_nothing(home, change, says):
    client, alice, _ = home
    answer = client.post(f"/api/people/{alice}/import/lab-report", json={"text": REPORT, "collected": "2026-03-14", "lines": [2]} | change)
    assert answer.status_code == 422
    assert says in answer.text
    assert _labs(client, alice) == []


def test_a_report_that_names_someone_else_is_refused_when_there_is_no_birth_date(home):
    client, _, bob = home
    answer = client.post(f"/api/people/{bob}/read/lab-report", json={"text": "Patient Name: Alice Rivera\nGLUCOSE 115 H 65-99 mg/dL"})
    assert answer.status_code == 422
    assert "This report is for Alice Rivera" in answer.text


def test_a_doctors_name_is_not_the_patients():
    text = "Ordering Physician Name: Sam Field\nName: Alice Rivera  Sex: F\nGLUCOSE 115 H 65-99 mg/dL"
    assert lab_report.read(text, {"name": "Alice Rivera"})["patient"] == "Alice Rivera"


@pytest.mark.parametrize("where", ["read", "import"])
def test_a_locked_profile_reads_and_takes_no_report(home, where):
    client, alice, _ = home
    assert client.put(f"/api/people/{alice}/password", json={"password": "long enough words"}).status_code < 300
    client.post(f"/api/people/{alice}/lock")
    answer = client.post(f"/api/people/{alice}/{where}/lab-report", json={"text": REPORT, "collected": "2026-03-14", "lines": [2]})
    assert answer.status_code == 423
    assert "GLUCOSE" not in answer.text


@pytest.mark.parametrize(
    "text", ["Collected: 03/14/2026\nDate Collected: 03/15/2026", "Collected: 01/01/2999", "Collected: 31/12/2025", "Reported: 03/14/2026"]
)
def test_a_day_that_is_missing_or_unclear_is_left_to_the_person(text):
    assert lab_report.read(text, {"name": "Alice"})["collected"] is None


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("GLUCOSE 115 H 65-99 mg/dL", "Glucose"),
        ("WHITE BLOOD CELL COUNT 6.1 3.8-10.8 Thousand/uL", "WBC"),
        ("LDL-CHOLESTEROL 130 H <100 mg/dL", "LDL Cholesterol"),
        ("GLUCOSE NEGATIVE NEGATIVE", "GLUCOSE"),
        ("GLUCOSE, URINE 15 0-15 mg/dL", "GLUCOSE, URINE"),
        ("EOSINOPHILS 2.1 %", "EOSINOPHILS"),
    ],
)
def test_a_common_blood_test_shares_one_name_across_labs_and_others_keep_theirs(line, name):
    assert [row["test_name"] for row in lab_report.read(line, {"name": "Alice"})["rows"]] == [name]


def test_a_pdf_is_read_for_an_open_profile_and_saves_nothing(home):
    client, alice, bob = home
    answer = client.post(f"/api/people/{alice}/read/pdf", content=_pdf(SODIUM))
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"text": "Sodium 140 mmol/L 135-145", "pages_not_read": []}
    assert _labs(client, alice) == _labs(client, bob) == []
    refused = client.post(f"/api/people/{alice}/read/pdf", content=b"not a PDF")
    assert (refused.status_code, refused.json()["detail"]) == (422, pdf_text.NOT_A_PDF)


def test_a_locked_profile_opens_no_pdf(home):
    client, alice, _ = home
    assert client.put(f"/api/people/{alice}/password", json={"password": "long enough words"}).status_code < 300
    client.post(f"/api/people/{alice}/lock")
    answer = client.post(f"/api/people/{alice}/read/pdf", content=_pdf(SODIUM))
    assert answer.status_code == 423
    assert "Sodium" not in answer.text


def test_a_pdf_with_more_text_than_a_report_holds_is_refused(home):
    client, alice, _ = home
    longest = "n" * 200_000
    answer = client.post(f"/api/people/{alice}/read/pdf", content=_pdf(_at(50, 700, longest)))
    assert (answer.status_code, answer.json()["text"]) == (200, longest)
    refused = client.post(f"/api/people/{alice}/read/pdf", content=_pdf(_at(50, 700, longest + "n")))
    assert (refused.status_code, refused.json()["detail"]) == (422, pdf_text.TOO_LONG)


@pytest.mark.parametrize("written", ["%m/%d/%Y", "%Y-%m-%d"])
def test_a_sample_collected_today_fills_in_the_day(written):
    today = date.today()
    report = lab_report.read(f"Collected: {today.strftime(written)}\nFERRITIN 50 ng/mL", {"name": "Alice"})
    assert report["collected"] == today.isoformat()


@pytest.mark.parametrize(
    ("line", "name", "written"),
    [
        ("EGFR > OR = 60 mL/min/1.73m2", "EGFR", "> OR = 60"),
        ("TSH ≤ 0.01 mIU/L", "TSH", "≤ 0.01"),
        ("TSH ≥0.01 mIU/L", "TSH", "≥0.01"),
        ("Troponin less than 0.01 ng/mL", "Troponin", "less than 0.01"),
        ("Troponin Greater Than 50 H ng/mL", "Troponin", "Greater Than 50"),
        ("TSH <0.01 mIU/L", "TSH", "<0.01"),
    ],
)
def test_a_limit_keeps_its_sign_and_is_never_an_exact_number(line, name, written):
    [row] = lab_report.read(line, {"name": "Alex"})["rows"]
    assert (row["test_name"], row["result_value"], row["numeric_value"]) == (name, written, None)


@pytest.mark.parametrize(
    "line",
    [
        "Base Excess - 2.0 mmol/L",
        "Base Excess -2.0 mmol/L",
        "Troponin about 0.01 ng/mL",
        "Troponin up to 3 ng/mL",
        "HPV 16 Negative",
        "HPV 16 Positive",
        "Hepatitis B Surface Antigen Reactive",
        "Culture: None seen",
    ],
)
def test_a_line_that_can_be_read_two_ways_is_listed_and_not_saved(line):
    report = lab_report.read(line, {"name": "Alex"})
    assert (report["rows"], report["unread"]) == ([], [line])


def test_a_result_printed_beside_its_date_keeps_only_its_own_name():
    report = lab_report.read("Collected: 03/14/2026 Glucose 115 H 65-99 mg/dL", {"name": "Alex"})
    assert [(row["test_name"], row["result_value"], row["flag"]) for row in report["rows"]] == [("Glucose", "115", "High")]
    assert report["collected"] == "2026-03-14"


def test_results_of_different_days_are_listed_and_never_saved_under_one_day():
    lines = ["Glucose 95 mg/dL 70-99 Collected 01/02/2025", "Glucose 130 H mg/dL 70-99 Collected 03/02/2025"]
    report = lab_report.read("\n".join(lines), {"name": "Alex"})
    assert (report["rows"], report["unread"], report["collected"]) == ([], lines, None)
    plain = lab_report.read("Collected: 01/02/2025\nCollected: 03/02/2025\nGlucose 95 mg/dL 70-99", {"name": "Alex"})
    assert ([row["result_value"] for row in plain["rows"]], plain["unread"], plain["collected"]) == (["95"], [], None)
