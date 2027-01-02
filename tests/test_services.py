from __future__ import annotations

from datetime import date, timedelta
from io import StringIO

import pytest

import db
import imports_exports
import services
import validation

DAY = date(2026, 3, 4)


@pytest.mark.parametrize(
    ("written", "seconds"),
    [
        ("", 0),
        ("T00:00:01", 1),
        ("T08:30:15", 30_615),
        ("T23:59:59", 86_399),
        (" 12:15 AM", 900),
        (" 1:05 am", 3_900),
        (" 11:59 a.m.", 43_140),
        (" 12:15 pm", 44_100),
        (" 1:05 pm", 47_100),
        (" 12:59:59 PM", 46_799),
        ("T24:00", 0),
        ("T08:60", 0),
        ("T08:30:60", 0),
        (" 13:00 pm", 0),
        (" 0:30 am", 0),
        (" morning", 0),
    ],
)
def test_a_reading_is_placed_at_the_time_it_was_written(written, seconds):
    assert services.moment_of(f"2026-03-04{written}") == (DAY, seconds)


def test_an_unreadable_day_has_no_moment():
    assert [services.moment_of(written) for written in (None, "", "04.03.2026 08:30")] == [None, None, None]


@pytest.fixture
def home(tmp_path):
    path = tmp_path / "phr.db"
    db.init_db(path)
    return path, *(db.create_person({"name": name}, db_path=path) for name in ("Ana", "Ben"))


def test_reminders_are_overdue_or_due_within_a_week_and_never_both(home):
    path, ana, ben = home
    days = (-30, -1, 0, 1, 7, 8)
    for person, name in ((ana, "Ana"), (ben, "Ben")):
        for day in reversed(days):
            due = (date.today() + timedelta(days=day)).isoformat()
            services.create_item("reminders", person, {"title": f"{name} {day}", "reminder_type": "Refill", "due_date": due}, db_path=path)
    for status in ("Completed", "Dismissed"):
        done = {"title": status, "reminder_type": "Refill", "due_date": date.today().isoformat(), "status": status}
        services.create_item("reminders", ana, done, db_path=path)
    assert [row["title"] for row in services.overdue_reminders(ana, db_path=path)] == ["Ana -30", "Ana -1"]
    assert [row["title"] for row in services.due_soon_reminders(ana, db_path=path)] == ["Ana 0", "Ana 1", "Ana 7"]


def test_the_next_visit_comes_first_and_past_visits_are_left_out(home):
    path, ana, ben = home
    for person, days in ((ana, (40, -1, 0, 3)), (ben, (1,))):
        for day in days:
            when = (date.today() + timedelta(days=day)).isoformat()
            services.create_item("appointments", person, {"title": f"in {day}", "appointment_date": when}, db_path=path)
    assert [row["title"] for row in services.upcoming_appointments(ana, db_path=path)] == ["in 0", "in 3", "in 40"]


def test_a_medicine_is_taken_through_its_last_day_unless_its_status_says_otherwise(home):
    path, ana, _ = home
    today = date.today()
    for name, ended, status in (("Last day", 0, ""), ("Over", -1, ""), ("Kept on", -1, "Active"), ("Stopped", 5, "Stopped"), ("No end", None, "")):
        end = (today + timedelta(days=ended)).isoformat() if ended is not None else ""
        db.create_record("medications", {"person_id": ana, "name": name, "end_date": end, "status": status}, db_path=path)
    assert [row["name"] for row in services.active_medications(ana, db_path=path)] == ["Kept on", "Last day", "No end"]


def test_results_since_a_day_keep_the_newest_first(home):
    path, ana, ben = home
    for person, days in ((ana, ("2026-01-12", "2026-01-20", "2026-01-11")), (ben, ("2026-01-15",))):
        for day in days:
            services.create_item("lab_results", person, {"test_name": "LDL", "lab_date": day, "flag": "High"}, db_path=path)
    found = services.filter_labs(ana, start_date="2026-01-12", db_path=path)
    assert [row["lab_date"] for row in found] == ["2026-01-20", "2026-01-12"]


def test_the_emergency_card_says_what_an_allergy_does_and_what_is_not_known(home):
    path, ana, ben = home
    services.create_item("allergies", ana, {"allergen": "Penicillin", "reaction": "Throat swelling", "severity": "Severe"}, db_path=path)
    services.create_item("allergies", ana, {"allergen": "Latex"}, db_path=path)
    services.create_item("allergies", ben, {"allergen": "Peanuts"}, db_path=path)
    card = services.generate_emergency_snapshot(ana, db_path=path).split("## Allergies\n")[1].split("\n\n")[0]
    assert card.splitlines() == ["- Penicillin: Throat swelling (Severe)", "- Latex: reaction not recorded (severity unknown)"]


def test_two_results_or_readings_of_one_moment_are_settled_by_the_one_added_last():
    rows = [
        {"id": number, "test_name": "A1c", "lab_date": "2026-01-01", "metric_type": "Weight", "value": number, "timestamp": "2026-01-01 8:00 am"}
        for number in (1, 2, 3)
    ]
    undated = [{"id": number, "test_name": "TSH", "lab_date": "someday"} for number in (4, 5)]
    for order in (1, -1):
        assert [row["id"] for row in services.newest_of_each_test([*undated, *rows][::order])] == [3, 5, 4]
        assert [row["id"] for row in services.in_latest_unit(rows[::order])] == [3, 2, 1]


def test_an_average_is_shown_to_two_places():
    rows = [{"id": number, "metric_type": "Sleep", "value": value, "timestamp": f"2026-01-0{number}"} for number, value in ((1, 7), (2, 7), (3, 8))]
    assert [summary["average"] for summary in services.summaries_of(rows)] == [7.33]


def test_readings_of_the_last_day_asked_for_are_included_and_later_ones_are_not(home):
    path, ana, ben = home
    times = ("2026-01-04T23:59:00", "2026-01-05", "2026-01-05T00:00:00", "2026-01-05T23:59:59", "2026-01-06", "2026-01-06T00:00:00")
    for person in (ana, ben):
        for taken in times:
            services.create_item("wearable_records", person, {"metric_type": "Steps", "value": person, "timestamp": taken}, db_path=path)
    chosen = services.date_filter("timestamp", "2026-01-05", "2026-01-05")
    rows = services.list_items("wearable_records", ana, chosen, "timestamp", descending=False, db_path=path)
    assert [(row["timestamp"], row["value"]) for row in rows] == [(taken, ana) for taken in times[1:4]]


@pytest.mark.parametrize(
    ("written", "kept"),
    [("20260107", "2026-01-07"), ("2026-W02-3", "2026-01-07"), ("2026-01-07 8:00 am", "2026-01-07 8:00 am"), ("2026-01-07T08:00:00Z", "2026-01-07T08:00:00Z")],
)
def test_a_reading_is_in_its_own_month_however_its_day_was_written(home, written, kept):
    path, ana, _ = home
    data = {"metric_type": "Steps", "value": 300, "timestamp": written}
    assert validation.validate_wearable(data) == []
    services.create_item("wearable_records", ana, validation.clean_payload("wearable_records", data), db_path=path)
    imports_exports.import_wearables_csv(StringIO(f"metric_type,value,timestamp\nSteps,300,{written}\n"), ana, db_path=path)
    found = [
        services.list_items("wearable_records", ana, services.date_filter("timestamp", *days), db_path=path)
        for days in (("2026-01-01", "2026-01-31"), ("2026-02-01", "2026-12-31"))
    ]
    assert [[row["timestamp"] for row in rows] for rows in found] == [[kept, kept], []]
