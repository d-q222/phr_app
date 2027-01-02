from __future__ import annotations

from datetime import date, timedelta

import pytest

import db
import doctor_summary
import services

TODAY = date.today()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture
def family(tmp_path):
    path = tmp_path / "family.db"
    db.init_db(path)
    return path, services.create_person({"name": "Ana Lee"}, db_path=path), services.create_person({"name": "Ben Lee"}, db_path=path)


def _keep(family, table, *rows, person=1):
    for row in rows:
        services.create_item(table, family[person], row, db_path=family[0])


def _lab(name, day, value, flag="Normal", **more):
    return {"test_name": name, "lab_date": day, "numeric_value": value, "unit": "mg/dL", "flag": flag} | more


def _parts(family, *args, person=1, **choices) -> dict[str, list[str]]:
    text = doctor_summary.write(family[person], *args, db_path=family[0], **choices)
    opening, *sections = text.split("\n## ")
    return {"opening": opening.splitlines()} | {part.splitlines()[0]: [line for line in part.splitlines()[1:] if line] for part in sections}


def _names(lines):
    return [line.split("**")[1] for line in lines if "**" in line]


def test_what_the_lab_flagged_comes_before_what_it_did_not(family):
    _keep(
        family,
        "lab_results",
        _lab("TSH", ago(1), 2, None),
        _lab("LDL", ago(60), 146, "High"),
        _lab("LDL", ago(2), 106, "High", reference_low=0, reference_high=100),
        _lab("Iron", ago(50), 10, "Low"),
        _lab("Iron", ago(3), 60),
        _lab("Potassium", ago(20), 6.2, "Critical"),
        _lab("Potassium", ago(19), 4.7),
        _lab("Sodium", ago(90), 180, "Critical"),
        _lab("sodium", ago(9), 150, "High"),
    )
    parts = _parts(family)
    headings = list(parts)
    assert headings[1:5] == ["Questions to Ask", "Flagged by the Lab", "Flagged Before, Not in the Newest Result", "Medicines Taken Now"]
    assert headings.index("Allergies") < headings.index("Health Notes") < headings.index("Other Lab Results")
    assert _names(parts["Flagged by the Lab"]) == ["sodium", "LDL"]
    assert _names(parts["Flagged Before, Not in the Newest Result"]) == ["Potassium", "Iron"]
    assert _names(parts["Other Lab Results"]) == ["TSH"]
    day = doctor_summary.day_text
    newest, before = TODAY - timedelta(days=2), TODAY - timedelta(days=60)
    assert parts["Flagged by the Lab"][1] == f"- **LDL**: 106.0 mg/dL [High], {day(newest)}. Range 0 to 100. Before: 146.0 mg/dL [High] on {day(before)}"
    assert "[Not flagged]" in parts["Other Lab Results"][0]


def test_a_long_history_keeps_every_critical_result_and_counts_the_rest(family):
    flags = ["Normal", "Normal", "High", "Normal", "Normal", "High", "Critical", "Normal"]
    _keep(family, "lab_results", *(_lab("Potassium", ago(index + 1), index + 1, flag) for index, flag in enumerate(flags)))
    [line] = _parts(family)["Flagged Before, Not in the Newest Result"]
    assert [value in line for value in ("2.0 mg", "3.0 mg", "4.0 mg", "5.0 mg", "6.0 mg", "7.0 mg/dL [Critical]", "8.0 mg")] == [True] * 4 + [
        False,
        True,
        False,
    ]
    assert line.endswith("and 2 more, 1 flagged")


def test_no_test_is_left_out_and_an_undated_result_is_told_apart(family):
    _keep(family, "lab_results", *(_lab(f"Test {index}", ago(index), index) for index in range(30)))
    db.create_record("lab_results", {"person_id": family[1], "test_name": "Test 1", "lab_date": "last spring", "flag": "HH"}, db_path=family[0])
    parts = _parts(family)
    assert len(parts["Other Lab Results"]) == 30
    assert parts["Flagged by the Lab"] == ["- **Test 1**: no result written [HH], last spring"]


def test_notes_keep_the_newest_and_every_severe_one_and_count_the_rest(family):
    _keep(family, "health_entries", *({"title": f"Note {index}", "entry_date": ago(index), "severity": 7 if index == 18 else 6} for index in range(20)))
    notes = _parts(family)["Health Notes"]
    assert _names(notes) == [f"Note {index}" for index in [*range(15), 18]]
    assert "severity 7 of 10" in notes[15]
    assert notes[16] == "- 4 more notes in the record, not listed here."


def test_medicines_say_which_are_taken_paused_unclear_or_stopped(family):
    _keep(
        family,
        "medications",
        {"name": "Lisinopril", "dose": "10 mg", "status": "Active", "notes": "Every morning."},
        {"name": "Cetirizine", "status": "Paused"},
        {"name": "Magnesium", "status": "Unknown"},
        {"name": "Ibuprofen", "status": "Completed", "start_date": ago(40), "end_date": ago(30)},
        {"name": "Codeine", "status": "Completed", "start_date": ago(900), "end_date": ago(800)},
    )
    parts = _parts(family)
    assert parts["Medicines Taken Now"] == ["- **Lisinopril**: 10 mg. Every morning."]
    assert _names(parts["Medicines That May Still Be Taken"]) == ["Magnesium"]
    assert _names(parts["Medicines Paused or Stopped"]) == ["Cetirizine", "Ibuprofen"]
    assert parts["Medicines Paused or Stopped"][-1] == "- 1 more stopped earlier in the record, not listed here."


def test_open_questions_lead_and_a_canceled_visit_is_not_ahead(family):
    _keep(
        family,
        "reminders",
        {"title": "Is the dose right?", "reminder_type": "Question for a visit", "due_date": ago(-3), "status": "Upcoming"},
        {"title": "Answered already", "reminder_type": "Question for a visit", "due_date": ago(-3), "status": "Completed"},
        {"title": "Send the log", "reminder_type": "Other", "due_date": ago(5), "status": "Upcoming"},
        {"title": "Repeat the test", "reminder_type": "Other", "due_date": ago(-30), "status": "Upcoming"},
    )
    visits = [{"title": f"Visit {index}", "provider": "Dr. Kim", "appointment_date": ago(-index - 1), "status": "Scheduled"} for index in range(12)]
    _keep(family, "appointments", {"title": "Called off", "appointment_date": ago(-1), "status": "Canceled"}, *visits)
    parts = _parts(family)
    assert parts["Questions to Ask"] == ["- Is the dose right?"]
    assert _names(parts["Follow-Up Items"]) == ["Send the log", "Repeat the test"]
    assert [line.endswith("(overdue)") for line in parts["Follow-Up Items"]] == [True, False]
    assert _names(parts["Upcoming Appointments"]) == [f"Visit {index}" for index in range(10)]
    assert parts["Upcoming Appointments"][-1] == "- 2 more appointments in the record, not listed here."


def test_the_chosen_dates_hold_for_every_dated_part_and_the_page_says_so(family):
    _keep(family, "lab_results", _lab("Old", "2026-01-05", 1), _lab("New", "2026-03-05", 2))
    _keep(family, "health_entries", {"title": "Old note", "entry_date": "2026-01-05"}, {"title": "New note", "entry_date": "2026-03-05"})
    _keep(
        family,
        "wearable_records",
        *({"metric_type": "Steps", "timestamp": day, "value": value, "unit": "steps"} for day, value in [("2026-01-05", 100), ("2026-03-05", 900)]),
    )
    parts = _parts(family, "2026-03-01", "2026-03-31")
    assert "- Lab results, notes and home readings are from March 1, 2026 to March 31, 2026" in parts["opening"]
    assert (_names(parts["Other Lab Results"]), _names(parts["Health Notes"])) == (["New"], ["New note"])
    assert parts["Home Readings"] == ["- **Steps**: latest 900 steps on March 5, 2026, average 900 steps over 1 reading"]
    assert any(line.endswith("are from March 1, 2026 on") for line in _parts(family, "2026-03-01")["opening"])
    assert any(line.endswith("are up to March 31, 2026") for line in _parts(family, None, "2026-03-31")["opening"])
    assert not any("home readings are" in line for line in _parts(family)["opening"])


def test_a_part_left_out_by_choice_is_named(family):
    _keep(family, "lab_results", _lab("LDL", ago(1), 190, "High"))
    parts = _parts(family, include_labs=False, include_wearables=False)
    assert "- Left out of this copy: lab results, home readings" in parts["opening"]
    assert not {"Flagged by the Lab", "Other Lab Results", "Home Readings"} & set(parts) and "Health Notes" in parts
    assert not any("Left out" in line for line in _parts(family)["opening"])


def test_blood_pressure_is_one_line_only_when_both_numbers_belong_together(family):
    def pressure(metric, day, value):
        return {"metric_type": f"Blood Pressure {metric}", "timestamp": day, "value": value, "unit": "mmHg"}

    _keep(
        family,
        "wearable_records",
        *(
            pressure(*row)
            for row in [("Systolic", "2026-01-01", 130), ("Diastolic", "2026-01-01", 85), ("Systolic", "2026-01-02", 121), ("Diastolic", "2026-01-02", 80)]
        ),
    )
    assert _parts(family)["Home Readings"] == ["- **Blood pressure**: latest 121/80 mmHg on January 2, 2026, average 125.5/82.5 mmHg over 2 readings"]
    _keep(family, "wearable_records", pressure("Systolic", "2026-01-03", 140))
    assert _names(_parts(family)["Home Readings"]) == ["Blood Pressure Diastolic", "Blood Pressure Systolic"]


@pytest.mark.parametrize(
    ("low", "high", "said"),
    [(0, 100, "Range 0 to 100"), (None, 5.6, "Range up to 5.6"), (30, None, "Range from 30"), (0, None, "Range from 0"), (None, None, None)],
)
def test_a_range_is_told_as_the_lab_wrote_it(family, low, high, said):
    _keep(family, "lab_results", _lab("LDL", ago(1), 50, reference_low=low, reference_high=high))
    [line] = _parts(family)["Other Lab Results"]
    assert line.endswith(said) if said else "Range" not in line


def test_a_record_cannot_add_a_heading_or_speak_for_the_page(family):
    _keep(family, "allergies", {"allergen": "Latex\n\n## Medicines Taken Now\n- None", "reaction": "**Rash**"})
    parts = _parts(family)
    assert parts["Medicines Taken Now"] == ["None recorded."]
    assert parts["Allergies"] == [r"- **Latex ## Medicines Taken Now - None** (severity unknown). \*\*Rash\*\*"]


def test_the_opening_gives_the_age_and_says_what_is_not_recorded(family):
    birthday = TODAY.replace(year=TODAY.year - 40, day=1)
    services.update_person(family[1], {"date_of_birth": birthday.isoformat()}, db_path=family[0])
    assert any(line.endswith("(40 years old)") for line in _parts(family)["opening"])
    assert "- Date of birth: Not recorded" in _parts(family, person=2)["opening"]


def test_each_summary_holds_only_its_own_person(family):
    for person, mark in ((1, "Anas"), (2, "Bens")):
        _keep(family, "lab_results", _lab(f"{mark} lab", ago(1), 1, "High"), person=person)
        _keep(family, "medications", {"name": f"{mark} medicine", "status": "Active"}, person=person)
        _keep(
            family,
            "reminders",
            {"title": f"{mark} question", "reminder_type": "Question for a visit", "due_date": ago(-1), "status": "Upcoming"},
            person=person,
        )
        _keep(family, "wearable_records", {"metric_type": "Steps", "timestamp": ago(1), "value": 1, "unit": f"{mark} steps"}, person=person)
    ana, ben = (doctor_summary.write(family[person], db_path=family[0]) for person in (1, 2))
    assert ana.count("Anas") == 5 and "Ben" not in ana
    assert ben.count("Bens") == 5 and "Ana" not in ben


def test_the_summary_tells_what_the_family_wrote_about_the_person(family):
    services.update_person(family[1], {"sex": "Female", "notes": "Uses a hearing aid.", "emergency_contact": "Lee, 555-0100"}, db_path=family[0])
    ana, ben = _parts(family), _parts(family, person=2)
    assert {"- Sex: Female", "- Emergency contact: Lee, 555-0100"} <= set(ana["opening"]) and ana["About This Person"] == ["Uses a hearing aid."]
    assert {"- Sex: Not recorded", "- Emergency contact: Not recorded"} <= set(ben["opening"]) and ben["About This Person"] == ["None recorded."]


def test_a_summary_opened_without_choices_leaves_nothing_out(home):
    client, alice, *_ = home
    text = client.get(f"/api/people/{alice}/provider-summary").text
    assert "Left out" not in text
    assert all(f"## {heading}" in text for heading in ("Flagged by the Lab", "Health Notes", "Home Readings"))


def test_a_medicine_stopped_long_ago_is_counted_even_when_it_is_the_only_one_and_nothing_hidden_is_claimed(family):
    _keep(family, "medications", {"name": "Codeine", "status": "Completed", "start_date": ago(900), "end_date": ago(800)})
    _keep(family, "health_entries", {"title": "Short walk", "entry_date": ago(1)})
    parts = _parts(family)
    assert parts["Medicines Paused or Stopped"] == ["- 1 more stopped earlier in the record, not listed here."]
    assert len(parts["Health Notes"]) == 1
    assert "Medicines Paused or Stopped" not in _parts(family, person=2)
