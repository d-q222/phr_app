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


@pytest.mark.parametrize(("offset", "urgency"), [(-3, "soon"), (-14, "soon"), (-15, "visit"), (-30, "visit")])
def test_a_critical_result_is_urgent_only_while_it_is_fresh(home, offset, urgency):
    client, alice, *_ = home
    lab(client, alice, 6.2, offset, "Critical", "Potassium", low=3.5, high=5.1)
    [item] = found(client, alice)
    assert (item["urgency"], item["parts"], item["title"]) == (urgency, ["kidneys", "heart"], "Potassium was flagged Critical")


@pytest.mark.parametrize(
    ("value", "flag", "urgency", "says"),
    [
        (4.7, "Normal", "visit", "inside the lab's range"),
        (4.7, "", "visit", "inside the lab's range"),
        (5.3, "Normal", "visit", "above the lab's range"),
        (6.9, "", "soon", "above the lab's range"),
        ("", "", "soon", "no result"),
    ],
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


@pytest.mark.parametrize(
    ("values", "raised"),
    [
        ((80, 88, 95), True),
        ((80, 70, 95), False),
        ((60, 65, 70), False),
        ((30, 20, 15), True),
        ((88, 88, 95), False),
        ((80, 95, 95), False),
        ((20, 20, 15), False),
        ((30, 15, 15), False),
        ((12, 15, 20), False),
        ((70, 80, 86.5), False),
        ((70, 80, 86.6), True),
        ((40, 30, 23.5), False),
        ((40, 30, 23.4), True),
        ((80, 70, 88, 95), True),
        ((70, 80, 95, 88), False),
    ],
)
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
    [
        ("Diastolic", 125, -1, "now"),
        ("Systolic", 190, -2, "now"),
        ("Systolic", 190, -3, "soon"),
        ("Systolic", 190, -10, "soon"),
        ("Systolic", 190, -30, "soon"),
        ("Systolic", 190, -31, None),
        ("Systolic", 190, -40, None),
        ("Systolic", 190, 400, None),
        ("Systolic", 190, 1, "now"),
        ("Systolic", 190, 2, None),
        ("Diastolic", 90, -1, None),
    ],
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
    ("metric", "first", "last", "says"),
    [("Temperature", 98.6, 101.5, "Higher than 98.6"), ("Oxygen Saturation", 98, 95.1, "Lower than 98"), ("Oxygen Saturation", 98, 96.5, "Lower than 98")],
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
        ("Chest pain on the stairs", 3, -1, ("urgent", "now")),
        ("Chest pain on the stairs", 3, -2, ("urgent", "soon")),
        ("Chest pain on the stairs", 3, -10, ("urgent", "soon")),
        ("Chest pain on the stairs", 3, -30, ("urgent", "soon")),
        ("Chest pain on the stairs", 3, -31, None),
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


@pytest.mark.parametrize(
    ("usual", "recent", "raised"),
    [
        ([98] * 8, 95, True),
        ([98] * 8, 95.5, False),
        ([98, 98, 98, 94, 98, 98, 94, 98], 94, False),
    ],
)
def test_oxygen_three_points_under_this_persons_usual_is_raised_unless_it_has_been_that_low_before(home, usual, recent, raised):
    client, alice, bob, _ = home
    for week, value in enumerate(usual):
        reading(client, alice, "Oxygen Saturation", value, -60 + week * 5, "%")
    for offset in (-3, -2, -1):
        reading(client, alice, "Oxygen Saturation", recent, offset, "%")
    assert kinds(client, alice) == (["unusual"] if raised else [])
    assert found(client, bob) == []


def test_a_pulse_this_person_has_had_before_is_not_called_unusual(home):
    client, alice, *_ = home
    for week, value in enumerate([62, 62, 90, 62, 62, 90, 62, 62]):
        reading(client, alice, "Resting Heart Rate", value, -60 + week * 5, "bpm")
    for offset in (-3, -2, -1):
        reading(client, alice, "Resting Heart Rate", 90, offset, "bpm")
    assert found(client, alice) == []


def test_a_lab_test_named_like_a_home_reading_is_kept_apart_from_it(home):
    client, alice, *_ = home
    lab(client, alice, 90, name="Glucose")
    assert found(client, alice) == []
    lab(client, alice, 106, -4, name="Glucose")
    [item] = found(client, alice)
    assert item["id"].startswith("outside:lab_results:")
    assert item["ask"].startswith("My Glucose was 106 mg/dL on ") and item["ask"].endswith(", above the lab's range. What does that mean for me?")


def test_a_critical_result_is_gone_over_again_for_ninety_days_after_a_better_one(home):
    client, alice, bob, _ = home
    for person, offset in ((alice, -90), (bob, -91)):
        lab(client, person, 6.2, offset, "Critical", "Potassium", low=3.5, high=5.1)
        lab(client, person, 4.7, -19, "Normal", "Potassium", low=3.5, high=5.1)
    assert (kinds(client, alice), kinds(client, bob)) == (["critical"], [])


def test_an_undated_flag_asks_about_this_persons_own_result(home):
    client, alice, _, db_path = home
    services.create_item("lab_results", alice, {"test_name": "Potassium", "result_value": "6.2", "flag": "High", "lab_date": "last spring"}, db_path=db_path)
    assert found(client, alice)[0]["ask"] == "My Potassium was 6.2, and the lab flagged it High. Does that still matter?"


@pytest.mark.parametrize(
    ("low", "high", "says"),
    [
        (None, 100, "Inside the lab's range, up to 100."),
        (30, None, "Inside the lab's range, 30 or more."),
        (0, None, "Inside the lab's range, 0 or more."),
        (30, 100, "Inside the lab's range, 30 to 100."),
    ],
)
def test_the_labs_range_is_said_the_way_the_lab_gave_it(home, low, high, says):
    client, alice, *_ = home
    lab(client, alice, 60, low=low, high=high)
    assert found(client, alice, "measures")[0]["said"] == says


@pytest.mark.parametrize(("last", "says"), [(140.5, "About the same as 140 on "), (143, "Higher than 140 on "), (137, "Lower than 140 on ")])
def test_a_change_is_measured_against_how_narrow_the_labs_range_is(home, last, says):
    client, alice, *_ = home
    for offset, value in ((-30, 140), (-2, last)):
        add(client, alice, "lab_results", test_name="Sodium", numeric_value=value, unit="mmol/L", lab_date=day(offset), reference_low=135, reference_high=145)
    [item] = found(client, alice, "measures")
    assert says in item["said"]
    assert [point["text"] for point in item["points"]] == ["140", str(last)]


def test_readings_from_one_day_are_not_called_a_change(home):
    client, alice, *_ = home
    reading(client, alice, "Temperature", 98.6, -1, clock="08:00")
    reading(client, alice, "Temperature", 101.5, -1, clock="20:00")
    [item] = found(client, alice, "measures")
    assert (item["direction"], item["said"]) == (None, "All the readings are from one day.")


def test_blood_pressure_is_called_higher_only_when_both_numbers_went_up(home):
    client, alice, bob, _ = home
    start = date.today() - timedelta(days=9)
    for person, newest in ((alice, (140, 90)), (bob, (140, 62))):
        pressure(client, person, 118, 74, -9)
        pressure(client, person, *newest, -1)
    [up], [mixed] = (found(client, person, "measures") for person in (alice, bob))
    assert (up["direction"], up["said"]) == ("up", f"Higher than 118/74 on {start:%B} {start.day}, {start.year}.")
    assert (mixed["direction"], mixed["said"]) == (None, f"It was 118/74 on {start:%B} {start.day}, {start.year}.")


def test_the_newest_of_several_pressures_on_one_day_is_the_last_one_taken(home):
    client, alice, *_ = home
    pressure(client, alice, 118, 74, -5)
    highest = reading(client, alice, "Blood Pressure Systolic", 190, -1, "mmHg", "08:00")
    reading(client, alice, "Steps", 4000, -1, "steps", "08:00")
    for side, value in (("Systolic", 140), ("Diastolic", 85)):
        reading(client, alice, f"Blood Pressure {side}", value, -1, "mmHg", "18:00")
    reading(client, alice, "Steps", 6000, 0)
    [item] = found(client, alice)
    assert "Blood Pressure Systolic 190 mmHg" in item["seen"] and "The newest reading is 140/85 mmHg." in item["seen"]
    assert item["records"] == [{"table": "wearable_records", "id": highest}]


@pytest.mark.parametrize(
    ("unit", "near", "low", "lost"),
    [("kg", 90.5, 82, "8.7"), ("kgs", 90.5, 82, "8.7"), ("kilograms", 90.5, 82, "8.7"), ("lbs", 195, 180, "20"), ("pounds", 195, 180, "20")],
)
def test_the_newest_weight_is_the_last_one_taken_in_any_unit_and_is_the_record_shown(home, born, unit, near, low, lost):
    client, alice, *_ = home
    born(alice, ADULT)
    reading(client, alice, "Weight", 200, -100, "lb")
    reading(client, alice, "Weight", low, -1, unit, "08:00")
    reading(client, alice, "Weight", 199, -1, "lb", "18:00")
    assert found(client, alice) == []
    reading(client, alice, "Weight", near, 0, unit, "08:00")
    assert found(client, alice) == []
    newest = reading(client, alice, "Weight", low, 0, unit, "09:00")
    reading(client, alice, "Steps", 4000, 0, "steps", "09:00")
    [item] = found(client, alice)
    assert item["records"] == [{"table": "wearable_records", "id": newest}]
    start = date.today() - timedelta(days=100)
    assert item["ask"].startswith(f"My weight has gone down by {lost} {unit} since {start:%B} {start.day}, {start.year}.")


@pytest.mark.parametrize(("is_birthday_over", "expected"), [(True, {"pressure", "weight"}), (False, set())])
def test_the_rules_for_adults_start_on_the_eighteenth_birthday(home, born, is_birthday_over, expected):
    client, alice, *_ = home
    first = date.today().replace(day=1)
    birthday = first if is_birthday_over else (first + timedelta(days=32)).replace(day=1)
    born(alice, birthday.replace(year=birthday.year - 18).isoformat())
    for offset in (-3, -2, -1):
        pressure(client, alice, 140, 85, offset)
    reading(client, alice, "Weight", 200, -100, "lb")
    reading(client, alice, "Weight", 180, -2, "lb")
    assert set(kinds(client, alice)) == expected


@pytest.mark.parametrize(("oldest", "raised"), [(-90, True), (-91, False)])
def test_a_symptom_counts_as_coming_back_for_ninety_days(home, oldest, raised):
    client, alice, *_ = home
    for offset in (oldest, -20, -1):
        add(client, alice, "health_entries", title="Headache", entry_date=day(offset), severity=3)
    assert kinds(client, alice) == (["repeated"] if raised else [])


def test_a_severe_note_already_asked_about_in_the_folder_is_shown_as_asked(home):
    client, alice, *_ = home
    add(client, alice, "health_entries", title="Back ache", entry_date=day(-1), severity=7)
    visit = book(client, alice, 10)
    [suggested] = client.get(f"/api/people/{alice}/home").json()["folder"]["suggestions"]
    assert "severity 7 of 10" in suggested
    ask(client, alice, visit, suggested)
    assert [item["asked"] for item in found(client, alice)] == [True]


def test_a_question_about_an_allergy_names_who_takes_the_medicine(home):
    client, alice, _, db_path = home
    add(client, alice, "medications", name="Amoxicillin", status="Active")
    assert found(client, alice)[0]["ask"].endswith("Is this medicine safe for me?")
    services.update_person(alice, {"relationship": "Child"}, db_path=db_path)
    assert found(client, alice)[0]["ask"].endswith("Is this medicine safe for Alice?")


def test_an_unusual_reading_is_asked_about_in_plain_words_while_it_is_recent(home):
    client, alice, bob, _ = home
    newest = {}
    for person, shift in ((alice, 0), (bob, -100)):
        for week in range(8):
            reading(client, person, "Resting Heart Rate", 60, -60 + shift + week * 5, "bpm")
        for offset in (-3, -2, -1):
            newest[person] = reading(client, person, "Resting Heart Rate", 80, shift + offset, "bpm")
            reading(client, person, "Steps", 4000, shift + offset, "steps")
    [item] = found(client, alice)
    assert item["records"] == [{"table": "wearable_records", "id": newest[alice]}]
    assert item["ask"] == "My resting heart rate has averaged 80 bpm lately, and 60 bpm was typical before. Could something be behind that?"
    topic = topic_for("Resting Heart Rate")
    assert topic and item["why"] == f"{topic.about} This compares the readings only with earlier ones of the same kind."
    assert found(client, bob) == []


def test_a_measure_keeps_the_flag_of_each_result_and_lists_flagged_tests_first(home):
    client, alice, *_ = home
    lab(client, alice, 80, -2, "Normal", "Albumin")
    lab(client, alice, 120, -60, "High")
    lab(client, alice, 90, -30, "")
    lab(client, alice, 130, -2, "High")
    first, second = found(client, alice, "measures")
    assert (first["name"], first["flag"], [point["flag"] for point in first["points"]]) == ("LDL Cholesterol", "High", ["High", None, "High"])
    assert (second["name"], second["flag"]) == ("Albumin", "Normal")


def test_high_pressure_is_told_with_both_averages_and_points_to_the_newest_reading(home, born):
    client, alice, *_ = home
    born(alice, ADULT)
    for offset, upper, lower in ((-3, 138, 84), (-2, 140, 85), (-1, 142, 86)):
        pressure(client, alice, upper, lower, offset)
    [item] = found(client, alice)
    assert "The last 3 readings average 140/85 mmHg." in item["seen"]
    assert item["ask"] == "My last 3 home blood pressure readings average 140/85 mmHg. Is that where it should be?"
    [shown] = item["records"]
    [record] = [row for row in services.list_items("wearable_records", alice, db_path=home[3]) if row["id"] == shown["id"]]
    assert str(record["timestamp"]).startswith(day(-1))


def test_an_urgent_note_without_a_severity_makes_a_question_that_gives_none(home):
    client, alice, *_ = home
    written = date.today() - timedelta(days=1)
    add(client, alice, "health_entries", title="Chest pain", entry_date=written.isoformat())
    [item] = found(client, alice)
    assert item["seen"] == f"Written down on {written:%B} {written.day}, {written.year}."
    assert item["ask"] == f'I wrote down "Chest pain" on {written:%B} {written.day}, {written.year}. Is there anything to follow up?'


def test_rising_away_from_the_only_limit_is_not_raised(home):
    client, alice, *_ = home
    for place, value in enumerate((50, 60, 70)):
        lab(client, alice, value, -90 + 30 * place, name="HDL Cholesterol", low=40, high=None)
    assert found(client, alice) == []


def test_only_a_weight_in_a_known_unit_is_compared_as_a_weight(home, born):
    client, alice, *_ = home
    born(alice, ADULT)
    for metric, unit in (("Weight", "stone"), ("Other", "lb")):
        reading(client, alice, metric, 200, -100, unit)
        reading(client, alice, metric, 150, -2, unit)
    assert found(client, alice) == []


def test_a_measure_says_where_most_earlier_readings_were(home):
    client, alice, *_ = home
    for week, value in enumerate([60, 70, 65, 60, 65, 70, 65, 65]):
        reading(client, alice, "Resting Heart Rate", value, -60 + week * 5, "bpm")
    reading(client, alice, "Resting Heart Rate", 66, -1, "bpm")
    [item] = found(client, alice, "measures")
    assert item["said"].endswith(" Most of the earlier ones were between 60 and 70.")


def test_a_result_that_stays_at_zero_is_about_the_same(home):
    client, alice, *_ = home
    for offset in (-30, -2):
        lab(client, alice, 0, offset, name="Eosinophils", low=0, high=5)
    [item] = found(client, alice, "measures")
    assert (item["direction"], "About the same as 0 on " in item["said"]) == ("steady", True)


def test_a_written_result_still_tells_the_one_limit_the_lab_gave(home):
    client, alice, *_ = home
    lab(client, alice, "Trace", name="Troponin", low=None, high=5)
    assert found(client, alice, "measures")[0]["said"] == "The lab's range is up to 5."


@pytest.mark.parametrize("earlier", ["150", "450"])
def test_a_result_that_is_not_a_number_is_not_judged_by_another_from_the_same_day(home, earlier):
    client, alice, *_ = home
    for written in (earlier, "<9"):
        add(client, alice, "lab_results", test_name="Platelets", result_value=written, unit="K/uL", lab_date=day(-2), reference_low=30, reference_high=400)
    assert found(client, alice) == []
    [item] = found(client, alice, "measures")
    assert (item["latest"], item["place"], item["said"]) == ("<9 K/uL", None, "The lab's range is 30 to 400.")


@pytest.mark.parametrize(("usual", "recent", "raised"), [(8.0, 7.2, True), (8.0, 7.21, False), (400, 360, True), (400, 361, False)])
def test_exactly_a_tenth_from_usual_is_raised(home, usual, recent, raised):
    client, alice, *_ = home
    for week in range(8):
        reading(client, alice, "Sleep", usual, -60 + week * 5, "hours")
    for offset in (-3, -2, -1):
        reading(client, alice, "Sleep", recent, offset, "hours")
    assert kinds(client, alice) == (["unusual"] if raised else [])


@pytest.mark.parametrize(
    ("readings", "raised"),
    [
        (((129, 70), (130, 70), (130, 70)), False),
        (((130, 70), (130, 70), (130, 70)), True),
        (((120, 79), (120, 80), (120, 80)), False),
        (((120, 80),) * 3, True),
    ],
)
def test_an_average_is_compared_with_the_limit_before_it_is_rounded(home, born, readings, raised):
    client, alice, *_ = home
    born(alice, ADULT)
    for offset, (upper, lower) in zip((-3, -2, -1), readings, strict=True):
        pressure(client, alice, upper, lower, offset)
    assert kinds(client, alice) == (["pressure"] if raised else [])


@pytest.mark.parametrize(("values", "raised"), [((60, 50, 41), True), ((60, 50, 45.9), True), ((60, 50, 46.1), False), ((60, 62, 41), False)])
def test_falling_toward_the_only_limit_is_raised_like_rising_toward_one(home, values, raised):
    client, alice, *_ = home
    for place, value in enumerate(values):
        lab(client, alice, value, -90 + 30 * place, name="HDL Cholesterol", low=40, high=None)
    assert kinds(client, alice) == (["edge"] if raised else [])
    if raised:
        assert "its last three results came closer and closer to the bottom of it" in found(client, alice)[0]["ask"]
