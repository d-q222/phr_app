from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

import pytest

import db
import services
from healthy_living import ALWAYS, HABITS, YEAR, healthy_living, months_old
from tests.test_visits import add, day

TODAY = date(2026, 6, 15)
OFFICIAL = {"www.cdc.gov", "medlineplus.gov", "odphp.health.gov", "www.realfood.gov", "smokefree.gov"}


def advice_at(db_path, born):
    person = services.create_person({"name": "Sam Example", "date_of_birth": born}, db_path=db_path)
    return {habit["id"]: habit for habit in healthy_living(person, db_path, TODAY)["habits"]}


@pytest.mark.parametrize(
    ("born", "movement", "sleep", "salt"),
    [
        ("2026-03-16", None, "14 to 17 hours a day", None),
        ("2026-02-15", None, "12 to 16 hours a day", None),
        ("2025-06-15", None, "11 to 14 hours a day", "1,200"),
        ("2023-06-15", "Active play every day", "10 to 13 hours a day", "1,200"),
        ("2020-06-16", "Active play every day", "10 to 13 hours a day", "1,500"),
        ("2020-06-15", "60 minutes or more a day", "9 to 12 hours a day", "1,500"),
        ("2013-06-15", "60 minutes or more a day", "8 to 10 hours a day", "1,800"),
        ("2008-06-16", "60 minutes or more a day", "8 to 10 hours a day", "2,300"),
        ("2008-06-15", "150 minutes or more a week", "7 hours or more a day", "2,300"),
        ("1965-06-15", "150 minutes or more a week", "7 to 9 hours a day", "2,300"),
        ("1961-06-15", "150 minutes or more a week", "7 to 8 hours a day", "2,300"),
    ],
)
def test_advice_changes_on_the_birthday_the_guideline_names(home, born, movement, sleep, salt):
    found = advice_at(home[3], born)
    assert (found.get("movement") or {}).get("amount") == movement
    assert found["sleep"]["amount"] == sleep
    assert (f"under {salt} mg" if salt else "main food for the first 12 months") in found["food"]["text"]
    assert ("balance" in (found.get("movement") or {"text": ""})["text"]) is (born == "1961-06-15")


@pytest.mark.parametrize(
    ("born", "salt", "drinks", "ages"),
    [
        ("2022-06-16", "1,200", None, "ages 1 to 3"),
        ("2022-06-15", "1,500", None, "ages 4 to 8"),
        ("2017-06-16", "1,500", None, "ages 4 to 8"),
        ("2017-06-15", "1,800", None, "ages 9 to 10"),
        ("2014-06-16", "1,800", None, "ages 11 to 13"),
        ("2014-06-15", "1,800", "None before age 21", "ages 11 to 13"),
        ("2012-06-16", "1,800", "None before age 21", "ages 11 to 13"),
        ("2012-06-15", "2,300", "None before age 21", "ages 14 and up"),
        ("2005-06-16", "2,300", "None before age 21", "ages 14 and up"),
        ("2005-06-15", "2,300", "Less is better", "ages 14 and up"),
    ],
)
def test_salt_and_drinking_limits_change_on_the_right_birthday(home, born, salt, drinks, ages):
    found = advice_at(home[3], born)
    assert f"under {salt} mg" in found["food"]["text"]
    assert found["food"]["ages"] == ages
    assert ("No added sugar" in found["food"]["text"]) is (born > "2015-06-15")
    assert (found.get("alcohol") or {}).get("amount") == drinks


@pytest.mark.parametrize(("born", "schedule"), [("2019-06-16", "child"), ("2019-06-15", "adolescent"), ("2007-06-16", "adolescent"), ("2007-06-15", "adult")])
def test_one_vaccine_schedule_is_linked_and_it_is_the_right_one(home, born, schedule):
    links = [link["url"] for link in advice_at(home[3], born)["checkups"]["links"]]
    assert [link.rsplit("/", 1)[-1] for link in links if "imz-schedules" in link] == [f"{schedule}-easyread.html"]


@pytest.mark.parametrize(("born", "is_adult"), [("2008-06-16", False), ("2008-06-15", True)])
def test_pages_for_adults_start_at_eighteen_and_pages_for_children_end_there(home, born, is_adult):
    shown = {link["title"] for habit in advice_at(home[3], born).values() for link in habit["links"]}
    for_adults = {"How much exercise do I need?", "Get active", "Get enough sleep", "Nutrition", "Eat healthy", "Health screening", "Manage stress"}
    for_children = {"Exercise for children", "Child nutrition", "Children's health"}
    assert (shown & for_adults, shown & for_children) == ((for_adults, set()) if is_adult else (set(), for_children))


def test_a_baby_born_today_gets_advice_for_a_baby(home):
    found = advice_at(home[3], TODAY.isoformat())
    assert (found["sleep"]["ages"], found["checkups"]["ages"]) == ("ages 0 to 3 months", "all ages")
    assert {name: habit["ideas"] for name, habit in found.items() if habit["ideas"]} == {
        "checkups": ["Ask when the next checkup is due", "Ask which vaccines are due"]
    }


def test_every_age_has_one_piece_of_advice_and_an_official_page_to_read():
    for habit in HABITS:
        starts = [advice.start for advice in habit.advice]
        assert [advice.end for advice in habit.advice] == [*starts[1:], ALWAYS], habit.id
        for age in range(starts[0], 100 * YEAR):
            assert any(link.start <= age < link.end for link in (habit.source, *habit.links)), (habit.id, age)
        for link in (habit.source, *habit.links):
            assert (urlsplit(link.url).scheme, urlsplit(link.url).hostname in OFFICIAL) == ("https", True), link.url


@pytest.mark.parametrize("born", [None, "2999-01-01"])
def test_without_a_usable_birth_date_no_age_is_guessed(home, born):
    client, alice, _, db_path = home
    with db.write_transaction(db_path) as connection:
        connection.exec_driver_sql(f"UPDATE people SET date_of_birth = {'NULL' if born is None else repr(born)} WHERE id = {alice}")
    assert client.get(f"/api/people/{alice}/healthy-living").json() == {"knows_age": False, "habits": []}


def test_readings_come_only_from_the_open_profile_and_are_not_judged(home):
    client, alice, bob, _ = home
    add(client, bob, "wearable_records", metric_type="Sleep", value=4, unit="h", timestamp=f"{day(-2)}T07:00:00")
    client.patch(f"/api/people/{alice}", json={"date_of_birth": "1980-05-01"})
    client.patch(f"/api/people/{bob}", json={"date_of_birth": "1980-05-01"})

    def sleep(person):
        return next(habit for habit in client.get(f"/api/people/{person}/healthy-living").json()["habits"] if habit["id"] == "sleep")

    assert sleep(alice)["readings"] == []
    assert client.get(f"/api/people/{bob}/healthy-living").json()["knows_age"] is True
    [reading] = sleep(bob)["readings"]
    assert (reading["name"], reading["latest"], reading["said"]) == ("Sleep", "4 h", "This is the only reading so far.")


def test_age_in_months_waits_for_the_day():
    assert [months_old(date(2026, 1, 31), when) for when in (date(2026, 2, 28), date(2026, 3, 30), date(2026, 3, 31))] == [0, 1, 2]


@pytest.mark.parametrize(
    ("born", "links", "ideas"),
    [
        ("2005-06-16", ["Underage drinking", "Smoking and youth"], 0),
        ("2005-06-15", ["Dietary Guidelines for Americans, 2025 to 2030", "Alcohol", "Talk to someone about quitting smoking"], 1),
    ],
)
def test_pages_about_drinking_and_smoking_change_at_twenty_one(home, born, links, ideas):
    alcohol = advice_at(home[3], born)["alcohol"]
    assert ([link["title"] for link in alcohol["links"]], len(alcohol["ideas"])) == (links, ideas)


@pytest.mark.parametrize(
    ("born", "has_movement", "has_stress"),
    [("2023-06-16", False, False), ("2023-06-15", True, False), ("2020-06-16", True, False), ("2020-06-15", True, True)],
)
def test_movement_starts_at_three_and_stress_at_six(home, born, has_movement, has_stress):
    found = advice_at(home[3], born)
    assert ("movement" in found, "stress" in found) == (has_movement, has_stress)
    if has_movement:
        assert {"Go for a 10 minute walk after a meal", "Plan one active outing for the weekend"} <= set(found["movement"]["ideas"])


def test_a_baby_born_today_gets_feeding_advice_and_its_page(home):
    food = advice_at(home[3], TODAY.isoformat())["food"]
    assert (food["amount"], food["ages"]) == ("Breast milk or formula", "ages 0 to 11 months")
    assert "Infant and newborn nutrition" in [link["title"] for link in food["links"]]
