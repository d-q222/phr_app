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
    ("born", "vaccines", "drinks"),
    [("2019-06-16", "child", None), ("2007-06-16", "adolescent", "None before age 21"), ("2005-06-15", "adult", "Less is better")],
)
def test_links_and_drinking_advice_fit_the_age(home, born, vaccines, drinks):
    found = advice_at(home[3], born)
    schedules = [link["url"] for link in found["checkups"]["links"] if "imz-schedules" in link["url"]]
    assert schedules == [f"https://www.cdc.gov/vaccines/imz-schedules/{vaccines}-easyread.html"]
    assert (found.get("alcohol") or {}).get("amount") == drinks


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
    [reading] = sleep(bob)["readings"]
    assert (reading["name"], reading["latest"], reading["said"]) == ("Sleep", "4 h", "This is the only reading so far.")


def test_age_in_months_waits_for_the_day():
    assert [months_old(date(2026, 1, 31), when) for when in (date(2026, 2, 28), date(2026, 3, 30), date(2026, 3, 31))] == [0, 1, 2]
