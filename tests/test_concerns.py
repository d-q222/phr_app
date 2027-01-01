from __future__ import annotations

from datetime import date

import pytest

import services
from body_map_config import BODY_PARTS, BODY_SYSTEMS, DEFAULT_RECORD_MAPPINGS, get_default_record_mapping
from health_library import MEDLINE, PARTS, SYSTEMS, TOPICS, topic_for
from tests.test_visits import add, ask, book, day

ADULT, CHILD = "1980-05-01", f"{date.today().year - 9}-01-01"


def found(client, person, what="concerns"):
    answer = client.get(f"/api/people/{person}/{what}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def kinds(client, person):
    return [item["id"].split(":")[0] for item in found(client, person)]


def lab(client, person, value, offset=-5, flag="", name="LDL Cholesterol", *, low=10, high=100):
    data = {"test_name": name, "result_value": str(value), "unit": "mg/dL", "lab_date": day(offset), "flag": flag}
    return add(client, person, "lab_results", **data, reference_low=low, reference_high=high)


def reading(client, person, metric, value, offset, unit="", clock="08:00"):
    return add(client, person, "wearable_records", metric_type=metric, value=value, unit=unit, timestamp=f"{day(offset)} {clock}")


def pressure(client, person, upper, lower, offset):
    reading(client, person, "Blood Pressure Systolic", upper, offset, "mmHg")
    reading(client, person, "Blood Pressure Diastolic", lower, offset, "mmHg")


@pytest.fixture
def born(home):
    def set_birthday(person, birthday):
        services.update_person(person, {"date_of_birth": birthday}, db_path=home[3])

    return set_birthday


@pytest.mark.parametrize(
    ("value", "flag", "kind"),
    [
        (106, "High", "flagged"),
        (99, "Abnormal", "flagged"),
        (106, "", "outside"),
        (106, "Unknown", "outside"),
        (9, "", "outside"),
        (106, "Normal", None),
        (100, "", None),
        (10, "", None),
    ],
)
def test_a_lab_result_is_raised_by_the_labs_flag_or_its_own_range_and_nothing_else(home, value, flag, kind):
    client, alice, bob, _ = home
    lab(client, alice, value, flag=flag)
    assert kinds(client, alice) == ([kind] if kind else [])
    assert found(client, bob) == []


def test_a_result_without_a_range_or_flag_is_never_judged(home):
    client, alice, *_ = home
    lab(client, alice, 900, low=None, high=None)
    assert found(client, alice) == []
    [item] = found(client, alice, "measures")
    assert (item["place"], item["said"]) == (None, "The lab gave no range to compare this with.")


@pytest.mark.parametrize(("offset", "urgency"), [(-3, "soon"), (-30, "visit")])
def test_a_critical_result_is_urgent_only_while_it_is_fresh(home, offset, urgency):
    client, alice, *_ = home
    lab(client, alice, 6.2, offset, "Critical", "Potassium", low=3.5, high=5.1)
    [item] = found(client, alice)
    assert (item["urgency"], item["parts"], item["title"]) == (urgency, ["kidneys", "heart"], "Potassium was flagged Critical")


def test_a_critical_result_that_settled_is_still_raised(home):
    client, alice, *_ = home
    lab(client, alice, 6.2, -20, "Critical", "Potassium", low=3.5, high=5.1)
    lab(client, alice, 4.7, -19, "Normal", "Potassium", low=3.5, high=5.1)
    [item] = found(client, alice)
    assert item["id"].startswith("settled:") and len(item["records"]) == 2
    assert "6.2 mg/dL" in item["seen"] and "4.7 mg/dL" in item["seen"]


def test_an_old_flag_says_nothing_newer_is_recorded(home):
    client, alice, *_ = home
    lab(client, alice, 130, -200, "High")
    assert "No newer LDL Cholesterol result is recorded." in found(client, alice)[0]["seen"]


@pytest.mark.parametrize(("values", "raised"), [((80, 88, 95), True), ((80, 70, 95), False), ((60, 65, 70), False), ((30, 20, 15), True)])
def test_a_result_sliding_toward_the_edge_of_its_range_is_raised(home, values, raised):
    client, alice, *_ = home
    for place, value in enumerate(values):
        lab(client, alice, value, -90 + 30 * place, "Normal")
    assert kinds(client, alice) == (["edge"] if raised else [])


@pytest.mark.parametrize(
    ("metric", "recent", "raised"),
    [("Steps", 3000, True), ("Steps", 9000, False), ("Resting Heart Rate", 80, True), ("Resting Heart Rate", 50, False), ("Weight", 20, False)],
)
def test_home_readings_are_compared_with_that_persons_own_usual(home, metric, recent, raised):
    client, alice, bob, _ = home
    usual = 6000 if metric == "Steps" else 62
    for week in range(8):
        reading(client, alice, metric, usual + week, -60 + week * 5)
    for offset in (-3, -2, -1):
        reading(client, alice, metric, recent, offset)
        reading(client, bob, metric, recent, offset)
    assert kinds(client, alice) == (["unusual"] if raised else [])
    assert found(client, bob) == []


@pytest.mark.parametrize(
    ("pairs", "birthday", "urgency"),
    [
        ([(128, 78)] * 3, ADULT, None),
        ([(130, 70)] * 3, ADULT, "visit"),
        ([(118, 80)] * 3, ADULT, "visit"),
        ([(150, 95)], ADULT, None),
        ([(150, 95)] * 3, CHILD, None),
        ([(150, 95)] * 3, None, None),
        ([(180, 120)], ADULT, None),
        ([(181, 90)], ADULT, "now"),
        ([(150, 121)], ADULT, "now"),
    ],
)
def test_blood_pressure_is_compared_only_for_an_adult_and_a_very_high_reading_says_what_to_do(home, born, pairs, birthday, urgency):
    client, alice, *_ = home
    born(alice, birthday)
    for place, (upper, lower) in enumerate(pairs):
        pressure(client, alice, upper, lower, place - len(pairs))
    items = found(client, alice)
    assert [item["urgency"] for item in items] == ([urgency] if urgency else [])
    if urgency == "now":
        assert "measure again" in items[0]["why"] and "emergency services" in items[0]["why"]


@pytest.mark.parametrize(("last", "birthday", "raised"), [(189, ADULT, True), (191, ADULT, False), (230, ADULT, False), (150, CHILD, False)])
def test_losing_more_than_a_twentieth_of_body_weight_is_raised_for_an_adult(home, born, last, birthday, raised):
    client, alice, *_ = home
    born(alice, birthday)
    reading(client, alice, "Weight", 200, -120, "lb")
    reading(client, alice, "Weight", last, -2, "lb")
    items = found(client, alice)
    assert bool(items) is raised
    if raised:
        assert "If this was planned" in items[0]["why"]


@pytest.mark.parametrize(
    ("title", "severity", "offset", "expected"),
    [
        ("Chest pain on the stairs", 3, 0, ("urgent", "now")),
        ("Chest pain on the stairs", 3, -10, ("urgent", "soon")),
        ("Walked far, no chest pain", 1, -1, None),
        ("Back ache", 7, -10, ("severe", "visit")),
        ("Back ache", 6, -10, None),
        ("Chest pain on the stairs", 3, -100, None),
    ],
)
def test_a_written_note_is_raised_when_it_is_urgent_or_severe_and_recent(home, title, severity, offset, expected):
    client, alice, bob, _ = home
    add(client, alice, "health_entries", title=title, entry_date=day(offset), severity=severity)
    items = found(client, alice)
    assert [(item["id"].split(":")[0], item["urgency"]) for item in items] == ([expected] if expected else [])
    assert found(client, bob) == []
    if expected and expected[0] == "urgent":
        assert "emergency" in items[0]["why"]


def test_something_that_keeps_coming_back_is_raised_once(home):
    client, alice, *_ = home
    for offset in (-40, -20):
        add(client, alice, "health_entries", title="Headache", entry_date=day(offset), severity=3)
    assert found(client, alice) == []
    add(client, alice, "health_entries", title="headache", entry_date=day(-1), severity=3)
    [item] = found(client, alice)
    assert "3 times in the last 90 days" in item["seen"]


@pytest.mark.parametrize(
    ("medicine", "status", "raised"), [("Amoxicillin 500", "Active", True), ("Amoxicillin 500", "Stopped", False), ("Lisinopril", "Active", False)]
)
def test_a_medicine_taken_now_is_checked_against_the_allergies(home, medicine, status, raised):
    client, alice, bob, _ = home
    for person in (alice, bob):
        add(client, person, "medications", name=medicine, status=status)
    assert kinds(client, alice) == (["allergy"] if raised else [])
    assert found(client, bob) == []


def test_the_same_medicine_listed_twice_is_raised(home):
    client, alice, *_ = home
    for dose in ("10 mg", "20 mg"):
        add(client, alice, "medications", name="Lisinopril", dose=dose, status="Active")
    [item] = found(client, alice)
    assert "10 mg and 20 mg" in item["seen"] or "20 mg and 10 mg" in item["seen"]
    assert len(item["records"]) == 2


def test_a_concern_put_in_the_folder_says_so_and_the_most_urgent_comes_first(home):
    client, alice, *_ = home
    lab(client, alice, 130, flag="High")
    add(client, alice, "health_entries", title="Fainting at work", entry_date=day(0), severity=5)
    visit = book(client, alice, 10)
    first, second = found(client, alice)
    assert (first["urgency"], second["urgency"], second["asked"]) == ("now", "visit", False)
    assert second["ask"] in client.get(f"/api/people/{alice}/home").json()["folder"]["suggestions"]
    ask(client, alice, visit, second["ask"])
    assert [item["asked"] for item in found(client, alice)] == [False, True]


def test_a_measure_says_where_it_is_and_which_way_it_moved(home):
    client, alice, bob, _ = home
    lab(client, alice, 146, -200, "High")
    lab(client, alice, 106, -2, "High")
    pressure(client, alice, 130, 70, -9)
    pressure(client, alice, 120, 90, -1)
    test, blood = found(client, alice, "measures")
    assert (test["place"], test["direction"], [point["value"] for point in test["points"]]) == ("above", "down", [146, 106])
    assert test["said"].startswith("Above the lab's range, 10 to 100. The lab flagged it High. Lower than 146 on ")
    assert (blood["name"], blood["latest"], blood["direction"]) == ("Blood pressure", "120/90 mmHg", None)
    assert blood["said"].startswith("It was 130/70 on ")
    assert found(client, bob, "measures") == []


def test_everything_placed_on_the_body_is_explained():
    assert (set(PARTS), set(SYSTEMS)) == (set(BODY_PARTS), set(BODY_SYSTEMS))
    unexplained = {
        name for name, mapping in DEFAULT_RECORD_MAPPINGS.items() if mapping.relevance_type not in {"diagnosis", "medication"} and not topic_for(name)
    }
    assert unexplained == set()
    assert all(topic.learn.startswith(MEDLINE) for topic in (*TOPICS.values(), *PARTS.values()))
    assert {name for name in TOPICS if not get_default_record_mapping(name)} == set()
