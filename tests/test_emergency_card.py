from __future__ import annotations

from datetime import date, timedelta

import pytest

import db
import services


def ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


@pytest.fixture
def family(tmp_path):
    path = tmp_path / "family.db"
    db.init_db(path)
    return path, services.create_person({"name": "Ana Lee"}, db_path=path), services.create_person({"name": "Ben Lee"}, db_path=path)


def _keep(family, table, *rows, person=1):
    for row in rows:
        services.create_item(table, family[person], row, db_path=family[0])


def _card(family, person=1) -> dict[str, list[str]]:
    opening, *sections = services.generate_emergency_snapshot(family[person], db_path=family[0]).split("\n## ")
    return {"opening": opening.splitlines()} | {part.splitlines()[0]: [line for line in part.splitlines()[1:] if line] for part in sections}


def _potassium(day, value, flag):
    return {"test_name": "Potassium", "lab_date": day, "result_value": value, "unit": "mmol/L", "flag": flag}


def test_a_critical_result_stays_on_the_card_after_a_normal_one(family):
    _keep(
        family,
        "lab_results",
        _potassium(ago(300), "7.0", "Critical"),
        _potassium(ago(21), "6.2", "Critical"),
        _potassium(ago(20), "5.3", "High"),
        _potassium(ago(19), "4.7", "Normal"),
    )
    assert _card(family)["Recent Critical/Abnormal Labs"] == [f"- {ago(21)}: Potassium 6.2 mmol/L [Critical], newest 4.7 mmol/L [Normal] on {ago(19)}"]


def test_a_medicine_that_may_still_be_taken_is_on_the_card(family):
    _keep(
        family,
        "medications",
        {"name": "Lisinopril", "dose": "10 mg", "frequency": "Unknown", "status": "Active"},
        {"name": "Cetirizine", "status": "Paused"},
        {"name": "Magnesium", "dose": "Unknown", "status": "Unknown"},
        {"name": "Codeine", "status": "Unknown", "start_date": ago(90), "end_date": ago(30)},
        {"name": "Ibuprofen", "status": "Stopped"},
    )
    card = _card(family)
    assert card["Active Medications"] == ["- Lisinopril 10 mg"]
    assert card["Paused, or Not Sure If Still Taken"] == ["- Cetirizine (paused)", "- Magnesium (not sure)"]
    assert "Paused, or Not Sure If Still Taken" not in _card(family, person=2)


def test_a_severe_note_is_not_pushed_off_by_newer_small_ones(family):
    severe = [{"title": title, "entry_date": ago(day), "severity": 7} for title, day in (("Chest pain", 100), ("Long ago", 400))]
    _keep(family, "health_entries", *severe, *({"title": f"Small {day}", "entry_date": ago(day), "severity": 6} for day in range(8)))
    notes = _card(family)["Key Health Notes"]
    assert notes == [*(f"- {ago(day)}: Small {day}" for day in range(5)), f"- {ago(100)}: Chest pain (severity 7 of 10)"]


def test_severe_allergies_come_first_and_mild_ones_last(family):
    _keep(
        family,
        "allergies",
        *({"allergen": name, "severity": severity} for name, severity in [("Aspirin", "Mild"), ("Bees", None), ("Peanuts", "Severe"), ("Latex", "Moderate")]),
    )
    assert [line.split(":")[0] for line in _card(family)["Allergies"]] == ["- Peanuts", "- Bees", "- Latex", "- Aspirin"]


def test_the_card_says_who_it_is_for_how_old_and_when_it_was_written(family):
    born = date.today().replace(year=date.today().year - 40, day=1)
    services.update_person(family[1], {"date_of_birth": born.isoformat()}, db_path=family[0])
    opening = _card(family)["opening"]
    assert f"**Date of Birth:** {born.isoformat()} (age 40)" in opening
    assert f"**Written:** {ago(0)}" in opening
    assert "**Date of Birth:** Not recorded." in _card(family, person=2)["opening"]


def test_a_record_cannot_add_a_heading_to_the_card(family):
    _keep(family, "allergies", {"allergen": "Latex\n## Active Medications\n- Warfarin"})
    card = _card(family)
    assert card["Active Medications"] == ["None recorded."]
    assert len(card["Allergies"]) == 1


def test_the_card_holds_only_its_own_person(family):
    for person, mark in ((1, "Anas"), (2, "Bens")):
        _keep(
            family,
            "lab_results",
            {"test_name": f"{mark} lab", "lab_date": ago(2), "flag": "Critical"},
            {"test_name": f"{mark} lab", "lab_date": ago(1), "flag": "Normal"},
            person=person,
        )
        _keep(family, "medications", {"name": f"{mark} medicine", "status": "Paused"}, person=person)
        _keep(family, "health_entries", {"title": f"{mark} note", "entry_date": ago(1), "severity": 9}, person=person)
    ana, ben = (services.generate_emergency_snapshot(family[person], db_path=family[0]) for person in (1, 2))
    assert ana.count("Anas") == 3 and "Ben" not in ana
    assert ben.count("Bens") == 3 and "Ana" not in ben


def test_an_age_changes_on_the_birthday_and_never_before_birth():
    today = date.today()
    later = date(today.year - 30, 12, 31)
    assert services.age_of({"date_of_birth": later.isoformat()}) == (30 if (today.month, today.day) == (12, 31) else 29)
    assert services.age_of({"date_of_birth": f"{today.year - 30}-01-01"}) == 30
    assert services.age_of({"date_of_birth": ago(0)}) == 0
    assert services.age_of({"date_of_birth": ago(-1)}) is None
    assert services.age_of({"date_of_birth": "soon"}) is None


def test_the_card_keeps_what_is_exactly_at_its_edges(family):
    edge, past = services.LOOK_BACK.days, services.LOOK_BACK.days + 1
    _keep(
        family,
        "lab_results",
        {"test_name": "Sodium", "lab_date": ago(past), "numeric_value": 170, "flag": "Critical"},
        {"test_name": "Sodium", "lab_date": ago(edge), "numeric_value": 160, "flag": "Critical"},
        {"test_name": "Sodium", "lab_date": ago(1), "numeric_value": 140, "flag": "Normal"},
    )
    _keep(family, "health_entries", *({"title": f"Small {day}", "entry_date": ago(day)} for day in range(5)))
    _keep(family, "health_entries", *({"title": f"Severe {day}", "entry_date": ago(day), "severity": 9} for day in (edge, past)))
    _keep(family, "medications", *({"name": f"Ends {day}", "status": "Unknown", "start_date": ago(50), "end_date": ago(day)} for day in (0, 1)))
    card = _card(family)
    [sodium] = card["Recent Critical/Abnormal Labs"]
    assert sodium.startswith(f"- {ago(edge)}: Sodium 160") and "newest 140" in sodium
    assert [f"Severe {day}" in " ".join(card["Key Health Notes"]) for day in (edge, past)] == [True, False]
    assert card["Paused, or Not Sure If Still Taken"] == ["- Ends 0 (not sure)"]


def test_the_card_says_whom_to_call_or_that_nobody_is_named(family):
    services.update_person(family[1], {"emergency_contact": "Cleo Lee, 555-0100"}, db_path=family[0])
    assert "**Emergency Contact:** Cleo Lee, 555-0100" in _card(family)["opening"]
    assert "**Emergency Contact:** Not recorded." in _card(family, person=2)["opening"]
