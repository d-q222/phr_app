from __future__ import annotations

from datetime import date, timedelta

import pytest

import concerns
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


def test_a_range_with_only_an_upper_end_has_an_edge_too(home):
    client, alice, *_ = home
    for place, value in enumerate((80, 88, 95)):
        lab(client, alice, value, -90 + 30 * place, low=None)
    assert kinds(client, alice) == ["edge"]


def test_a_number_with_a_comma_is_compared_and_a_less_than_is_not(home):
    client, alice, bob, _ = home
    for person, written, number in ((alice, "1,200", 1200), (bob, "<9", 9)):
        add(
            client,
            person,
            "lab_results",
            test_name="Platelets",
            result_value=written,
            numeric_value=number,
            lab_date=day(-2),
            reference_low=30,
            reference_high=400,
        )
    assert (kinds(client, alice), kinds(client, bob)) == (["outside"], [])


def test_a_flagged_result_with_no_date_is_still_raised(home):
    client, alice, bob, db_path = home
    services.create_item(
        "lab_results", alice, {"test_name": "Potassium", "result_value": "6.2", "flag": "Critical", "lab_date": "last spring"}, db_path=db_path
    )
    [item] = found(client, alice)
    assert "No date is recorded" in item["seen"]
    assert found(client, bob) == []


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


@pytest.mark.parametrize(
    ("value", "flag", "urgency", "says"),
    [(4.7, "Normal", "visit", "inside the lab's range"), (6.9, "", "soon", "above the lab's range"), ("", "", "soon", "no result")],
)
def test_an_earlier_critical_result_is_still_raised_and_never_called_settled(home, value, flag, urgency, says):
    client, alice, *_ = home
    lab(client, alice, 6.2, -20, "Critical", "Potassium", low=3.5, high=5.1)
    lab(client, alice, value, -19, flag, "Potassium", low=3.5, high=5.1)
    item = next(item for item in found(client, alice) if item["id"].startswith("critical:"))
    assert (item["urgency"], len(item["records"])) == (urgency, 2)
    assert "6.2 mg/dL" in item["seen"] and says in item["seen"] and "settled" not in str(item)


@pytest.mark.parametrize(("flag", "says"), [("Normal", "4.7 mg/dL, was marked Normal."), ("", "4.7 mg/dL, has no flag.")])
def test_the_newer_result_is_said_to_have_the_flag_the_lab_gave_it(home, flag, says):
    client, alice, *_ = home
    lab(client, alice, 6.2, -20, "Critical", "Potassium", low=3.5, high=5.1)
    lab(client, alice, 4.7, -19, flag, "Potassium", low=3.5, high=5.1)
    item = next(item for item in found(client, alice) if item["id"].startswith("critical:"))
    assert says in item["seen"]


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


@pytest.mark.parametrize("unit", ["mmHg", "", "mm Hg", "mm[Hg]"])
@pytest.mark.parametrize("birthday", [ADULT, CHILD, None])
def test_a_very_high_pressure_is_raised_however_it_is_written_and_for_anyone(home, born, unit, birthday):
    client, alice, bob, _ = home
    born(alice, birthday)
    reading(client, alice, "Blood Pressure Systolic", 200, -1, unit, "08:00")
    reading(client, alice, "Blood Pressure Diastolic", 125, -1, unit, "08:01")
    pressure(client, alice, 150, 85, 0)
    [item] = found(client, alice)
    assert (item["urgency"], item["title"]) == ("now", "A very high blood pressure reading")
    assert "The newest reading is 150/85 mmHg." in item["seen"]
    assert found(client, bob) == []


@pytest.mark.parametrize(
    ("side", "value", "offset", "urgency"),
    [("Diastolic", 125, -1, "now"), ("Systolic", 190, -10, "soon"), ("Systolic", 190, -40, None), ("Systolic", 190, 400, None), ("Diastolic", 90, -1, None)],
)
def test_one_half_of_a_pressure_reading_is_enough_and_only_while_recent(home, side, value, offset, urgency):
    client, alice, *_ = home
    reading(client, alice, f"Blood Pressure {side}", value, offset, "mmHg")
    items = found(client, alice)
    assert [item["urgency"] for item in items] == ([urgency] if urgency else [])
    if urgency:
        assert f"Blood Pressure {side} {value} mmHg" in items[0]["seen"]


def test_readings_from_years_ago_are_not_this_persons_usual(home):
    client, alice, *_ = home
    for offset in range(-1500, -1490):
        reading(client, alice, "Resting Heart Rate", 62 if offset < -1492 else 95, offset)
    reading(client, alice, "Resting Heart Rate", 80, -1)
    assert found(client, alice) == []


@pytest.mark.parametrize(
    ("gaps", "newest", "compared_with"),
    [
        ([6, 3, 0], 3, 6),
        ([7, 3, 0], 3, 6),
        ([6, 3, 2, 0], 4, 6),
        ([7, 3, 2, 0], 3, 7),
        ([29, 0], 2, 6),
        ([30, 0], 1, 7),
    ],
)
def test_the_newest_readings_are_a_week_or_the_last_three_within_a_month(gaps, newest, compared_with):
    last = date(2026, 12, 31)
    days = [*(last - timedelta(40 + extra) for extra in range(6, 0, -1)), *(last - timedelta(gap) for gap in gaps)]
    points = [{"date": moment.isoformat(), "value": float(place)} for place, moment in enumerate(days)]
    recent, usual = concerns._usual(points)
    assert len(recent) == newest
    assert usual is not None and usual[1] == (compared_with - 1) / 2


@pytest.mark.parametrize(("oldest", "has_usual"), [(90, True), (91, False)])
def test_what_is_usual_looks_back_ninety_days(oldest, has_usual):
    last = date(2026, 12, 31)
    points = [{"date": (last - timedelta(gap)).isoformat(), "value": 1.0} for gap in (oldest, 80, 70, 60, 50, 40, 0)]
    assert (concerns._usual(points)[1] is not None) is has_usual


@pytest.mark.parametrize(("first", "raised"), [(-367, True), (-368, False)])
def test_weight_is_compared_with_the_year_before_the_last_reading(home, born, first, raised):
    client, alice, *_ = home
    born(alice, ADULT)
    reading(client, alice, "Weight", 200, first, "lb")
    reading(client, alice, "Weight", 180, -2, "lb")
    assert bool(found(client, alice)) is raised


def test_old_pressure_readings_do_not_count_as_recent(home, born):
    client, alice, *_ = home
    born(alice, ADULT)
    for offset in (-1500, -1499):
        pressure(client, alice, 160, 100, offset)
    pressure(client, alice, 118, 74, 0)
    assert found(client, alice) == []


def test_a_metric_named_like_a_pair_but_holding_one_number_does_not_break_the_page(home):
    client, alice, *_ = home
    reading(client, alice, "Blood pressure", 120, -1, "mmHg")
    assert found(client, alice) == []
    assert found(client, alice, "measures")[0]["latest"] == "120 mmHg"


def test_a_day_that_is_not_over_does_not_look_like_fewer_steps(home):
    client, alice, *_ = home
    for offset in range(-20, 0):
        reading(client, alice, "Steps", 8000 + 20 * offset, offset)
    reading(client, alice, "Steps", 0, 0)
    assert found(client, alice) == []


@pytest.mark.parametrize(
    ("metric", "first", "last", "says"), [("Temperature", 98.6, 101.5, "Higher than 98.6"), ("Oxygen Saturation", 98, 95.1, "Lower than 98")]
)
def test_a_small_change_that_matters_is_not_called_the_same(home, metric, first, last, says):
    client, alice, *_ = home
    reading(client, alice, metric, first, -9)
    reading(client, alice, metric, last, -1)
    assert found(client, alice, "measures")[0]["said"].startswith(says)


def test_a_slow_weight_loss_in_daily_weights_and_mixed_units_is_raised(home, born):
    client, alice, *_ = home
    born(alice, ADULT)
    for step in range(100):
        reading(client, alice, "Weight", 200 - step * 0.16, -200 + step * 2, "lb")
    reading(client, alice, "Weight", 82, 0, "kg")
    [item] = found(client, alice)
    assert "82 kg" in item["seen"] and "200 lb" in item["seen"] and "8.7 kg" in item["ask"]


@pytest.mark.parametrize(
    ("last", "birthday", "raised"), [(190, ADULT, False), (189, ADULT, True), (191, ADULT, False), (230, ADULT, False), (150, CHILD, False)]
)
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
        ("Chest pains", 3, 0, ("urgent", "now")),
        ("Fainted at work", 3, 0, ("urgent", "now")),
        ("Could not sleep, chest pain all night", 3, 0, ("urgent", "now")),
        ("No relief from chest pain", 3, 0, ("urgent", "now")),
        ("Never had chest pain like this", 3, 0, ("urgent", "now")),
        ("No fever but sweating or chest pain", 3, 0, ("urgent", "now")),
        ("Not sleeping well, sweating or chest pain", 3, 0, ("urgent", "now")),
        ("No dizziness or chest pain", 3, 0, None),
        ("No fever, cough, or chest pain", 3, 0, None),
        ("Never had chest pain", 3, 0, None),
        ("Denies any chest pain", 3, 0, None),
        ("Didn't have chest pain", 3, 0, None),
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
    for offset in (-40, -20):
        add(client, alice, "health_entries", title="Morning walk", entry_date=day(offset))
    add(client, alice, "health_entries", title="Morning walk", entry_date=day(-1))
    [item] = found(client, alice)
    assert "3 times in the last 90 days" in item["seen"]


def test_a_long_title_still_makes_a_question_that_can_be_asked(home):
    client, alice, *_ = home
    add(client, alice, "health_entries", title="Back ache " * 60, entry_date=day(-1), severity=8)
    visit = book(client, alice, 10)
    [item] = found(client, alice)
    ask(client, alice, visit, item["ask"])
    assert found(client, alice)[0]["asked"]


@pytest.mark.parametrize(
    ("medicine", "status", "raised"), [("Amoxicillin 500", "Active", True), ("Amoxicillin 500", "Stopped", False), ("Lisinopril", "Active", False)]
)
def test_a_medicine_taken_now_is_checked_against_the_allergies(home, medicine, status, raised):
    client, alice, bob, _ = home
    for person in (alice, bob):
        add(client, person, "medications", name=medicine, status=status)
    assert kinds(client, alice) == (["allergy"] if raised else [])
    assert found(client, bob) == []


@pytest.mark.parametrize(
    ("medicine", "allergen", "raised"),
    [
        ("Amoxicillin", "Penicillins", True),
        ("Sulfamethoxazole", "Sulfa drugs", True),
        ("Ibuprofen", "NSAIDs", True),
        ("Vitamin D3", "Vitamin D3", True),
        ("Ibuprofen", "Aspirin", False),
        ("Ferrous sulfate", "Morphine sulfate", False),
        ("Ferrous sulfate", "Sulfa drugs", False),
        ("Levothyroxine sodium", "Diclofenac sodium", False),
        ("Vitamin D3", "Vitamin B12", False),
    ],
)
def test_an_allergy_matches_its_own_kind_of_medicine_and_not_a_shared_salt(home, medicine, allergen, raised):
    client, alice, *_ = home
    add(client, alice, "allergies", allergen=allergen)
    add(client, alice, "medications", name=medicine, status="Active")
    assert ("allergy" in kinds(client, alice)) is raised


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
