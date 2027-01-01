from __future__ import annotations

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
