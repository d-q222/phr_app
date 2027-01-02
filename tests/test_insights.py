from __future__ import annotations

from datetime import date, timedelta

import pytest

import ai_config
import insights
from tests.test_visits import add, ask, book, day, lab

FOCUSES = list(insights.REPORTS)


def made(client, person, focus, **more):
    answer = client.post(f"/api/people/{person}/insights", json={"focus": [focus] if isinstance(focus, str) else focus} | more)
    assert answer.status_code == 200, answer.text
    return answer.json()


def groups_of(client, person, focus, **more):
    return {group["heading"]: group["lines"] for group in made(client, person, focus, **more)["groups"]}


def names(lines):
    return [line["name"] for line in lines]


@pytest.fixture
def filled(home):
    client, alice, bob, _ = home
    for person, word in ((alice, "Alpha"), (bob, "Bravo")):
        lab(client, person, f"{word} test", "146", -200, "High")
        lab(client, person, f"{word} test", "106", -2, "High")
        lab(client, person, f"{word} old flag", "9", -90, "Critical")
        lab(client, person, f"{word} old flag", "4", -3)
        add(client, person, "medications", name=f"{word} pill", status="Active")
        add(client, person, "allergies", allergen=f"{word} nut")
        add(client, person, "health_entries", title=f"{word} ache", entry_date=day(-5), severity=4, body_system="General")
        add(client, person, "reminders", reminder_type="Lab", title=f"{word} errand", due_date=day(-1), status="Upcoming")
        add(client, person, "reminders", reminder_type="Lab", title=f"{word} later errand", due_date=day(40), status="Upcoming")
        for metric, value in (("Sleep", 7), ("Weight", 160)):
            add(client, person, "wearable_records", metric_type=metric, value=value, unit=word, timestamp=day(-4))
        ask(client, person, book(client, person, 6, title=f"{word} visit"), f"{word} question")
    return client, alice, bob


@pytest.mark.parametrize("focus", FOCUSES)
def test_each_report_covers_one_person(filled, focus):
    client, alice, bob = filled
    for person, word, other in ((alice, "Alpha", "Bravo"), (bob, "Bravo", "Alpha")):
        text = str(made(client, person, focus))
        assert word in text and other not in text


def test_each_choice_gives_its_own_report(filled):
    client, alice, _ = filled
    assert {name: list(groups_of(client, alice, name)) for name in FOCUSES} == {
        "Everything": ["At a glance", "Flagged by the lab", "What has changed", "Missing from the records"],
        "Lab results": ["Flagged by the lab", "Other newest results", "Flagged earlier", "Missing from the records"],
        "Medicines": ["Taking now", "Allergies", "Missing from the records"],
        "Activity and sleep": ["Newest reading of each kind"],
        "Weight": ["Newest weight"],
        "Symptoms": ["By body system", "Newest first"],
        "Next visit": ["The next visit", "Questions already in the folder", "Questions you could ask", "To do before it"],
        "To do": ["Overdue", "Coming up"],
    }


def test_a_flag_and_its_earlier_ones_stay_in_the_lab_report(filled):
    client, alice, _ = filled
    labs = groups_of(client, alice, "Lab results")
    [flagged] = labs["Flagged by the lab"]
    assert (flagged["name"], flagged["detail"], flagged["flag"]) == ("Alpha test", "106 mg/dL", "High")
    assert flagged["note"].startswith("40 mg/dL lower than the first, on ")
    assert {(line["name"], line["flag"]) for line in labs["Flagged earlier"]} == {("Alpha test", "High"), ("Alpha old flag", "Critical")}


def test_a_visit_report_holds_its_questions_and_only_what_is_due_before_it(filled):
    client, alice, _ = filled
    visit = groups_of(client, alice, "Next visit")
    assert [line["detail"] for line in visit["Questions already in the folder"]] == ["Alpha question"]
    assert names(visit["To do before it"]) == ["Alpha errand"]
    assert names(groups_of(client, alice, "To do")["Coming up"]) == ["Alpha later errand"]


def test_dates_limit_a_report(filled):
    client, alice, _ = filled
    recent = groups_of(client, alice, "Lab results", start=day(-30), end=day(0))
    assert "Flagged earlier" not in recent
    assert not recent["Flagged by the lab"][0]["note"]
    assert groups_of(client, alice, "Symptoms", end=day(-6)) == {}


def test_urgent_words_warn_whatever_was_chosen(home):
    client, alice, bob, _ = home
    add(client, alice, "health_entries", title="Chest pain on the stairs", entry_date=day(-1))
    for focus in FOCUSES:
        assert made(client, alice, focus)["warning"] == insights.URGENT_WARNING
        assert made(client, bob, focus)["warning"] is None


def test_a_model_is_sent_only_what_was_chosen(filled, monkeypatch):
    client, alice, _ = filled
    sent = []
    monkeypatch.setattr(ai_config, "complete", lambda messages: sent.append(messages[-1]["content"]) or "Nothing.")
    made(client, alice, "Lab results", use_ai=True)
    made(client, alice, "Medicines", use_ai=True)
    labs, medicines = sent
    assert "Alpha test" in labs and "Alpha pill" not in labs and "Alpha ache" not in labs
    assert "Alpha pill" in medicines and "Alpha nut" in medicines and "Alpha test" not in medicines


def test_several_choices_make_one_report_that_says_nothing_twice(filled):
    client, alice, _ = filled
    both = groups_of(client, alice, ["Lab results", "Medicines", "Lab results"])
    assert list(both) == ["Flagged by the lab", "Other newest results", "Flagged earlier", "Missing from the records", "Taking now", "Allergies"]
    gaps = [groups_of(client, alice, focus)["Missing from the records"] for focus in ("Lab results", "Medicines")]
    assert both["Missing from the records"] == gaps[0] + [line for line in gaps[1] if line not in gaps[0]]
    for wrong in ([], ["Horoscope"]):
        assert client.post(f"/api/people/{alice}/insights", json={"focus": wrong}).status_code == 422


def test_an_ai_report_on_several_choices_sees_only_their_records(filled, monkeypatch):
    client, alice, _ = filled
    sent = []
    monkeypatch.setattr(ai_config, "complete", lambda messages, *_, **__: sent.append(str(messages)) or "")
    made(client, alice, ["Weight", "Medicines"], use_ai=True)
    assert "Alpha pill" in sent[0] and "Alpha nut" in sent[0]
    assert "Alpha ache" not in sent[0] and "Alpha test" not in sent[0] and "Bravo" not in sent[0]


def test_the_counts_at_a_glance_match_the_records(home):
    client, alice, bob, _ = home
    for name, flag in (("LDL", "High"), ("TSH", "Normal"), ("Sodium", "Normal")):
        lab(client, alice, name, "5", -3, flag)
    for title, offset in (("Refill", -2), ("Book eye exam", 10), ("Send form", 20)):
        add(client, alice, "reminders", reminder_type="Other", title=title, due_date=day(offset), status="Upcoming")
    counts = {line["name"]: (line["detail"], line["note"]) for line in groups_of(client, alice, "Everything")["At a glance"]}
    assert (counts["Lab results"], counts["To do"]) == (("3 tests", "1 flagged by the lab"), ("3 open", "1 overdue"))
    assert [(line["name"], line["detail"]) for line in groups_of(client, alice, "To do")["Overdue"]] == [("Refill", "Other")]
    nothing = {line["name"]: (line["detail"], line["note"]) for line in groups_of(client, bob, "Everything")["At a glance"]}
    assert (nothing["Lab results"], nothing["To do"]) == (("0 tests", "None flagged by the lab"), ("Nothing open", None))


def test_a_result_that_did_not_move_is_said_to_be_the_same(home):
    client, alice, *_ = home
    for offset in (-40, -3):
        lab(client, alice, "TSH", "2.1", offset)
    [line] = groups_of(client, alice, "Lab results")["Newest result of each test"]
    first = date.today() - timedelta(days=40)
    assert line["note"] == f"The same as the first, on {first:%B} {first.day}, {first.year}."


def test_the_highest_severity_belongs_to_the_body_system_it_was_written_for(home):
    client, alice, *_ = home
    for title, severity, system in (("Cough", 3, "Respiratory"), ("Wheeze", 5, "Respiratory"), ("Itch", 8, "Skin"), ("Tired", None, None)):
        add(client, alice, "health_entries", title=title, entry_date=day(-5), severity=severity, body_system=system)
    notes = {line["name"]: (line["detail"], line["note"]) for line in groups_of(client, alice, "Symptoms")["By body system"]}
    assert notes == {
        "Respiratory": ("2 notes", "Highest severity recorded: 5 of 10"),
        "Skin": ("1 note", "Highest severity recorded: 8 of 10"),
        "No body system": ("1 note", None),
    }


def test_a_test_with_one_end_of_a_range_is_not_said_to_have_none(home):
    client, alice, *_ = home
    for name, limits in (("LDL", {"reference_high": 100}), ("HDL", {"reference_low": 40}), ("TSH", {})):
        add(client, alice, "lab_results", test_name=name, result_value="50", lab_date=day(-3), **limits)
    assert [(line["name"], line["detail"]) for line in groups_of(client, alice, "Lab results")[insights.GAPS]] == [("No range from the lab", "TSH")]


def test_an_ai_report_sees_the_first_and_last_day_chosen_and_nothing_outside_them(home, monkeypatch):
    client, alice, *_ = home
    for offset, title in ((-11, "Too early"), (-10, "First day"), (-3, "Last day"), (-2, "Too late")):
        add(client, alice, "health_entries", title=title, entry_date=day(offset), severity=2)
    sent = []
    monkeypatch.setattr(ai_config, "complete", lambda messages, *_, **__: sent.append(str(messages)) or "")
    made(client, alice, "Symptoms", use_ai=True, start=day(-10), end=day(-3))
    assert [title in sent[0] for title in ("Too early", "First day", "Last day", "Too late")] == [False, True, True, False]


def test_a_small_rise_is_not_called_a_fall(home):
    client, alice, *_ = home
    for offset, value in ((-40, "2.1"), (-3, "2.6")):
        lab(client, alice, "TSH", value, offset)
    [line] = groups_of(client, alice, "Lab results")["Newest result of each test"]
    assert line["note"].startswith("0.5 mg/dL higher than the first, on ")


def test_what_is_due_on_the_day_of_the_visit_is_to_be_done_before_it(home):
    client, alice, *_ = home
    book(client, alice, 6)
    for offset in (5, 6, 7):
        add(client, alice, "reminders", reminder_type="Other", title=f"Due in {offset}", due_date=day(offset), status="Upcoming")
    assert names(groups_of(client, alice, "Next visit")["To do before it"]) == ["Due in 5", "Due in 6"]


def test_only_a_medicine_taken_now_without_a_dose_is_said_to_lack_one(home):
    client, alice, *_ = home
    for name, dose, status in (("Lisinopril", "10 mg", "Active"), ("Zinc", None, "Active"), ("Codeine", None, "Stopped")):
        add(client, alice, "medications", name=name, dose=dose, status=status)
    gaps = {line["name"]: line["detail"] for line in groups_of(client, alice, "Medicines")[insights.GAPS]}
    assert gaps["No dose"] == "Zinc"


def test_the_weight_report_compares_the_newest_weight_with_the_first(home):
    client, alice, *_ = home
    for offset, value in ((-40, 160), (-20, 170), (-3, 150)):
        add(client, alice, "wearable_records", metric_type="Weight", value=value, unit="lb", timestamp=day(offset))
    found = groups_of(client, alice, "Weight")
    [newest] = found["Newest weight"]
    first = date.today() - timedelta(days=40)
    assert (newest["detail"], newest["date"]) == ("150 lb", day(-3))
    assert newest["note"].endswith(f"From 150 to 170. 10 lb lower than the first, on {first:%B} {first.day}, {first.year}.")
    assert [line["detail"] for line in found["Each reading, newest first"]] == ["150 lb", "170 lb", "160 lb"]


def test_the_whole_report_says_which_kinds_are_empty_and_since_when_something_changed(home):
    client, alice, *_ = home
    for offset, value in ((-40, "146"), (-3, "106")):
        lab(client, alice, "LDL", value, offset)
    add(client, alice, "medications", name="Lisinopril", dose="10 mg", status="Active")
    found = groups_of(client, alice, "Everything")
    gaps = {line["name"]: line["detail"] for line in found[insights.GAPS]}
    assert gaps["Nothing recorded"] == "symptoms or notes, home readings, visits ahead"
    first = date.today() - timedelta(days=40)
    assert [(line["name"], line["detail"], line["note"]) for line in found["What has changed"]] == [
        ("LDL", "146 to 106 mg/dL", f"Over 2 records since {first:%B} {first.day}, {first.year}")
    ]
