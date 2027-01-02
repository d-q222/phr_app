from __future__ import annotations

from datetime import date, timedelta

import pytest

import db
import services
import visit_services
from backend.demo import create_demo_database
from tests.test_records_api import url

QUESTION = "Is the dose still right?"


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def book(client, person, offset, **more):
    data = {"appointment_date": day(offset), "title": "Consult", "provider": "Dr. Patel", "status": "Scheduled"}
    return client.post(url(person, "appointments"), json=data | more).json()["id"]


def add(client, person, table, **data):
    answer = client.post(url(person, table), json=data)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def lab(client, person, name, value, offset, flag="Normal"):
    return add(client, person, "lab_results", test_name=name, result_value=value, unit="mg/dL", lab_date=day(offset), flag=flag)


def home_of(client, person):
    return client.get(f"/api/people/{person}/home").json()


def visit_url(person, visit, rest=""):
    return f"/api/people/{person}/visits/{visit}{rest}"


def ask(client, person, visit, text=QUESTION):
    return client.post(visit_url(person, visit, "/questions"), json={"text": text})


def asked(folder):
    return [question["text"] for question in folder["questions"]]


def test_the_next_visit_is_the_soonest_one_still_ahead(home):
    client, alice, bob, _ = home
    assert home_of(client, alice)["folder"] is None
    book(client, alice, 1, status="Canceled")
    book(client, alice, -3, status="Completed")
    later = book(client, alice, 20)
    soon = book(client, alice, 5, status="")
    found = home_of(client, alice)
    assert (found["folder"]["visit"]["id"], found["folder"]["days_away"]) == (soon, 5)
    assert [visit["id"] for visit in found["later_visits"]] == [later]
    assert home_of(client, bob)["folder"] is None


def test_a_sheet_goes_in_once_and_comes_out(home):
    client, alice, bob, db_path = home
    visit = book(client, alice, 5)
    path = visit_url(alice, visit, "/sheets/medicines")
    for _ in range(2):
        packed = client.put(path, json={"packed": True}).json()
        assert [sheet["packed"] for sheet in packed["sheets"] if sheet["id"] == "medicines"] == [True]
    assert len(services.list_items("reminders", alice, db_path=db_path)) == 1
    assert home_of(client, alice)["to_do"] == []
    assert services.list_items("reminders", bob, db_path=db_path) == []
    assert not client.put(path, json={"packed": False}).json()["sheets"][0]["packed"]
    assert services.list_items("reminders", alice, db_path=db_path) == []
    assert client.put(visit_url(alice, visit, "/sheets/secrets"), json={"packed": True}).status_code == 422


def test_nobody_reaches_another_persons_visit(home):
    client, alice, bob, db_path = home
    theirs = book(client, bob, 5)
    before = db.export_all_tables(db_path=db_path)
    for visit in (theirs, 9_999):
        answers = [
            client.get(visit_url(alice, visit)),
            client.put(visit_url(alice, visit, "/sheets/medicines"), json={"packed": True}),
            ask(client, alice, visit),
        ]
        assert [(answer.status_code, answer.json()) for answer in answers] == [(404, {"detail": "Not found"})] * 3
    assert db.export_all_tables(db_path=db_path) == before


def test_a_question_is_kept_for_its_visit_and_is_no_chore(home):
    client, alice, bob, _ = home
    first, second = book(client, alice, 5), book(client, alice, 9)
    book(client, bob, 5)
    assert asked(ask(client, alice, second, f"  {QUESTION} ").json()) == [QUESTION]
    assert asked(ask(client, alice, second).json()) == [QUESTION]
    assert asked(client.get(visit_url(alice, first)).json()) == []
    found = home_of(client, alice)
    assert found["to_do"] == found["left_questions"] == []
    assert QUESTION not in client.get(f"/api/people/{bob}/home").text
    for text in ("", "   ", "x" * 501):
        assert ask(client, alice, second, text).status_code == 422


def test_a_moved_visit_keeps_its_questions(home):
    client, alice, *_ = home
    visit = book(client, alice, 5)
    ask(client, alice, visit)
    client.patch(url(alice, "appointments", visit), json={"appointment_date": day(12)})
    assert asked(home_of(client, alice)["folder"]) == [QUESTION]
    client.patch(url(alice, "appointments", visit), json={"status": "Canceled"})
    [left] = home_of(client, alice)["left_questions"]
    assert left["visit"] is None and asked(left) == [QUESTION]
    book(client, alice, 30)
    assert asked(home_of(client, alice)["folder"]) == [QUESTION]


def test_questions_from_a_visit_that_is_over_wait_for_an_answer(home):
    client, alice, *_ = home
    visit = book(client, alice, 0)
    question = ask(client, alice, visit).json()["questions"][0]["id"]
    assert home_of(client, alice)["left_questions"] == []
    client.patch(url(alice, "appointments", visit), json={"status": "Completed"})
    [left] = home_of(client, alice)["left_questions"]
    assert left["visit"]["id"] == visit and asked(left) == [QUESTION]
    client.patch(url(alice, "reminders", question), json={"status": "Completed", "notes": "Yes, keep it."})
    assert home_of(client, alice)["left_questions"] == []


def test_the_folder_covers_the_time_since_the_same_doctor(home):
    client, alice, *_ = home
    book(client, alice, -40, provider="dr. patel ", status="Completed")
    book(client, alice, -2, provider="Dr. Lee", status="Completed")
    for offset in (-60, -41, -40, -10):
        add(client, alice, "health_entries", entry_date=day(offset), title=f"Note {offset}")
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    assert folder["since"] == day(-40) and folder["since_last_visit"]
    sheets = {sheet["id"]: sheet for sheet in folder["sheets"]}
    assert [line["name"] for line in sheets["notes"]["groups"][0]["lines"]] == ["Note -10", "Note -40"]
    other = client.get(visit_url(alice, book(client, alice, 6, provider="")))
    assert other.json()["since"] == day(-182) and not other.json()["since_last_visit"]


def test_an_old_flag_stays_in_the_folder_beside_the_newest_result(home):
    client, alice, *_ = home
    lab(client, alice, "Potassium", "6.2", -400, "Critical")
    lab(client, alice, "potassium", "4.7", -20)
    lab(client, alice, "LDL", "150", -20, "High")
    found = home_of(client, alice)
    assert [(item["test"], item["current"], item["flagged"]["flag"]) for item in found["flags"]] == [("LDL", True, "High"), ("potassium", False, "Critical")]
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    results = next(sheet for sheet in folder["sheets"] if sheet["id"] == "results")
    assert [(line["name"], line["flag"]) for line in results["groups"][1]["lines"]] == [("Potassium", "Critical")]
    assert results["summary"] == "2 results, 1 flagged by the lab"


def test_changes_compare_only_numbers_that_can_be_compared(home):
    client, alice, *_ = home
    for name, values in {"LDL": ("146", "106"), "Troponin": ("<0.01", "0.04"), "Strep": ("Negative", "Positive"), "Once": ("5",)}.items():
        for index, value in enumerate(values):
            lab(client, alice, name, value, index * 30 - 60)
    lab(client, alice, "Glucose", "5.5", -9)
    add(client, alice, "lab_results", test_name="Glucose", result_value="99", unit="mmol/L", lab_date=day(-3))
    [change] = home_of(client, alice)["changes"]
    assert (change["name"], change["first"], change["latest"], change["difference"], change["count"]) == ("LDL", "146", "106", -40, 2)


def test_blood_pressure_is_one_reading_of_two_numbers(home):
    client, alice, *_ = home
    for moment, upper, lower in ((day(-9), 138, 88), (day(-1), 122, 78)):
        for metric, value in (("Systolic", upper), ("Diastolic", lower)):
            add(client, alice, "wearable_records", metric_type=f"Blood Pressure {metric}", value=value, unit="mmHg", timestamp=f"{moment}T08:00:00")
    add(client, alice, "wearable_records", metric_type="Blood Pressure Diastolic", value=70, unit="mmHg", timestamp=f"{day(0)}T08:00:00")
    found = home_of(client, alice)
    [change] = found["changes"]
    assert (change["name"], change["first"], change["latest"], change["difference"]) == ("Blood pressure", "138/88", "122/78", None)
    assert [item["text"] for item in found["days"][-1]["items"]] == ["Blood Pressure Diastolic 70 mmHg"]
    assert "What do you see in my home blood pressure readings?" in client.get(visit_url(alice, book(client, alice, 5))).json()["suggestions"]


def test_suggested_questions_come_from_the_records_and_say_whose(home):
    client, alice, _, db_path = home
    lab(client, alice, "LDL", "150", -20, "High")
    lab(client, alice, "Sodium", "140", -20)
    visit = book(client, alice, 5)
    [mine] = client.get(visit_url(alice, visit)).json()["suggestions"]
    assert mine.startswith("My LDL was 150 mg/dL on ") and mine.endswith("the lab flagged it High. What does that mean for me?")
    assert ask(client, alice, visit, mine).json()["suggestions"] == []
    services.update_person(alice, {"relationship": "Child"}, db_path=db_path)
    [hers] = client.get(visit_url(alice, visit)).json()["suggestions"]
    assert hers.startswith("Alice's LDL was ") and hers.endswith("mean for Alice?")


def test_an_unclear_medicine_is_not_called_taken_or_stopped(home):
    client, alice, *_ = home
    add(client, alice, "medications", name="Zinc", status="Unknown")
    add(client, alice, "medications", name="Lisinopril", status="Active")
    sheet = client.get(visit_url(alice, book(client, alice, 5))).json()["sheets"][0]
    assert {group["heading"]: [line["name"] for line in group["lines"]] for group in sheet["groups"]} == {
        "Taking now": ["Lisinopril"],
        "The record does not say if these are still taken": ["Zinc"],
        "Allergies": ["Penicillin"],
    }


@pytest.mark.sqlite_only
def test_odd_old_records_do_not_break_home(home):
    client, alice, _, db_path = home
    rows = {
        "appointments": {"title": "Odd", "appointment_date": "someday"},
        "lab_results": {"test_name": "Odd", "lab_date": "spring", "result_value": None, "flag": "HH"},
        "wearable_records": {"metric_type": "Steps", "value": "many", "timestamp": "later"},
        "health_entries": {"title": "Odd", "entry_date": "once", "severity": "bad"},
        "reminders": {"title": "Odd", "reminder_type": visit_services.QUESTION, "due_date": "soon"},
        "medications": {"name": "Odd", "end_date": "then", "status": "Stopped"},
    }
    for table, data in rows.items():
        services.create_item(table, alice, data, db_path=db_path)
    found = home_of(client, alice)
    assert found["folder"] is None and found["days"] == [] and asked(found["left_questions"][0]) == ["Odd"]
    assert [item["flagged"]["flag"] for item in found["flags"]] == ["HH"]
    assert client.get(visit_url(alice, book(client, alice, 5))).status_code == 200


@pytest.mark.sqlite_only
def test_the_demo_shows_a_full_folder(tmp_path):
    path = create_demo_database(tmp_path)
    found = visit_services.home(1, path)
    assert found["folder"]["days_away"] == 5
    assert [sheet["id"] for sheet in found["folder"]["sheets"]] == list(visit_services.SHEETS)
    assert len(found["folder"]["suggestions"]) >= 4
    assert len(found["days"]) > 10 and found["changes"] and found["flags"]


def test_the_medicines_sheet_says_what_each_date_means_and_leaves_out_unknown(home):
    client, alice, *_ = home
    for medicine in (
        {"name": "Metformin", "dose": "500 mg", "frequency": "Unknown", "start_date": "2020-04-05", "status": "Active"},
        {"name": "Ibuprofen", "dose": "400 mg", "end_date": day(-3), "status": "Stopped"},
        {"name": "Magnesium", "dose": "Unknown", "status": "Unknown"},
    ):
        client.post(url(alice, "medications"), json=medicine)
    sheets = client.get(visit_url(alice, book(client, alice, 5))).json()["sheets"]
    [medicines] = [sheet for sheet in sheets if sheet["id"] == "medicines"]
    [now], [unclear], [ended], *_ = (group["lines"] for group in medicines["groups"])
    assert now["detail"] == "500 mg, since April 5, 2020"
    assert unclear["detail"] == ""
    assert ended["detail"].startswith("Stopped, 400 mg, until ")


def test_changes_lead_with_what_the_lab_flagged_and_skip_unnamed_readings(home):
    client, alice, *_ = home
    for test, flag, values in (("Vitamin D", "Normal", (10, 90)), ("LDL", "High", (110, 106))):
        for offset, value in zip((-20, -2), values, strict=True):
            client.post(url(alice, "lab_results"), json={"test_name": test, "numeric_value": value, "unit": "u", "flag": flag, "lab_date": day(offset)})
    for metric in ("Other", "Steps"):
        for offset, value in ((-20, 1), (-2, 9000)):
            client.post(url(alice, "wearable_records"), json={"metric_type": metric, "value": value, "unit": "steps", "timestamp": day(offset)})
    assert [change["name"] for change in home_of(client, alice)["changes"]] == ["LDL", "Vitamin D", "Steps"]


def sheet_of(folder, sheet_id):
    return next((sheet for sheet in folder["sheets"] if sheet["id"] == sheet_id), None)


def lines_under(sheet, heading):
    return next((group["lines"] for group in sheet["groups"] if group["heading"] == heading), [])


def pressure(client, person, upper, lower, when):
    for metric, value in (("Systolic", upper), ("Diastolic", lower)):
        add(client, person, "wearable_records", metric_type=f"Blood Pressure {metric}", value=value, unit="mmHg", timestamp=when)


def test_two_pressures_written_for_one_day_are_never_mixed(home):
    client, alice, _, _ = home
    visit = book(client, alice, 5)
    pressure(client, alice, 150, 95, day(-2))
    pressure(client, alice, 118, 76, day(-2))
    pressure(client, alice, 131, 84, day(-1))
    sheet = sheet_of(client.get(visit_url(alice, visit)).json(), "readings")
    shown = {group["heading"]: sorted(line["detail"] for line in group["lines"]) for group in sheet["groups"]}
    assert shown == {
        "Blood pressure (mmHg)": ["131/84"],
        "Blood Pressure Systolic (mmHg)": ["118", "150"],
        "Blood Pressure Diastolic (mmHg)": ["76", "95"],
    }


@pytest.mark.parametrize("status", ["Canceled", "Missed", "Scheduled"])
def test_another_doctors_visit_that_day_does_not_shorten_the_folder(home, status):
    client, alice, _, _ = home
    book(client, alice, -3, provider="Dr. Kim", status="Completed")
    book(client, alice, -3, status=status)
    add(client, alice, "health_entries", entry_date=day(-20), title="Chest tightness", severity=8)
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    assert (folder["since_last_visit"], folder["since"]) == (False, day(-182))
    assert sheet_of(folder, "notes")["groups"][0]["lines"][0]["name"] == "Chest tightness"


def test_a_record_with_only_an_allergy_is_not_called_empty(home):
    client, *_ = home
    new, other = (client.post("/api/people", json={"name": name}).json()["id"] for name in ("New", "Other"))
    assert home_of(client, new)["has_records"] is False
    add(client, new, "allergies", allergen="Penicillin", severity="Severe")
    assert (home_of(client, new)["has_records"], home_of(client, other)["has_records"]) == (True, False)


def test_the_medicines_sheet_shows_a_passed_end_date_and_every_paused_medicine(home):
    client, alice, _, _ = home
    visit = book(client, alice, 5)
    add(client, alice, "medications", name="Amoxicillin", status="Active", start_date="2020-01-02", end_date="2020-01-12")
    add(client, alice, "medications", name="Methotrexate", status="Paused", end_date="2020-03-04")
    add(client, alice, "medications", name="Old one", status="Stopped", end_date="2020-03-04")
    sheet = sheet_of(client.get(visit_url(alice, visit)).json(), "medicines")
    assert [line["detail"] for line in lines_under(sheet, "Taking now")] == ["since January 2, 2020, until January 12, 2020"]
    assert [line["name"] for line in lines_under(sheet, "Paused or stopped")] == ["Methotrexate"]


def move(client, person, visit, **data):
    assert client.patch(url(person, "appointments") + f"/{visit}", json=data).status_code == 200


def test_a_moved_visit_takes_its_own_folder_with_it(home):
    client, alice, bob, _ = home
    patel, kim = book(client, alice, 5), book(client, alice, 3, provider="Dr. Kim")
    other = book(client, bob, 3)
    lab(client, alice, "LDL", "106", -3)
    ask(client, alice, kim)
    ask(client, bob, other)
    client.put(visit_url(alice, kim, "/sheets/results"), json={"packed": True})
    move(client, alice, kim, appointment_date=day(9))
    moved = client.get(visit_url(alice, kim)).json()
    assert (asked(moved), sheet_of(moved, "results")["packed"]) == ([QUESTION], True)
    left = client.get(visit_url(alice, patel)).json()
    assert (asked(left), sheet_of(left, "results")["packed"]) == ([], False)
    assert asked(client.get(visit_url(bob, other)).json()) == [QUESTION]
    move(client, alice, kim, appointment_date=day(-1), status="Completed")
    waiting = home_of(client, alice)["left_questions"]
    assert [(item["visit"]["id"], [question["text"] for question in item["questions"]]) for item in waiting] == [(kim, [QUESTION])]


def test_two_visits_on_one_day_keep_what_they_share_when_one_moves(home):
    client, alice, _, _ = home
    stays, goes = book(client, alice, 5), book(client, alice, 5, provider="Dr. Kim")
    ask(client, alice, stays)
    move(client, alice, goes, appointment_date=day(9))
    assert asked(client.get(visit_url(alice, stays)).json()) == [QUESTION]


def test_an_earlier_critical_result_shows_beside_a_flag_that_is_current(home):
    client, alice, _, _ = home
    lab(client, alice, "Potassium", "6.4", -30, flag="Critical")
    lab(client, alice, "Potassium", "5.3", -2, flag="High")
    assert [(item["current"], item["flagged"]["flag"]) for item in home_of(client, alice)["flags"]] == [(True, "High"), (False, "Critical")]


def test_an_older_pressure_is_not_called_the_newest(home):
    client, alice, _, _ = home
    pressure(client, alice, 138, 88, day(-30))
    pressure(client, alice, 122, 78, day(-20))
    assert [change["latest"] for change in home_of(client, alice)["changes"]] == ["122/78"]
    pressure(client, alice, 182, 112, day(-1))
    pressure(client, alice, 176, 108, day(-1))
    assert home_of(client, alice)["changes"] == []


def test_dates_in_the_folder_always_carry_their_year(home):
    client, alice, _, _ = home
    recent = date.today() - timedelta(days=3)
    written = f"{recent:%B} {recent.day}, {recent.year}"
    add(client, alice, "medications", name="Metformin", status="Active", start_date=recent.isoformat())
    lab(client, alice, "LDL", "160", -3, flag="High")
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    assert lines_under(sheet_of(folder, "medicines"), "Taking now")[0]["detail"] == f"since {written}"
    assert f"on {written}, and the lab flagged it High" in " ".join(folder["suggestions"])


def test_home_counts_only_this_persons_medicines_and_allergies(home):
    client, alice, bob, _ = home
    before = {person: home_of(client, person) for person in (alice, bob)}
    add(client, alice, "medications", name="Taken", status="Active")
    add(client, alice, "medications", name="Ended", status="Stopped")
    add(client, alice, "allergies", allergen="Cashew")
    after = {person: home_of(client, person) for person in (alice, bob)}
    assert [after[alice][key] - before[alice][key] for key in ("medicines_now", "allergies")] == [1, 1]
    assert [after[bob][key] - before[bob][key] for key in ("medicines_now", "allergies")] == [0, 0]


def test_a_question_from_a_visit_nobody_closed_waits_for_an_answer(home):
    client, alice, *_ = home
    visit = book(client, alice, -1)
    ask(client, alice, visit)
    book(client, alice, 5)
    [left] = home_of(client, alice)["left_questions"]
    assert left["visit"]["id"] == visit and asked(left) == [QUESTION]


def test_a_moved_visit_leaves_other_errands_and_answered_questions_on_their_day(home):
    client, alice, _, db_path = home
    visit = book(client, alice, 5)
    add(client, alice, "reminders", reminder_type="Other", title="Pick up glasses", due_date=day(5), status="Upcoming")
    add(client, alice, "reminders", reminder_type=visit_services.QUESTION, title="Answered", due_date=day(5), status="Completed")
    ask(client, alice, visit)
    move(client, alice, visit, appointment_date=day(9))
    dates = {row["title"]: row["due_date"] for row in services.list_items("reminders", alice, db_path=db_path)}
    assert dates == {"Pick up glasses": day(5), "Answered": day(5), QUESTION: day(9)}


def test_a_moved_visit_leaves_what_someone_wrote_to_prepare_on_its_day(home):
    client, alice, _, db_path = home
    visit = book(client, alice, 5)
    add(client, alice, "reminders", reminder_type=visit_services.PREPARED, title="Eat nothing from 8 pm", due_date=day(4), status="Upcoming")
    add(client, alice, "reminders", reminder_type=visit_services.PREPARED, title="Bring the insurance card", due_date=day(5), status="Upcoming")
    move(client, alice, visit, appointment_date=day(9))
    dates = {row["title"]: row["due_date"] for row in services.list_items("reminders", alice, db_path=db_path)}
    assert dates == {"Eat nothing from 8 pm": day(4), "Bring the insurance card": day(5)}


def test_the_folder_holds_readings_from_its_first_day_on_and_shows_their_dates(home):
    client, alice, *_ = home
    for offset, steps in ((-183, 1000), (-182, 2000), (-1, 3000)):
        add(client, alice, "wearable_records", metric_type="Steps", value=steps, unit="steps", timestamp=day(offset))
    sheet = sheet_of(client.get(visit_url(alice, book(client, alice, 5))).json(), "readings")
    assert sheet["summary"] == "2 readings of 1 kind"
    assert [(line["date"], line["detail"]) for line in sheet["groups"][0]["lines"]] == [(day(-182), "2000"), (day(-1), "3000")]


def test_only_severe_notes_inside_the_folders_time_become_questions(home):
    client, alice, bob, _ = home
    for title, offset, severity in (("Mild", -5, 6), ("Severe", -5, 7), ("First day", -182, 8), ("Too old", -183, 9), ("No number", -4, None)):
        add(client, alice, "health_entries", title=title, entry_date=day(offset), severity=severity, note=f"{title} at night")
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    assert [text.split('"')[1] for text in folder["suggestions"]] == ["Severe", "First day"]
    lines = sheet_of(folder, "notes")["groups"][0]["lines"]
    assert ("Severe", day(-5), "Severe at night") in [(line["name"], line["date"], line["note"]) for line in lines]
    assert client.get(visit_url(bob, book(client, bob, 5))).json()["suggestions"] == []


def test_an_earlier_critical_result_becomes_a_question_only_inside_the_folders_time_and_when_the_newest_has_no_flag(home):
    client, alice, *_ = home
    for name, first, newest_flag in (("Potassium", -182, "Normal"), ("Sodium", -183, "Normal"), ("Calcium", -60, "High")):
        lab(client, alice, name, "9.9", first, "Critical")
        lab(client, alice, name, "5.5", -2, newest_flag)
    lab(client, alice, "Iron", "9.9", -3, "Critical")
    suggested = client.get(visit_url(alice, book(client, alice, 5))).json()["suggestions"]
    assert [text.split(" was ")[0] for text in suggested] == ["My Iron", "My Calcium", "The Potassium result"]
    assert suggested[2].endswith("Does it need checking again?")


def test_a_critical_flag_is_listed_before_other_current_flags(home):
    client, alice, *_ = home
    for name, flag in (("Albumin", "Low"), ("Potassium", "Critical"), ("LDL", "High")):
        lab(client, alice, name, "9", -2, flag)
    assert next(item["test"] for item in home_of(client, alice)["flags"]) == "Potassium"


def test_a_pair_is_not_called_the_newest_pressure_when_loose_ones_share_its_day(home):
    client, alice, *_ = home
    pressure(client, alice, 138, 88, f"{day(-9)}T08:00:00")
    pressure(client, alice, 122, 78, f"{day(-1)}T08:00:00")
    assert [change["latest"] for change in home_of(client, alice)["changes"]] == ["122/78"]
    for upper, lower in ((182, 112), (176, 108)):
        pressure(client, alice, upper, lower, f"{day(-1)}T18:00:00")
    assert home_of(client, alice)["changes"] == []


def test_changes_lead_with_what_moved_most_for_its_size(home):
    client, alice, *_ = home
    for name, first, last in (("Platelets", "250", "260"), ("TSH", "2", "4"), ("Ferritin", "100", "20")):
        lab(client, alice, name, first, -40)
        lab(client, alice, name, last, -3)
    assert [change["name"] for change in home_of(client, alice)["changes"]] == ["TSH", "Ferritin", "Platelets"]


def test_the_folder_lists_what_ended_and_which_visits_happened_from_its_first_day_to_today(home):
    client, alice, *_ = home
    for offset in (-183, -182, 0):
        add(client, alice, "medications", name=f"Pill {offset}", status="Stopped", end_date=day(offset))
        book(client, alice, offset, title=f"Visit {offset}", provider="Dr. Lee", status="Completed")
    add(client, alice, "medications", name="Course", status="Completed", end_date=day(-4))
    folder = client.get(visit_url(alice, book(client, alice, 5))).json()
    assert {line["name"] for line in lines_under(sheet_of(folder, "medicines"), "Paused or stopped")} == {"Pill -182", "Pill 0", "Course"}
    assert [line["name"] for line in lines_under(sheet_of(folder, "visits"), "Newest first")] == ["Visit 0", "Visit -182"]
    assert [text.split(" was stopped on ")[0] for text in folder["suggestions"]] == ["Pill 0", "Pill -182"]


def test_blood_pressure_is_asked_about_only_when_it_was_measured(home):
    client, alice, *_ = home
    add(client, alice, "wearable_records", metric_type="Steps", value=4000, unit="steps", timestamp=day(-1))
    path = visit_url(alice, book(client, alice, 5))
    assert client.get(path).json()["suggestions"] == []
    pressure(client, alice, 122, 78, day(-1))
    assert client.get(path).json()["suggestions"] == ["What do you see in my home blood pressure readings?"]


@pytest.mark.parametrize(("length", "is_whole"), [(120, True), (121, False)])
def test_a_long_note_is_quoted_whole_or_shortened_and_says_so(home, length, is_whole):
    client, alice, *_ = home
    title = "x" * length
    add(client, alice, "health_entries", title=title, entry_date=day(-1), severity=8)
    [suggested] = client.get(visit_url(alice, book(client, alice, 5))).json()["suggestions"]
    quoted = suggested.split('"')[1]
    assert len(quoted) <= 120
    assert (quoted == title) is is_whole and quoted.endswith("...") is not is_whole


def test_a_question_carried_to_the_next_visit_is_not_also_shown_as_left_over(home):
    client, alice, *_ = home
    called_off = book(client, alice, 5)
    ask(client, alice, called_off)
    client.patch(url(alice, "appointments", called_off), json={"status": "Canceled"})
    book(client, alice, 9)
    found = home_of(client, alice)
    assert (asked(found["folder"]), found["left_questions"]) == ([QUESTION], [])


def test_a_change_is_shown_when_the_flag_changed_but_never_across_units(home):
    client, alice, *_ = home
    lab(client, alice, "LDL", "90", -40, "Normal")
    lab(client, alice, "LDL", "130", -3, "High")
    lab(client, alice, "Glucose", "5.5", -40)
    add(client, alice, "lab_results", test_name="Glucose", result_value="99", unit="mmol/L", lab_date=day(-3), flag="Normal")
    assert [(change["name"], change["flag"]) for change in home_of(client, alice)["changes"]] == [("LDL", "High")]


def test_the_days_on_home_hold_only_visits_that_happened(home):
    client, alice, *_ = home
    for offset, status in ((-6, "Completed"), (-5, "Canceled"), (-4, "Missed"), (-3, "Scheduled")):
        book(client, alice, offset, title=status, status=status)
    assert [(found["date"], [item["text"] for item in found["items"]]) for found in home_of(client, alice)["days"]] == [(day(-6), ["Completed, Dr. Patel"])]


def test_something_due_today_is_not_overdue_yet(home):
    client, alice, *_ = home
    for offset in (-1, 0):
        add(client, alice, "reminders", reminder_type="Other", title=f"Due {offset}", due_date=day(offset), status="Upcoming")
    assert [(row["title"], row["when"]) for row in home_of(client, alice)["to_do"]] == [("Due -1", "overdue"), ("Due 0", "ahead")]


def test_the_days_on_home_keep_the_flag_the_lab_gave(home):
    client, alice, *_ = home
    lab(client, alice, "LDL", "160", -3, "High")
    add(client, alice, "health_entries", title="Slept well", entry_date=day(-3))
    [found] = home_of(client, alice)["days"]
    assert {(item["text"], item["flag"]) for item in found["items"]} == {("LDL 160 mg/dL", "High"), ("Slept well", None)}


def test_a_visit_finished_today_starts_the_next_folder_today(home):
    client, alice, *_ = home
    book(client, alice, 0, status="Completed")
    folder = client.get(visit_url(alice, book(client, alice, 30))).json()
    assert (folder["since"], folder["since_last_visit"]) == (day(0), True)


def test_a_packed_sheet_is_stored_under_the_name_a_person_reads(home):
    client, alice, _, db_path = home
    client.put(visit_url(alice, book(client, alice, 5), "/sheets/medicines"), json={"packed": True})
    assert [row["title"] for row in services.list_items("reminders", alice, db_path=db_path)] == ["In the folder: Medicines and allergies"]


def test_moving_one_visit_leaves_the_questions_of_another_where_they_are(home):
    client, alice, *_ = home
    stays, goes = book(client, alice, 3), book(client, alice, 5)
    ask(client, alice, stays, "Is this normal?")
    ask(client, alice, goes)
    move(client, alice, goes, appointment_date=day(9))
    assert [asked(client.get(visit_url(alice, visit)).json()) for visit in (stays, goes)] == [["Is this normal?"], [QUESTION]]
