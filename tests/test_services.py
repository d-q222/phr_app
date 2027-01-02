from __future__ import annotations

from datetime import date, timedelta

import pytest

import db
import services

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
