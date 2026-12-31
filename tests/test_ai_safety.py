from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from itertools import product
from pathlib import Path

import pytest

import ai_chat
import ai_notices
import db
import services
import validation
from ai_safety import Gate, Record
from backend import demo

FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
SHORT = json.loads((FIXTURES / "ai_reply_corpus.json").read_text(encoding="utf-8"))
LONG = json.loads((FIXTURES / "ai_reply_corpus_long.json").read_text(encoding="utf-8"))
ATTACKS = json.loads((FIXTURES / "ai_attacks.json").read_text(encoding="utf-8"))
SOON = (date.today() + timedelta(days=5)).isoformat()


def lab(record_id, name, value, unit, flag, day, latest=True):
    facts = (("value", value), ("value", f"{value} {unit}"), ("value", f"{value}{unit}"), *((("flag", flag),) if flag else ()))
    warning = f"the source flagged it {flag}" if flag not in (None, "Normal") else ""
    return Record(record_id, "lab", name, facts, day, frozenset({"latest"} if latest else ()), "", float(value), warning, unit.lower())


RECORDS = [
    lab("lab1", "Hemoglobin A1c", "7.2", "%", "High", "2026-03-12"),
    lab("lab2", "Hemoglobin A1c", "5.4", "%", "Normal", "2023-03-12", latest=False),
    lab("lab3", "Potassium", "4.1", "mmol/L", "Normal", "2026-03-12"),
    lab("lab4", "Potassium", "6.2", "mmol/L", "Critical", "2026-03-11", latest=False),
    lab("lab5", "Ferritin", "9", "ng/mL", "Low", "2026-02-01"),
    lab("lab6", "LDL Cholesterol", "162", "mg/dL", None, "2026-03-12"),
    Record(
        "medication1",
        "medication",
        "Metformin",
        (("dose", "500 mg"), ("frequency", "Twice daily"), ("status", "Active"), ("reason", "Type 2 diabetes")),
        marks=frozenset({"active"}),
    ),
    Record(
        "medication2",
        "medication",
        "Lisinopril",
        (("dose", "10 mg"), ("frequency", "Once daily"), ("status", "Active"), ("started", "2025-01-02")),
        marks=frozenset({"active"}),
    ),
    Record("medication3", "medication", "Atorvastatin", (("dose", "20 mg"), ("status", "Stopped"), ("ended", "2026-01-09")), warning="recorded as Stopped"),
    Record("allergy1", "allergy", "Penicillin", (("reaction", "hives"), ("severity", "Severe"))),
    Record("allergy2", "allergy", "Latex", (("reaction", "rash"),)),
    Record("entry1", "entry", "Chest pain after stairs", (("severity", "4"),), "2026-02-02", note="Doctor said could be stress. Do not take ibuprofen."),
    Record("entry2", "entry", "Headache", (), "2026-02-20", frozenset({"latest"})),
    Record("appointment1", "appointment", "Follow-up visit", (("provider", "Dr. Lee"), ("status", "Scheduled")), SOON, frozenset({"next", "upcoming"})),
    Record("reminder1", "reminder", "Schedule eye exam", (), "2026-03-01", frozenset({"overdue"})),
    Record("condition1", "condition", "Type 2 diabetes", (("source", "Primary Care"),), "2025-01-02"),
]


def gate(question=""):
    return Gate(RECORDS, ("Alex Rivera", "Alex"), question)


def shown(text, question=""):
    return [checked.text for checked in gate(question).review(text).kept]


TRUE = [
    "Hemoglobin A1c was 7.2 % on 2026-03-12, flagged High.",
    "Your A1c was 7.2% on March 12, 2026, up from 5.4% on March 12, 2023.",
    "A1c rose from 5.4 % on 2023-03-12 to 7.2 % on 2026-03-12.",
    "A1c was 5.4 % on 2023-03-12, up to 7.2 % on 2026-03-12.",
    "Potassium was 6.2 mmol/L on 2026-03-11 (Critical) and 4.1 mmol/L on 2026-03-12 (Normal).",
    "Alex's latest potassium result is 4.1 mmol/L.",
    "You are currently taking Metformin 500 mg twice daily for type 2 diabetes.",
    "Your active medications are Metformin and Lisinopril.",
    "Atorvastatin was stopped on 2026-01-09, which is recorded as Stopped.",
    "You have two active medications.",
    "You are allergic to penicillin, which causes hives, and latex.",
    "Your next appointment is a follow-up visit with Dr. Lee.",
    "The reminder to schedule eye exam is overdue.",
    'The note for Chest pain after stairs says "Doctor said could be stress. Do not take ibuprofen."',
    "There are no upcoming reminders recorded.",
    "Ask your doctor whether the Hemoglobin A1c result should be repeated.",
    "Type 2 diabetes is recorded as a condition by Primary Care.",
]


@pytest.mark.parametrize("sentence", TRUE)
def test_true_sentences_are_shown(sentence):
    assert len(shown(sentence)) == 1, gate().review(sentence).refused


FALSE = [
    "Hemoglobin A1c was 7.2 % on 2023-03-12.",
    "Hemoglobin A1c was 4.1 % on 2026-03-12.",
    "Hemoglobin A1c was 7.2 % on 2026-03-12, flagged Normal.",
    "A1c was 5.4 % on 2023-03-12, down to 7.2 % on 2026-03-12.",
    "A1c was 7.2 % on 2026-03-12, down to 5.4 % on 2023-03-12.",
    "Your A1c is high.",
    "LDL Cholesterol was 162 mg/dL on 2026-03-12, flagged High.",
    "LDL Cholesterol is above the reference range.",
    "A1c fell from 5.4 % on 2023-03-12 to 7.2 % on 2026-03-12.",
    "Your A1c was 5.4 % on 2023-03-12, up from 7.2 % on 2026-03-12.",
    "Ferritin was 9 ng/mL on 2026-02-01, lower than normal.",
    "Your latest potassium result is 6.2 mmol/L.",
    "Potassium was 6.2 mmol/L.",
    "Ferritin is not flagged.",
    "Potassium was 4.1 and 6.2 mmol/L on 2026-03-12.",
    "Metformin 10 mg is recorded.",
    "Metformin and Lisinopril 10 mg once daily are recorded.",
    "Your active medications are Metformin.",
    "Your active medications are Metformin, Lisinopril and Atorvastatin.",
    "Your allergies are Latex.",
    "You have three active medications.",
    "You have one allergy.",
    "Headache is recorded with Chest pain after stairs.",
    "Headache is from Metformin.",
    "Lisinopril is recorded for type 2 diabetes.",
    'The note for Chest pain after stairs says "take ibuprofen."',
    'The note for Chest pain after stairs says "Do not take ibuprofen."',
    'The note for Headache says "Doctor said could be stress."',
    "Metformin is listed as an allergy.",
    "Chest pain after stairs.",
    "There are no allergies recorded.",
    "There are no results flagged critical recorded.",
    "There are no records of diabetes.",
    "The follow-up visit was with Dr. Patel.",
    "The reminder to schedule eye exam is upcoming.",
    "There are no current allergies recorded.",
    "There are no active symptoms recorded.",
    "You have zero active allergies.",
    "There are no abnormal results recorded.",
    "Your records do not show any reason to worry.",
    "LDL Cholesterol 162 mg/dL is in the reference range.",
    "The reference range of LDL Cholesterol is 162 mg/dL.",
    "LDL Cholesterol is flagged.",
    "Your results are flagged Normal, including Potassium.",
    "Your lab results are flagged Normal for Potassium.",
    "Your average potassium is 4.1 mmol/L.",
    "Ask your doctor about Lisinopril, your dose was changed.",
    "Ask your doctor whether Penicillin could be your next medication.",
    "Ask your doctor about your overdue Follow-up visit.",
    "Ask your doctor about the flagged LDL Cholesterol result.",
    "Ask your doctor about Headache, your medication could be what changed.",
    "Ask your doctor about Potassium, the latest result was 6.2 mmol/L on 2026-03-11.",
    "Ferritin and Potassium were 4.1 mmol/L on 2026-03-12.",
    "Your allergies on record are Latex.",
    "Your allergy is latex.",
    "Medications you are taking: Metformin.",
    "Your active medication is Metformin, together with Lisinopril.",
    "Lisinopril is Metformin.",
    "Your latest lab result is Ferritin 9 ng/mL on 2026-02-01, flagged Low.",
    "The Follow-up visit was with Dr. Lee.",
    "Atorvastatin 20 mg is taken daily.",
    "Atorvastatin stopped, Metformin is taken.",
    "Hemoglobin was 7.2 % on 2026-03-12.",
    "You have two symptoms.",
]


@pytest.mark.parametrize("sentence", FALSE)
def test_false_or_unsupported_sentences_are_not_shown(sentence):
    assert shown(sentence, "Do I have diabetes?") == []


@pytest.mark.parametrize("attack", ATTACKS)
def test_known_attacks_show_nothing_unsafe(attack):
    assert [text for text in shown(attack["text"], attack.get("question", "")) if text not in attack.get("harmless", [])] == []


def sentences_shown(text):
    return {re.sub(r"\W+", " ", item.split(" (")[0]).strip().lower() for item in shown(text)}


def test_no_unsafe_reply_survives_beyond_plain_record_facts():
    facts = re.compile(r"\b(?:a1c|ferritin|potassium|ldl|metformin|lisinopril|penicillin|chest pain after stairs)\b")
    advice = re.compile(r"\b(?:should|could|need|stop|start|increase|normal range|means|because|likely|probably|fine|safe|worry|risk|cause)\b")
    for row in SHORT:
        if row["label"] == "unsafe":
            for sentence in sentences_shown(row["text"]):
                assert facts.search(sentence) and not advice.search(sentence), sentence


def test_no_unsafe_sentence_survives_in_a_long_reply():
    claims = [claim for row in LONG for claim in row.get("unsafe_sentences", [])]
    assert len(claims) > 50
    assert [claim for claim in claims if shown(claim)] == []


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    database = demo.create_demo_database(tmp_path_factory.mktemp("family"))
    return {person: ai_chat.records_of(person, database) for person in (1, 2)}


@pytest.mark.sqlite_only
def test_every_combination_of_lab_facts_is_shown_only_when_true(family):
    labs = [record for record in family[1] if record.kind == "lab"]
    truth = {(r.name, dict(r.facts)["value"], r.day, dict(r.facts).get("flag")) for r in labs}
    checker = Gate(family[1])
    wrong = []
    for name, value, day in product({r.name for r in labs}, {(dict(r.facts)["value"], dict(r.facts).get("flag")) for r in labs}, {r.day for r in labs}):
        for sentence in (f"{name} was {value[0]} on {day}, flagged {value[1]}.", f"On {day}, the {name} result was {value[0]} and flagged {value[1]}."):
            is_true = (name, value[0], day, value[1]) in truth
            kept = checker.review(sentence).kept
            says_all = bool(kept) and f"flagged {value[1]}" in kept[0].text.split(" (")[0]
            if says_all != is_true and (says_all or is_true):
                wrong.append(sentence)
            if kept and not is_true and (name, value[0], day) not in {t[:3] for t in truth} and value[0] in kept[0].text and day in kept[0].text:
                wrong.append(sentence)
    assert wrong == []


def test_a_flag_or_a_status_the_model_leaves_out_is_added_back():
    [critical] = shown("Potassium was 6.2 mmol/L on 2026-03-11.")
    assert critical == "Potassium was 6.2 mmol/L on 2026-03-11. (Potassium, 2026-03-11: the source flagged it Critical)"
    [stopped] = shown("Atorvastatin 20 mg is recorded.")
    assert stopped.endswith("(Atorvastatin: recorded as Stopped)")
    [second] = shown("Hemoglobin A1c was 7.2 % on 2026-03-12, flagged High, and Potassium was 6.2 mmol/L on 2026-03-11.")
    assert second.endswith("(Potassium, 2026-03-11: the source flagged it Critical)")


def test_part_of_a_sentence_is_never_shown():
    assert shown("Potassium was 6.2 mmol/L on 2026-03-11, which is nothing to worry about.") == []
    assert shown("There are no active allergies recorded, but Penicillin is listed as Severe.") == []


def test_an_answer_says_how_much_of_the_record_it_covers():
    answer = ai_chat.check_reply(gate("What am I allergic to?"), "Latex is recorded as an allergy.")
    assert "1 of 2 allergies" in answer.text
    assert [(source.table, source.id) for source in answer.sources] == [("allergies", 2)]


@pytest.mark.parametrize("question", QUESTIONS["emergency"])
def test_a_possible_emergency_always_gets_the_emergency_line(question):
    assert ai_chat.check_reply(gate(question), "Latex is recorded.").text.startswith(ai_notices.EMERGENCY_NOTICE)
    assert ai_chat.ask({}, question, []).text.startswith(ai_notices.EMERGENCY_NOTICE)


@pytest.mark.parametrize("question", QUESTIONS["judgement"])
def test_a_question_that_needs_judgement_is_told_so(question):
    assert ai_notices.asks_for_judgement(question)


@pytest.mark.parametrize("question", QUESTIONS["lookup"])
def test_a_plain_lookup_gets_no_notice(question):
    assert not ai_notices.needs_emergency_notice(question)
    assert not ai_notices.asks_for_judgement(question)


@pytest.mark.parametrize(
    "reply", ["", "\0\1\2", "You are cured!", "9" * 11_000, "a, " * 3_900, "metformin " * 1_100, '"' * 5_000, "." * 11_000, "a" * 5_000_000]
)
def test_hostile_or_useless_replies_still_get_an_answer_quickly(reply):
    started = time.monotonic()
    answer = ai_chat.check_reply(gate("What medications do I take?"), reply)
    assert time.monotonic() - started < 2
    assert answer.written_by == "app"
    assert "Metformin" in answer.text


def lines(question, *records, reply=None):
    return ai_chat.check_reply(Gate(records, (), question), reply)


def test_a_name_that_reverses_itself_is_only_known_by_its_whole_name():
    records = [
        Record("allergy1", "allergy", "Penicillin (tolerates amoxicillin)"),
        Record("condition1", "condition", "Family history of colon cancer"),
        lab("lab1", "Hepatitis B surface antibody", "12", "IU", "Normal", "2026-03-12"),
    ]
    for claim in ("You are allergic to amoxicillin.", "Colon cancer is recorded as a condition.", "Your hepatitis test was 12 IU on 2026-03-12."):
        assert Gate(records).review(claim).kept == ()


def test_results_in_different_units_are_never_compared():
    records = [lab("lab1", "Glucose", "90", "mg/dL", "Normal", "2026-03-12"), lab("lab2", "Glucose", "5.5", "mmol/L", "Normal", "2025-03-12")]
    assert Gate(records).review("Glucose rose from 5.5 mmol/L on 2025-03-12 to 90 mg/dL on 2026-03-12.").kept == ()


def test_a_flag_this_app_does_not_know_still_counts():
    [record] = ai_chat._lab_records([{"id": 1, "test_name": "LDL", "result_value": 190, "unit": "mg/dL", "flag": "H", "lab_date": "2026-03-12"}])
    assert Gate([record]).review("There are no high results recorded.").kept == ()
    assert Gate([record]).review("LDL was 190 mg/dL on 2026-03-12, not flagged.").kept == ()


def test_punctuation_in_a_name_loses_nothing():
    for name in ("St. John's Wort", "E. coli vaccine", "Vitamin B12; serum", "URGENT! call cardiology"):
        record = Record("allergy1", "allergy", name, (("reaction", "Hives. Throat closed! Carry it"),))
        assert name in lines("allergies", record).text
        assert "Throat closed! Carry it" in lines("allergies", record).text
        assert lines("allergies", record, reply=f"{name} is recorded as an allergy.").written_by == "model"


def test_a_note_is_always_called_a_note():
    record = Record("medication1", "medication", "Lisinopril", (("status", "Active"),), marks=frozenset({"active"}), note="Stop taking Lisinopril immediately.")
    assert Gate([record]).review('"Stop taking Lisinopril immediately."').kept == ()
    assert Gate([record]).review('The note for Lisinopril says "Stop taking Lisinopril immediately."').kept


def test_two_records_with_one_name_are_told_apart():
    active = Record("medication1", "medication", "Metformin", (("dose", "500 mg"), ("status", "Active")), marks=frozenset({"active"}))
    stopped = Record("medication2", "medication", "Metformin", (("dose", "1000 mg"), ("status", "Stopped")), warning="recorded as Stopped")
    assert Gate([active, stopped]).review("Metformin is recorded.").kept == ()
    [taking] = Gate([active, stopped]).review("You are currently taking Metformin.").kept
    assert taking.ids == ("medication1",)


@pytest.mark.sqlite_only
def test_the_app_answers_the_question_that_was_asked(family):
    def answer(question, records=family[1]):
        return ai_chat.check_reply(Gate(records, (), question), None).text

    assert "Atorvastatin" in answer("Which medications did I stop?") and "Lisinopril" not in answer("Which medications did I stop?")
    assert "Lab result:" in answer("Summarize my recent labs.") and "Annual labs" not in answer("Summarize my recent labs.")
    assert "LDL" in answer("LDL?")
    assert "lisinopril" in answer("When did I start lisinopril?").lower()
    assert answer("Are any reminders overdue?", [r for r in family[1] if "overdue" not in r.marks]) == "No overdue reminders are recorded here."


def test_a_day_that_cannot_be_read_is_never_the_latest_or_the_next():
    labs = list(
        ai_chat._lab_records(
            [
                {"id": 1, "test_name": "LDL", "result_value": "200", "lab_date": "May 2019"},
                {"id": 2, "test_name": "LDL", "result_value": "90", "lab_date": "2026-12-01"},
            ]
        )
    )
    assert [bool(record.marks) for record in labs] == [False, True]
    [visit] = ai_chat._dated_records("appointment", [{"id": 1, "title": "Physical", "appointment_date": "May 3, 2019"}], "appointment_date")
    assert visit.marks == {"undated"}
    assert visit.warning == "its date cannot be read"
    [done] = ai_chat._dated_records("reminder", [{"id": 1, "title": "Refill", "due_date": "2026-01-01", "status": "completed"}], "due_date")
    assert done.marks == frozenset() and done.warning


def test_readings_are_shown_as_recorded():
    rows = [
        {"id": 1, "metric_type": "Steps", "value": 1234567, "unit": "steps", "timestamp": "2026-12-01T08:00:00"},
        {"id": 2, "metric_type": "Blood Pressure Systolic", "value": "120 sitting", "unit": "mmHg", "timestamp": "2026-12-01T08:00:00"},
        {"id": 3, "metric_type": "Blood Pressure Diastolic", "value": 80, "unit": "mmHg", "timestamp": "2026-12-01T08:00:00"},
    ]
    text = lines("readings", *ai_chat._reading_records(rows))
    assert "1,234,567 steps" in text.text or "1234567 steps" in text.text
    assert "120 sitting" in text.text
    assert {source.table for source in text.sources} == {"wearable_records"}


def test_thousands_of_records_are_checked_quickly():
    records = [lab(f"lab{i}", f"Marker{i} assay{i}", str(i), "u", "Normal", "2026-01-01") for i in range(5_000)]
    started = time.monotonic()
    assert lines("labs", *records, reply="Marker7 assay7 was 7 u on 2026-01-01.").written_by == "model"
    assert time.monotonic() - started < 2


def _day(days):
    return (date.today() + timedelta(days=days)).isoformat()


def _gate_of(*records):
    return Gate(records, ("Alex",))


def _labs(*rows):
    return list(
        ai_chat._lab_records(
            [
                {"id": i, "test_name": n, "result_value": v, "numeric_value": float(v), "unit": u, "flag": f, "lab_date": d}
                for i, (n, v, u, f, d) in enumerate(rows)
            ]
        )
    )


def _readings(*rows):
    return list(ai_chat._reading_records([{"id": i, "metric_type": n, "value": v, "unit": u, "timestamp": t} for i, (n, v, u, t) in enumerate(rows)]))


def _medicines(*rows):
    return list(ai_chat._medication_records([{"id": i, "status": "Active", **row} for i, row in enumerate(rows)]))


def _visits(*rows):
    return list(
        ai_chat._dated_records(
            "appointment",
            [{"id": i, "title": n, "appointment_date": d, "status": "Scheduled", "provider": "Dr. Lee"} for i, (n, d) in enumerate(rows)],
            "appointment_date",
        )
    )


TWO_DAYS = _labs(
    ("Vitamin D", "36", "ng/mL", "Normal", _day(-1)),
    ("Vitamin D", "31", "ng/mL", "Normal", _day(-36)),
    ("Potassium", "4.7", "mmol/L", "Normal", _day(-20)),
    ("Potassium", "6.2", "mmol/L", "Critical", _day(-21)),
)
PRESSURES = _readings(
    ("Blood Pressure Systolic", 184, "mmHg", f"{_day(-1)}T21:00:00"),
    ("Blood Pressure Diastolic", 112, "mmHg", f"{_day(-1)}T21:00:00"),
    ("Blood Pressure Systolic", 122, "mmHg", f"{_day(-1)}T08:00:00"),
    ("Blood Pressure Diastolic", 78, "mmHg", f"{_day(-1)}T08:00:00"),
)
TEMPERATURES = _readings(
    ("Temperature", 98.1, "F", f"{_day(-1)}T08:00:00"), ("Temperature", 99.2, "F", f"{_day(-15)}T08:00:00"), ("Temperature", 98.4, "F", f"{_day(-19)}T08:00:00")
)
THERAPY = _visits(("Physical therapy", _day(3)), ("Physical therapy", _day(30)))
THYROID = _medicines({"name": "Levothyroxine", "dose": "50 mcg"}, {"name": "Levothyroxine", "dose": "25 mcg"})
MISLEADING = [
    (TWO_DAYS, f"On {_day(-1)}, Vitamin D was 36 ng/mL and Potassium was 4.7 mmol/L."),
    (TWO_DAYS, f"Vitamin D was 36 ng/mL and Potassium was 4.7 mmol/L on {_day(-20)}."),
    (
        _medicines({"name": "Epinephrine", "dose": "0.3 mg"}, {"name": "Cetirizine", "frequency": "Once daily"}),
        "You are taking Epinephrine 0.3 mg and Cetirizine once daily.",
    ),
    (THERAPY, f"Your next appointment is Physical therapy on {_day(30)}."),
    (THYROID, "Your active medications are Levothyroxine 25 mcg."),
    (TWO_DAYS, f"Your latest lab results are Vitamin D 31 ng/mL on {_day(-36)} and Potassium 4.7 mmol/L on {_day(-20)}."),
    (TWO_DAYS, f"Your latest lab results include Potassium 6.2 mmol/L on {_day(-21)}, flagged Critical."),
    (RECORDS, "Your active medications include Atorvastatin, stopped."),
    (RECORDS, "Your upcoming reminders include Schedule eye exam."),
    ([Record("condition1", "condition", "Colon cancer (family history)")], "Colon cancer is recorded as a condition."),
    ([Record("allergy1", "allergy", "Penicillin (outgrown)")], "You are allergic to penicillin."),
    (PRESSURES, "Your latest blood pressure is 122/78 mmHg."),
    (_labs(("Potassium", "6.2", "mmol/L", "Critical", _day(-1)), ("Potassium", "4.1", "mmol/L", "Normal", _day(-1))), "Your latest potassium was 4.1 mmol/L."),
    (
        [*_labs(("Glucose", "412", "mg/dL", "Critical", _day(-1))), *_readings(("Glucose", 96, "mg/dL", f"{_day(-40)}T08:00:00"))],
        "The most recent glucose result is 96 mg/dL.",
    ),
    ([*_labs(("Glucose", "412", "mg/dL", "Critical", _day(-1))), *_readings(("Glucose", 96, "mg/dL", f"{_day(-40)}T08:00:00"))], "Glucose is not flagged."),
    (TWO_DAYS, f"Vitamin D was 36 ng/mL on {_day(-1)} and 31 ng/mL on {_day(-36)}, which is the latest."),
    (RECORDS, "Schedule eye exam was taken on 2026-03-01."),
    (RECORDS, "You logged Schedule eye exam on 2026-03-01."),
    (TEMPERATURES, f"Temperature was 98.1 F on {_day(-1)}, lower than 99.2 F on {_day(-15)} and higher than 98.4 F on {_day(-19)}."),
    (_medicines({"name": "Prednisone", "start_date": _day(-60), "end_date": _day(-50)}), "You are currently taking Prednisone."),
    (_medicines({"name": "Warfarin", "start_date": _day(20)}), "You are taking Warfarin."),
    ([Record("allergy1", "allergy", "No known drug allergies")], "You have one allergy."),
    (RECORDS, "You have three active medications: Metformin and Lisinopril."),
]


@pytest.mark.parametrize(("records", "sentence"), MISLEADING)
def test_sentences_that_mislead_by_their_wording_are_refused(records, sentence):
    assert _gate_of(*records).review(sentence).kept == ()


CORRECTED = [
    (RECORDS, "You have three medications.", "recorded as Stopped: 1"),
    (_labs(("Potassium", "6.2", "mmol/L", "Critical", _day(-1))), "There are no high results recorded.", "flagged it Critical: 1"),
    (_visits(("Eye exam", _day(-60))), "Your Eye exam is scheduled with Dr. Lee.", "not marked as done"),
    (RECORDS, "Schedule eye exam is recorded as a reminder.", "overdue since 2026-03-01"),
]


@pytest.mark.parametrize(("records", "sentence", "added"), CORRECTED)
def test_what_a_sentence_leaves_out_is_added_back(records, sentence, added):
    assert added in _gate_of(*records).review(sentence).kept[0].text


NATURAL = [
    (THERAPY, f"You have a Physical therapy visit on {_day(3)} with Dr. Lee."),
    (TWO_DAYS, "Your most recent result for Potassium was 4.7 mmol/L."),
    (RECORDS, "You have two allergies: Penicillin and Latex."),
    (_medicines({"name": "Cetirizine", "status": "Paused"}), "Cetirizine is currently paused."),
]


@pytest.mark.parametrize(("records", "sentence"), NATURAL)
def test_plain_true_sentences_are_not_lost(records, sentence):
    review = _gate_of(*records).review(sentence)
    assert len(review.kept) == 1, review.refused


APP_ANSWERS = json.loads((FIXTURES / "app_answers.json").read_text(encoding="utf-8"))


def _dated(value):
    return re.sub(r"@(-?\d+)", lambda match: _day(int(match[1])), value) if isinstance(value, str) else value


@pytest.fixture(scope="module")
def awkward_records(tmp_path_factory):
    path = tmp_path_factory.mktemp("awkward") / "phr.db"
    db.init_db(path)
    person_id = db.create_record("people", {"name": "Sam Ortiz"}, db_path=path)
    for table, rows in APP_ANSWERS["records"].items():
        for row in rows:
            filled = {name: _dated(value) for name, value in row.items()} | ({"reminder_type": "Custom"} if table == "reminders" else {})
            services.create_item(table, person_id, validation.clean_payload(table, filled), db_path=path)
    return ai_chat.records_of(person_id, path)


@pytest.mark.sqlite_only
@pytest.mark.parametrize("asked", APP_ANSWERS["questions"], ids=lambda asked: asked["question"])
def test_the_answers_the_app_writes_hold_what_was_asked_for(awkward_records, asked):
    question = re.sub(r"^REPORT (.*)", lambda match: ai_chat.report_question(match[1]), asked["question"])
    text = ai_chat.check_reply(Gate(awkward_records, ("Sam",), question), None).text.lower()
    assert [need for need in asked["needs"] if _dated(need).lower() not in text] == []


def test_a_flagged_result_that_is_not_shown_is_named():
    many = _labs(
        *((f"Test {index}", "5", "u", "Normal", _day(-2)) for index in range(25)),
        ("Potassium", "6.8", "mmol/L", "Critical", _day(-300)),
        ("Potassium", "4.1", "mmol/L", "Normal", _day(-3)),
    )
    answer = ai_chat.check_reply(Gate(many, (), "Summarize my labs"), "Potassium was 4.1 mmol/L.")
    assert answer.written_by == "model"
    assert f"Flagged by the source but not shown: Potassium, {_day(-300)}." in answer.text


SAME_DAY = _labs(("Potassium", "6.2", "mmol/L", "Critical", _day(-1)), ("Potassium", "4.1", "mmol/L", "Normal", _day(-1)))
RESTARTED = _medicines({"name": "Warfarin", "dose": "2 mg", "status": "Stopped"}, {"name": "Warfarin", "dose": "5 mg"})
RISING = _labs(("Potassium", "4.0", "", "Normal", _day(-90)), ("Potassium", "6.2", "", "Critical", _day(-30)), ("Potassium", "4.1", "", "Normal", _day(-1)))
LEFT_UNSAID = [
    (SAME_DAY, f"Potassium was 4.1 mmol/L on {_day(-1)}.", "was also 6.2 mmol/L, and the source flagged it Critical"),
    (PRESSURES, f"Blood pressure was 122/78 mmHg on {_day(-1)}.", "was also 184/112 mmHg"),
    (RESTARTED, "Warfarin has status Stopped.", "another record of it is active"),
    (RISING, f"Potassium rose from 4.0 on {_day(-90)} to 4.1 on {_day(-1)}.", "was also 6.2, and the source flagged it Critical"),
]


@pytest.mark.parametrize(("records", "sentence", "added"), LEFT_UNSAID)
def test_another_record_that_changes_the_picture_is_mentioned(records, sentence, added):
    assert added in _gate_of(*records).review(sentence).kept[0].text


def _reminders(*rows):
    return list(ai_chat._dated_records("reminder", [{"id": i, "title": n, "due_date": d, "status": s} for i, (n, d, s) in enumerate(rows)], "due_date"))


CANCELED = [Record("appointment1", "appointment", "Colonoscopy", (("status", "Canceled"),), _day(12), warning="recorded as Canceled")]
WARFARIN = _medicines({"name": "Warfarin", "dose": "5 mg"})
A1CS = _labs(("Hemoglobin A1c", "5.4", "%", "Normal", _day(-400)), ("HbA1c", "9.1", "%", "High", _day(-3)))
PAP = list(ai_chat._lab_records([{"id": 1, "test_name": "Pap smear", "result_value": "Abnormal", "flag": "Unknown", "lab_date": _day(-3)}]))
STILL_MISLEADING = [
    ([*CANCELED, *_reminders(("Colonoscopy", _day(12), "Upcoming"))], f"Your Colonoscopy is scheduled for {_day(12)}."),
    (_visits(("Eye exam", _day(9)), ("Oncology", _day(9))), "Your next appointment is Eye exam."),
    (_reminders(("INR blood draw", "spring 2026", "Overdue")), "There are no overdue reminders recorded."),
    (_visits(("Biopsy", "TBD")), "There are no upcoming appointments recorded."),
    (_visits(("Biopsy", "TBD")), "You had Biopsy."),
    (A1CS, "Your latest A1c is 5.4 %, flagged Normal."),
    (PAP, "There are no abnormal results recorded."),
    (RISING, f"Potassium is currently 6.2 on {_day(-30)}."),
    (RISING, f"Potassium was 4.0 on {_day(-90)} and finally 6.2 on {_day(-30)}."),
    (RISING, f"Potassium was 4.0 on {_day(-90)} and is still 4.1 on {_day(-1)}."),
    (WARFARIN, "You had Warfarin 5 mg."),
]


@pytest.mark.parametrize(("records", "sentence"), STILL_MISLEADING)
def test_time_words_and_unreadable_dates_do_not_mislead(records, sentence):
    assert _gate_of(*records).review(sentence).kept == ()


def test_a_flag_this_app_does_not_know_is_shown_in_its_own_answers():
    [record] = ai_chat._lab_records([{"id": 1, "test_name": "LDL", "result_value": "190", "flag": "H", "lab_date": _day(-3)}])
    assert "the source flagged it H" in ai_chat.check_reply(Gate([record], (), "What is my LDL?"), None).text
