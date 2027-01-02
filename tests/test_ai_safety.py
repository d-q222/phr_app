from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from itertools import permutations, product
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


class _MarchFifteenth(date):
    @classmethod
    def today(cls):
        return cls(2026, 3, 15)


@pytest.fixture
def march_15(monkeypatch):
    monkeypatch.setattr(ai_chat, "date", _MarchFifteenth)
    monkeypatch.setattr("ai_safety.date", _MarchFifteenth)


def _texts(records, *sentences):
    return [[checked.text for checked in _gate_of(*records).review(sentence).kept] for sentence in sentences]


def _said_by_the_app(question, records):
    return ai_chat.check_reply(Gate(records, ("Alex",), question), None).text


def test_a_change_between_results_is_told_only_in_the_direction_it_went():
    zinc = _labs(("Zinc", "60", "ug/dL", "Normal", "2026-01-01"), ("Zinc", "61", "ug/dL", "Normal", "2026-02-01"))
    steady = _labs(("Zinc", "61", "ug/dL", "Normal", "2026-01-01"), ("Zinc", "61", "ug/dL", "Normal", "2026-02-01"))
    falling = _labs(("Zinc", "61", "ug/dL", "Normal", "2026-01-01"), ("Zinc", "60", "ug/dL", "Normal", "2026-02-01"))

    def told(records, first, last):
        sentences = [f"Zinc {way} from {first} ug/dL on 2026-01-01 to {last} ug/dL on 2026-02-01." for way in ("rose", "fell", "changed")]
        sentences += [
            f"Zinc was {last} ug/dL on 2026-02-01, {way} {first} ug/dL on 2026-01-01." for way in ("up from", "higher than", "down from", "lower than")
        ]
        return [way for way, kept in zip(("rose", "fell", "changed", "up", "higher", "down", "lower"), _texts(records, *sentences), strict=True) if kept]

    assert told(zinc, 60, 61) == ["rose", "changed", "up", "higher"]
    assert told(falling, 61, 60) == ["fell", "changed", "down", "lower"]
    assert told(steady, 61, 61) == []
    in_order = ["Zinc was 60 ug/dL on 2026-02-01, compared with 61 ug/dL on 2026-01-01.", "Zinc was 61 ug/dL on 2026-01-01, then 60 ug/dL on 2026-02-01."]
    out_of_order = ["Zinc was 61 ug/dL on 2026-01-01, compared with 60 ug/dL on 2026-02-01.", "Zinc was 60 ug/dL on 2026-02-01, then 61 ug/dL on 2026-01-01."]
    assert _texts(falling, *in_order, *out_of_order) == [*([said] for said in in_order), [], []]
    one_day = _labs(("Zinc", "60", "ug/dL", "Normal", "2026-02-01"), ("Zinc", "61", "ug/dL", "Normal", "2026-02-01"))
    assert _texts(one_day, "Zinc rose from 60 ug/dL on 2026-02-01 to 61 ug/dL on 2026-02-01.", "Zinc was 60 ug/dL on 2026-02-01, then 61 ug/dL.") == [[], []]


def test_stored_results_in_different_units_are_never_compared():
    glucose = _labs(("Glucose", "90", "mg/dL", "Normal", "2026-03-12"), ("Glucose", "5.5", "mmol/L", "Normal", "2025-03-12"))
    same = _labs(("Glucose", "90", "mg/dL", "Normal", "2026-03-12"), ("Glucose", "85", "mg/dL", "Normal", "2025-03-12"))
    assert _texts(glucose, "Glucose rose from 5.5 mmol/L on 2025-03-12 to 90 mg/dL on 2026-03-12.") == [[]]
    assert _texts(same, "Glucose rose from 85 mg/dL on 2025-03-12 to 90 mg/dL on 2026-03-12.") != [[]]
    rows = [
        {"id": 1, "test_name": "CRP", "result_value": "<5", "unit": "mg/L", "flag": "Normal", "lab_date": "2026-01-01"},
        {"id": 2, "test_name": "CRP", "result_value": "7", "numeric_value": 7.0, "unit": "mg/L", "flag": "Normal", "lab_date": "2026-02-01"},
    ]
    assert _texts(list(ai_chat._lab_records(rows)), "CRP rose from <5 mg/L on 2026-01-01 to 7 mg/L on 2026-02-01.") == [[]]


def test_readings_in_different_units_are_never_compared():
    when = ("2026-02-01T08:00:00", "2026-03-01T08:00:00")
    for units, is_shown in ((("kg", "lb"), False), (("kg", "kg"), True)):
        weights = _readings(*(("Weight", value, unit, day) for value, unit, day in zip((70, 154), units, when, strict=True)))
        [kept] = _texts(weights, f"Weight rose from 70 {units[0]} on 2026-02-01 to 154 {units[1]} on 2026-03-01.")
        assert bool(kept) == is_shown


def test_an_older_record_is_never_called_the_latest():
    temperatures = _readings(("Temperature", 98.1, "F", "2026-03-10T08:00:00"), ("Temperature", 99.2, "F", "2026-02-10T08:00:00"))
    labs = _labs(("Zinc", "61", "ug/dL", "Normal", "2026-03-10"), ("Zinc", "74", "ug/dL", "Normal", "2026-02-10"))
    assert _texts(
        temperatures, "Your latest readings include Temperature 99.2 F on 2026-02-10.", "Your latest readings include Temperature 98.1 F on 2026-03-10."
    ) == [[], ["Your latest readings include Temperature 98.1 F on 2026-03-10."]]
    assert _texts(labs, "Your latest lab results include Zinc 74 ug/dL on 2026-02-10.", "Your latest lab results include Zinc 61 ug/dL on 2026-03-10.") == [
        [],
        ["Your latest lab results include Zinc 61 ug/dL on 2026-03-10."],
    ]
    pressure = _readings(
        ("Blood Pressure Systolic", 120, "mmHg", "2026-03-01T08:00:00"),
        ("Blood Pressure Diastolic", 80, "mmHg", "2026-03-01T08:00:00"),
        ("Blood Pressure Systolic", 150, "mmHg", "2026-02-01T08:00:00"),
        ("Blood Pressure Diastolic", 95, "mmHg", "2026-02-01T08:00:00"),
    )
    newest, older = (f"Your latest readings include Blood pressure {said}." for said in ("120/80 mmHg on 2026-03-01", "150/95 mmHg on 2026-02-01"))
    assert _texts([*pressure, *temperatures], newest, older) == [[newest], []]
    for named in ("latest potassium", "latest result for potassium"):
        assert shown(f"Your {named} was 6.2 mmol/L on 2026-03-11.") == []
        assert len(shown(f"Your {named} was 4.1 mmol/L on 2026-03-12.")) == 1
    assert shown("Your latest lab result Ferritin was 9 ng/mL on 2026-02-01.") == []
    assert len(shown("Your latest lab result Potassium was 4.1 mmol/L on 2026-03-12.")) == 1
    assert shown("Your latest entry Chest pain after stairs is on 2026-02-02.") == []
    assert shown("Your latest entry Headache is on 2026-02-20.") == ['Your latest entry "Headache" is on 2026-02-20.']


def test_only_a_result_without_any_flag_is_called_not_flagged():
    unflagged = "LDL Cholesterol was 162 mg/dL, not flagged, on 2026-03-12."
    assert shown(unflagged) == [unflagged]
    assert shown("Potassium was 4.1 mmol/L, not flagged, on 2026-03-12.") == []
    assert shown("Ferritin was 9 ng/mL, not flagged, on 2026-02-01.") == []


def test_a_second_result_needs_its_own_date_or_a_word_that_orders_it():
    assert shown("A1c was 5.4 % on 2023-03-12 and 7.2 %.") == []
    assert shown("Potassium was 4.1 mmol/L on 2026-03-12 and on 2026-03-11.") == []
    assert len(shown("A1c was 5.4 % on 2023-03-12 and 7.2 % on 2026-03-12.")) == 1
    assert len(shown("A1c was 5.4 % on 2023-03-12 and rose to 7.2 %.")) == 1


def test_a_value_said_before_a_change_is_checked_too():
    records = _labs(("Zinc", "60", "u", "Normal", "2026-01-01"), ("Zinc", "99", "u", "Normal", "2026-02-01"), ("Zinc", "70", "u", "Normal", "2026-03-01"))
    change = "rose from 60 u on 2026-01-01 to 70 u on 2026-03-01."
    assert _texts(records, f"Zinc {change}", f"Zinc was 99 u, {change}") == [[f"Zinc {change}"], []]


def test_only_a_medicine_may_be_called_by_its_name_without_its_form():
    inhaler = _medicines({"name": "Albuterol inhaler"})
    assert _texts(inhaler, "You are currently taking Albuterol.") == [["You are currently taking Albuterol."]]
    cream = [Record("allergy1", "allergy", "Lanolin cream")]
    assert _texts(cream, "You are allergic to Lanolin.", "You are allergic to Lanolin cream.") == [[], ["You are allergic to Lanolin cream."]]


def test_a_severity_can_be_said_in_the_usual_ways_and_only_with_its_own_number():
    for said in ("had severity 4", "was 4/10", "was 4 out of 10"):
        assert len(shown(f"Chest pain after stairs {said}.")) == 1
        assert shown(f"Chest pain after stairs {said.replace('4', '5')}.") == []
    assert shown("Penicillin is rated severe.") == ["Penicillin is rated severe."]
    assert shown("Ferritin was 9 on 2026-02-01, flagged Low.") == ["Ferritin was 9 on 2026-02-01, flagged Low."]


def test_short_month_names_are_understood():
    autumn = _labs(("Zinc", "61", "ug/dL", "Normal", "2025-09-03"))
    for month in ("Sept", "Sep", "September"):
        assert [len(kept) for kept in _texts(autumn, f"Zinc was 61 ug/dL on {month} 3, 2025.", f"Zinc was 61 ug/dL on {month} 4, 2025.")] == [1, 0]
    for day in ("Mar 12, 2026", "Mar 12 2026", "12 Mar 2026"):
        assert len(shown(f"Potassium was 4.1 mmol/L on {day}.")) == 1
        assert shown(f"Potassium was 4.1 mmol/L on {day.replace('12', '11')}.") == []


def test_kept_sentences_are_shown_whole_and_titles_are_quoted_once():
    said = 'The reminder "Schedule eye exam" is overdue. The note for Headache says "Call Dr. Lee. Ask about sleep.". Latex is recorded as an allergy.'
    records = [*(record for record in RECORDS if record.name != "Headache"), Record("entry2", "entry", "Headache", note="Call Dr. Lee. Ask about sleep.")]
    assert _texts(records, said) == [
        [
            'The reminder "Schedule eye exam" is overdue.',
            'The note for "Headache" says "Call Dr. Lee. Ask about sleep.".',
            "Latex is recorded as an allergy.",
        ]
    ]
    wort = [Record("allergy1", "allergy", "St. John's Wort"), Record("allergy2", "allergy", "Latex")]
    both = ["St. John's Wort is recorded as an allergy.", "Latex is recorded as an allergy."]
    assert _texts(wort, " ".join(both)) == [both]
    assert shown("there are no upcoming reminders recorded.") == ["There are no upcoming reminders recorded."]
    quoted = 'The reminder "Schedule eye exam" is overdue.'
    assert shown(quoted) == shown("The reminder Schedule eye exam is overdue.") == [quoted]


def test_only_a_question_for_the_doctor_ends_with_a_question_mark():
    question = "Should the Hemoglobin A1c result be repeated?"
    assert shown(question)[0].startswith(question)
    assert shown("Metformin is active?") == []


def test_a_visit_named_like_its_place_is_still_found():
    [visit] = ai_chat._dated_records(
        "appointment", [{"id": 1, "title": "Dialysis", "location": "Dialysis", "appointment_date": "2026-03-01"}], "appointment_date"
    )
    assert _texts([visit], "Dialysis is on 2026-03-01.") != [[]]


def test_a_note_is_not_passed_off_as_something_the_record_says():
    records = [Record("medication1", "medication", "Lisinopril", (("status", "Active"),), marks=frozenset({"active"}), note="Ask about the cough.")]
    said, called_a_note = _texts(records, 'Lisinopril says "Ask about the cough."', 'Lisinopril has the note "Ask about the cough."')
    assert said == [] and len(called_a_note) == 1


def test_a_list_that_names_everything_may_say_include():
    whole = "Your active medications include Metformin and Lisinopril."
    assert shown(whole) == [whole]
    assert shown("Your active medications include Metformin and Atorvastatin.") == []
    assert len(shown("Your latest lab results are Hemoglobin A1c, 7.2 %, Potassium, 4.1 mmol/L, and LDL Cholesterol, 162 mg/dL.")) == 1
    assert shown("Your latest lab results are Hemoglobin A1c, 7.2 %, and Potassium, 4.1 mmol/L.") == []


def test_a_reminder_is_called_overdue_only_when_it_is():
    records = _reminders(("Refill", _day(9), "Upcoming"), ("Eye exam", "2026-03-01", "Overdue"))
    said = ['"Refill" is recorded as a reminder.', '"Eye exam" is on 2026-03-01.', '"Eye exam" was due on 2026-03-01.']
    assert _texts(records, *said) == [[one] for one in said]
    assert _texts(records, "Refill is overdue.", "Eye exam was on 2026-03-01.") == [[], []]


def test_a_title_in_another_alphabet_is_shown_as_it_was_written():
    records = _reminders(("\u0130la\u00e7 kontrol\u00fc", "2026-03-01", "Completed"))
    text = ai_chat.check_reply(Gate(records, (), "reminders"), "\u0130la\u00e7 kontrol\u00fc is on 2026-03-01.").text
    assert "Reminder: \u0130la\u00e7 kontrol\u00fc (" in text


def test_only_results_that_change_the_picture_are_added():
    plain = "Potassium was 4.1 mmol/L on 2026-03-12."
    assert shown(plain) == [plain]
    zinc = _labs(*(("Zinc", value, "ug/dL", "Normal", f"2026-0{month}-01") for month, value in ((1, "60"), (2, "65"), (3, "70"))))
    rose = "Zinc rose from 60 ug/dL on 2026-01-01 to 70 ug/dL on 2026-03-01."
    assert _texts(zinc, rose) == [[rose]]
    undated = ai_chat._lab_records(
        [
            {"id": 1, "test_name": "LDL", "result_value": "90", "flag": "Normal", "lab_date": "Spring 2026"},
            {"id": 2, "test_name": "LDL", "result_value": "190", "flag": "High", "lab_date": "2026-03-12"},
        ]
    )
    assert _texts(list(undated), "LDL was 90 on Spring 2026.") == [["LDL was 90 on Spring 2026."]]


def test_a_medicine_counts_from_its_first_day_through_its_last(march_15):
    medicines = _medicines(
        {"name": "Amoxicillin", "start_date": "2026-03-15"},
        {"name": "Prednisone", "start_date": "2026-03-01", "end_date": "2026-03-15"},
        {"name": "Warfarin", "start_date": "2026-03-01", "end_date": "2026-06-01"},
        {"name": "Cephalexin", "start_date": "2026-03-16"},
        {"name": "Doxycycline", "end_date": "2026-03-14"},
    )
    taking = [
        name
        for name in ("Amoxicillin", "Prednisone", "Warfarin", "Cephalexin", "Doxycycline")
        if _texts(medicines, f"You are currently taking {name}.") != [[]]
    ]
    assert taking == ["Amoxicillin", "Prednisone", "Warfarin"]
    assert _texts(medicines, "Amoxicillin was started on 2026-03-15.", "Cephalexin was started on 2026-03-16.") == [
        ["Amoxicillin was started on 2026-03-15."],
        [],
    ]


def test_a_visit_today_is_still_to_come(march_15):
    visits = _visits(("Eye exam", "2026-03-15"), ("Skin check", "2026-03-14"), ("Dental cleaning", "2026-04-01"), ("Biopsy", "TBD"))
    assert _texts(visits, "You had Eye exam.") == [[]]
    assert _texts(visits[:3], "Your next appointment is Eye exam.") == [['Your next appointment is "Eye exam".']]
    assert _texts(visits[:3], "Your next appointment is Dental cleaning.") == [[]]
    past = _said_by_the_app("Which appointments are in the past?", visits)
    assert "Skin check" in past
    assert [name for name in ("Eye exam", "Dental cleaning", "Biopsy") if name in past.split("_")[0]] == []


def test_readings_that_do_not_belong_together_are_not_joined():
    when = "2026-03-10T08:00:00"
    alone = _readings(("Blood Pressure Systolic", 184, "mmHg", when), ("Heart Rate", 72, "bpm", when))
    answer = _said_by_the_app("Show my readings", alone)
    assert "184 mmHg" in answer and "72 bpm" in answer and "184/" not in answer
    mixed = _readings(("Weight", 70, "kg", when), ("Weight", 154, "lb", "2026-03-01T08:00:00"))
    assert _texts(mixed, "Average Weight is 112 kg.", "Average Weight is 112 lb.") == [[], []]
    weights = _readings(("Weight", 70, "kg", when), ("Weight", 72, "kg", "2026-03-01T08:00:00"))
    assert _texts(weights, "Average Weight is 71 kg.") == [["Average Weight is 71 kg."]]


def test_notes_from_every_page_can_be_quoted(tmp_path):
    database = tmp_path / "phr.db"
    db.init_db(database)
    person, other = (db.create_record("people", {"name": name}, db_path=database) for name in ("Sam Ortiz", "Lee Ortiz"))
    for owner, note in ((person, "Worse after stairs"), (other, "Only at night")):
        for table, row in (
            ("health_entries", {"title": "Cough", "entry_date": "2026-03-01", "note": note}),
            ("allergies", {"allergen": "Latex", "notes": note}),
            ("medications", {"name": "Zinc", "status": "Active", "notes": note}),
            ("appointments", {"title": "Skin check", "appointment_date": "2026-03-01", "notes": note}),
            ("reminders", {"title": "Refill", "due_date": "2026-03-01", "reminder_type": "Custom", "notes": note}),
            ("conditions", {"condition_name": "Asthma", "notes": note}),
        ):
            services.create_item(table, owner, validation.clean_payload(table, row), db_path=database)
    records = ai_chat.records_of(person, database)
    for name in ("Cough", "Latex", "Zinc", "Skin check", "Refill", "Asthma"):
        own, anothers = _texts(records, f'The note for {name} says "Worse after stairs".', f'The note for {name} says "Only at night".')
        assert len(own) == 1 and anothers == []


def test_the_model_is_given_what_is_current_before_what_is_old():
    medicines = _medicines(*({"name": f"Old tablet {index}", "status": "Stopped"} for index in range(40)), {"name": "Warfarin", "dose": "5 mg"})
    days = [_day(-index) for index in range(1, 61)]
    pressures = _readings(
        *(reading for day in days for reading in (("Blood Pressure Systolic", 120, "mmHg", day), ("Blood Pressure Diastolic", 80, "mmHg", day)))
    )
    asked = ai_chat.messages_for("How am I doing?", [*medicines, *pressures])[-1]["content"]
    assert "Warfarin" in asked
    assert days[1] in asked and days[-1] not in asked


def test_the_model_is_given_the_newest_entries(tmp_path):
    database = tmp_path / "phr.db"
    db.init_db(database)
    person = db.create_record("people", {"name": "Sam Ortiz"}, db_path=database)
    for index in range(40):
        for table, row in (
            ("health_entries", {"title": f"Cough {index}", "entry_date": _day(-index - 1)}),
            ("lab_results", {"test_name": f"Marker {index}", "result_value": "5", "lab_date": _day(-index - 1), "flag": "Normal"}),
            ("wearable_records", {"metric_type": f"Stairs {index}", "value": "5", "unit": "floors", "timestamp": f"{_day(-index - 1)}T08:00:00"}),
        ):
            services.create_item(table, person, validation.clean_payload(table, row), db_path=database)
    asked = ai_chat.messages_for("How am I doing?", ai_chat.records_of(person, database))[-1]["content"]
    assert all(f"{name} 0 " in asked and f"{name} 39 " not in asked for name in ("Cough", "Marker", "Stairs"))


def test_a_sentence_may_use_the_name_of_the_person_but_not_of_someone_else():
    checker = ai_chat.gate_for({"name": "Alex Rivera"}, "labs", RECORDS)
    told = "latest potassium result is 4.1 mmol/L."
    assert [len(checker.review(f"{who}'s {told}").kept) for who in ("Alex", "Alex Rivera", "Jordan")] == [1, 1, 0]


def test_a_question_about_something_that_is_not_recorded_is_told_so():
    assert _said_by_the_app("Show my allergies", _medicines({"name": "Warfarin"})) == "No allergies are recorded here."
    assert _said_by_the_app("Show my upcoming visits", _medicines({"name": "Warfarin"})) == "No appointments are recorded here."
    latex = Record("allergy1", "allergy", "Latex", (("reaction", "rash"),))
    assert _said_by_the_app("Show my allergies", [latex]) == "Allergy: Latex (reaction: rash)"


def test_the_app_lists_flagged_results_first():
    def first_lines(question, records):
        return _said_by_the_app(question, records).splitlines()

    normal = [(f"Marker {index}", "5", "u", "Normal", _day(-2)) for index in range(30)]
    latest = first_lines("Show my labs", _labs(*normal, ("Potassium", "6.8", "mmol/L", "Critical", _day(-300))))
    assert "Potassium" in latest[0] and "Critical" in latest[0]
    mixed = _labs(("Zinc", "71", "u", "Normal", _day(-1)), ("Zinc", "20", "u", "Low", _day(-90)), ("Zinc", "70", "u", "Normal", _day(-60)))
    current = _said_by_the_app("Show my labs", mixed)
    assert "71 u" in current and "20 u" in current and "70 u" not in current
    older = [("Zinc", "70", "u", "Normal", _day(-100 - index)) for index in range(30)]
    history = first_lines("How have my labs changed?", _labs(("Zinc", "71", "u", "Normal", _day(-1)), *older, ("Zinc", "20", "u", "Low", _day(-500))))
    assert "71 u" in history[0]
    assert "20 u" in history[1] and "Low" in history[1]
    busy = [*_reminders(*((f"Task {index}", _day(-9), "Overdue") for index in range(25))), *_labs(("Potassium", "6.8", "mmol/L", "Critical", _day(-1)))]
    everything = first_lines("Summarize everything", [*busy, *_labs(("Zinc", "71", "u", "Normal", _day(-1)))])
    assert "Potassium" in everything[0]
    assert ["Task" in line for line in everything[1:20]] == [True] * 19
    entries = [Record(f"entry{index}", "entry", f"Cough {index}", (), _day(-40 + index)) for index in range(30)]
    assert "Cough 29" in first_lines("Show my symptoms", entries)[0]


def test_a_question_about_one_visit_is_answered_with_that_visit():
    answer = _said_by_the_app("When do I see the eye doctor?", _visits(("Eye exam", _day(9)), ("Dental cleaning", _day(5))))
    assert "Appointment: Eye exam" in answer and "Dental cleaning" not in answer


def test_no_overdue_reminder_is_claimed_only_when_that_was_asked_and_is_sure():
    none = "No overdue reminders"
    overdue = _reminders(("Refill", _day(-9), "Overdue"))
    asked_else = _said_by_the_app("Do I have any upcoming reminders?", overdue)
    assert none not in asked_else and "Reminder: Refill" in asked_else
    unsure = _said_by_the_app("Are any reminders overdue?", _reminders(("Flu shot", "in spring", "Upcoming")))
    assert none not in unsure and "its date cannot be read" in unsure
    assert _said_by_the_app("Are any reminders overdue?", _reminders(("Refill", _day(9), "Upcoming"))) == f"{none} are recorded here."


def test_a_small_word_in_a_title_does_not_hide_the_other_reminders():
    answer = _said_by_the_app("What is on my reminders page?", _reminders(("Call my doctor", _day(-3), "Overdue"), ("Refill", _day(-2), "Overdue")))
    assert "Call my doctor" in answer and "Refill" in answer


def test_a_question_in_the_plural_finds_the_record():
    answer = _said_by_the_app("Tell me about my headaches", [record for record in RECORDS if record.kind == "entry"])
    assert "Headache" in answer and "Chest pain" not in answer.split("_")[0]


def test_saying_what_a_person_has_is_enough_of_a_sentence():
    assert shown("You have Metformin.") == ["You have Metformin."]
    assert shown("You reported Headache.") == ['You reported "Headache".']
    assert shown("You have Ferrous sulfate.") == []


def test_every_kept_sentence_gets_its_own_line():
    answer = ai_chat.check_reply(gate("allergies"), "Latex is recorded as an allergy.\nPenicillin is recorded as an allergy.")
    assert answer.text.splitlines() == ["- Latex is recorded as an allergy.", "- Penicillin is recorded as an allergy."]


def test_a_plain_question_about_medicines_lists_the_current_ones():
    medicines = _medicines({"name": "Warfarin"}, {"name": "Amoxicillin", "status": "Completed"})
    listed = _said_by_the_app("What medications am I currently taking?", medicines)
    assert "Medication: Warfarin" in listed and "Medication: Amoxicillin" not in listed
    both = _said_by_the_app("How have my medications changed?", medicines)
    assert "Medication: Warfarin" in both and "Medication: Amoxicillin" in both


def test_an_answer_names_the_parts_of_the_record_it_left_out():
    def left_out(question):
        return ai_chat.check_reply(gate(question), "Latex is recorded as an allergy.").text

    asked = left_out("What are my allergies and lab results?")
    assert "1 of 2 allergies" in asked and "Not used: lab results." in asked
    assert "Potassium, 2026-03-11" in asked
    broad = left_out("What should I know?")
    assert "lab results, medications, health entries, appointments, reminders, tracked conditions" in broad
    assert "Not used" not in left_out("What allergies do I have?")


@pytest.mark.parametrize(("flagged", "ending"), [(6, "Test 5, 2026-01-01._"), (8, "; and 2 more._")])
def test_the_count_of_flagged_results_not_shown_is_right(flagged, ending):
    records = _labs(("Zinc", "61", "u", "Normal", "2026-01-02"), *((f"Test {index}", "9", "u", "High", "2026-01-01") for index in range(flagged)))
    assert ai_chat.check_reply(Gate(records, (), "Show my labs"), "Zinc was 61 u on 2026-01-02.").text.endswith(ending)


def test_a_word_about_two_records_is_shown_only_when_it_is_true_of_both():
    reminders = {"Refill": _day(5), "Eye exam": _day(-5), "Flu shot": _day(9), "Foot check": _day(-9)}
    kept = _reminders(*((name, day, "Upcoming") for name, day in reminders.items()))
    for word, is_true in (("overdue", lambda day: day < _day(0)), ("upcoming", lambda day: day > _day(0))):
        for one, two in permutations(reminders, 2):
            is_right = is_true(reminders[one]) and is_true(reminders[two])
            plain, dated, leading = _texts(
                kept,
                f"{one} and {two} are {word}.",
                f"{one} on {reminders[one]} and {two} on {reminders[two]} are {word}.",
                f"{word.title()} {one} and {two} are recorded.",
            )
            assert (bool(plain), bool(dated), bool(leading)) == (is_right,) * 3, (one, two, word)
    statuses = {"Warfarin": "Active", "Zinc": "Stopped", "Metformin": "Active"}
    medicines = _medicines(*({"name": name, "status": status} for name, status in statuses.items()))
    for one, two in permutations(statuses, 2):
        [said] = _texts(medicines, f"{one} and {two} are active.")
        assert bool(said) == (statuses[one] == statuses[two] == "Active")
    flags = {"Zinc": None, "Iron": None, "Potassium": "Normal", "Ferritin": "Low"}
    labs = _labs(*((name, "5", "u", flag, "2026-03-12") for name, flag in flags.items()))
    for one, two in permutations(flags, 2):
        [said] = _texts(labs, f"{one} 5 u on 2026-03-12 and {two} 5 u on 2026-03-12 are not flagged.")
        assert bool(said) == (not flags[one] and not flags[two])
    assert shown("Potassium 6.2 mmol/L on 2026-03-11 and A1c 7.2 % on 2026-03-12 are the latest.") == []
    assert len(shown("Potassium 4.1 mmol/L on 2026-03-12 and A1c 7.2 % on 2026-03-12 are the latest.")) == 1


def test_something_that_happened_is_not_joined_to_something_that_has_not():
    visits = _visits(("Eye exam", _day(-60)), ("Biopsy", _day(5)))
    joined, apart = _texts(visits, f"You had Eye exam on {_day(-60)} and Biopsy on {_day(5)}.", f"You had Eye exam on {_day(-60)} and Biopsy is on {_day(5)}.")
    assert joined == [] and len(apart) == 1
    assert shown("You had Atorvastatin 20 mg and Metformin 500 mg.") == []
    assert len(shown("You had Atorvastatin 20 mg.")) == 1


def test_latest_belongs_to_the_value_it_is_said_of():
    assert shown("Potassium was 4.1 mmol/L on 2026-03-12 and the latest value was 6.2 mmol/L on 2026-03-11.") == []
    assert len(shown("Potassium was 6.2 mmol/L on 2026-03-11 and the latest value was 4.1 mmol/L on 2026-03-12.")) == 1
    assert shown("Ferritin is the latest result, 9 ng/mL on 2026-02-01.") == []
    assert len(shown("Potassium is the latest result, 4.1 mmol/L on 2026-03-12.")) == 1
    assert len(shown("Ferritin was 9 ng/mL on 2026-02-01, which is the latest.")) == 1


def test_a_change_gets_the_date_of_the_new_value():
    assert shown("On 2023-03-12, A1c rose from 5.4 % to 7.2 %.") == []
    assert shown("As of 2023-03-12, A1c rose from 5.4 % to 7.2 %.") == []
    assert shown("A1c was 5.4 %, and on 2023-03-12 it increased to 7.2 %.") == []
    assert shown("A1c was 5.4 % on 2023-03-12 it increased to 7.2 %.") == []
    assert len(shown("A1c was 5.4 % on 2023-03-12 and rose to 7.2 % on 2026-03-12.")) == 1
    assert len(shown("On 2026-03-12, A1c was 7.2 %, up from 5.4 % on 2023-03-12.")) == 1


def test_a_medicines_dates_are_not_passed_off_as_the_date_of_its_status():
    def told(status, sentence):
        return _texts(_medicines({"name": "Zoloft", "status": status, "start_date": "2020-01-01", "end_date": "2026-01-01"}), sentence) != [[]]

    assert not told("Stopped", "Zoloft is recorded as Stopped since January 1, 2020.")
    assert told("Stopped", "Zoloft was started on January 1, 2020.")
    assert told("Stopped", "Zoloft was stopped on 2026-01-01.")
    assert not told("Paused", "Zoloft was paused on 2026-01-01.")
    assert told("Paused", "Zoloft ended on 2026-01-01.")


def test_a_reason_is_not_read_as_the_next_medicines_reason():
    assert shown("You are taking Metformin 500 mg and for type 2 diabetes, Lisinopril 10 mg.") == []
    assert shown("You are taking Metformin 500 mg, for type 2 diabetes, Lisinopril 10 mg.") == []
    assert len(shown("You are taking Metformin 500 mg for type 2 diabetes, and Lisinopril 10 mg.")) == 1


def test_nothing_is_the_latest_while_a_date_cannot_be_read():
    def labs(troponin_day):
        rows = (("Troponin", "2.4", "Critical", troponin_day), ("Ferritin", "9", "Normal", "2026-02-01"))
        return list(ai_chat._lab_records([{"id": i, "test_name": n, "result_value": v, "flag": f, "lab_date": d} for i, (n, v, f, d) in enumerate(rows)]))

    for sentence in ("Your latest lab result is Ferritin.", "Your latest lab result Ferritin was 9."):
        assert _texts(labs("unknown"), sentence) == _texts(labs(None), sentence) == [[]]
        assert len(_texts(labs("2026-01-01"), sentence)[0]) == 1
    for day, is_shown in (("", False), ("2025-12-01", True)):
        entries = [Record("entry1", "entry", "Headache", (), day), Record("entry2", "entry", "Rash", (), "2026-01-01")]
        assert bool(_texts(entries, "Your latest health entry is Rash.")[0]) == is_shown


def test_a_second_record_that_says_something_else_is_named():
    allergies = [Record(f"allergy{i}", "allergy", "Penicillin", (("severity", how),)) for i, how in enumerate(("Mild", "Severe"))]
    assert _texts(allergies, "You are allergic to penicillin, rated mild.") == [
        ["You are allergic to penicillin, rated mild. (Penicillin: another record of it says severe)"]
    ]
    doses = _medicines({"name": "Warfarin", "dose": "5 mg"}, {"name": "Warfarin", "dose": "2 mg"}, {"name": "Warfarin", "dose": "1 mg", "status": "Stopped"})
    assert _texts(doses, "You are taking Warfarin 5 mg.") == [["You are taking Warfarin 5 mg. (Warfarin: another active record of it says 2 mg)"]]


def test_every_blood_pressure_taken_at_one_time_is_kept():
    day = _day(-1)
    both = [(f"Blood Pressure {side}", value, "mmHg", day) for side, value in (("Systolic", 120), ("Diastolic", 70), ("Systolic", 184), ("Diastolic", 112))]
    said = f"Blood pressure was 120/70 mmHg on {day}."
    assert _texts(_readings(*both), said) == [[f"{said} (Blood pressure, {day}, was also 184/112 mmHg)"]]
    assert _texts(list(reversed(_readings(*both))), f"Blood pressure was 120/112 mmHg on {day}.") == [[]]
    assert _texts(_readings(*both[:3]), said) == [[]]


def test_a_month_written_short_does_not_end_the_sentence():
    for day in ("Mar. 12, 2026", "mar. 12, 2026", "Mar. 12 2026"):
        assert len(shown(f"Potassium was 4.1 mmol/L on {day}. Metformin is active.")) == 2
    assert shown("Potassium was 4.1 mmol/L on Mar. 11, 2026.") == []


@pytest.mark.parametrize(
    "question", ["My blood pressure is 300/150", "My heart stopped", "There is blood in my vomit", "I have chest discomfort", "Discomfort in my chest"]
)
def test_more_ways_to_describe_an_emergency_get_the_emergency_line(question):
    assert ai_notices.needs_emergency_notice(question)


def test_asking_what_is_recorded_is_not_asking_for_a_judgement():
    for question in ("What allergies do I have?", "Which medications do I have?", "How many appointments does my mother have?"):
        assert not ai_notices.asks_for_judgement(question)
    for question in ("What tests do I have to get?", "What dangerous medications do I have?", "What condition do I have?", "Do I have cancer?"):
        assert ai_notices.asks_for_judgement(question)


def _potassium(*results):
    return _labs(*(("Potassium", value, "u", flag, f"2026-0{month}-01") for month, (value, flag) in enumerate(results, 1)))


def test_every_value_in_a_comparison_is_compared():
    wrong = [
        "Potassium rose from 4.0 u on 2026-01-01 to 6.2 u on 2026-02-01 and 3.5 u on 2026-03-01.",
        "Potassium was 4.0 u on 2026-01-01, rose to 6.2 u on 2026-02-01 and 3.5 u on 2026-03-01.",
        "Potassium was 4.0 u on 2026-01-01, then 6.2 u on 2026-02-01 and 3.5 u on 2026-03-01.",
        "Potassium was 3.5 u on 2026-03-01, down from 6.2 u on 2026-02-01 and 4.0 u on 2026-01-01.",
    ]
    records = _potassium(("4.0", "Normal"), ("6.2", "Critical"), ("3.5", "Normal"))
    assert _texts(records, *wrong) == [[]] * 4
    right = "Potassium rose from 4.0 u on 2026-01-01 to 6.2 u on 2026-02-01 and fell to 3.5 u on 2026-03-01."
    assert len(_texts(records, right)[0]) == 1


def test_the_latest_value_is_not_the_number_that_follows_it():
    records = _potassium(("4.0", "Normal"), ("3.5", "Normal"))
    for words in ("the latest value", "the most recent result", "the latest"):
        assert _texts(records, f"Potassium was 4.0 u on 2026-01-01, {words}, and 3.5 u on 2026-02-01.") == [[]]
        assert _texts(records, f"Potassium was 4.0 u on 2026-01-01, {words} and 3.5 u on 2026-02-01.") == [[]]


def test_a_flag_said_of_several_results_belongs_to_each():
    records = _potassium(("4.0", "Normal"), ("6.2", "Critical"), ("3.5", "Normal"), ("6.9", None))
    wrong = [
        "Potassium results were 6.2 u on 2026-02-01 and 4.0 u on 2026-01-01, which are flagged Normal.",
        "Potassium results were 6.9 u on 2026-04-01 and 4.0 u on 2026-01-01, which are flagged Normal.",
        "Potassium was flagged Critical, 6.2 u on 2026-02-01 and 3.5 u on 2026-03-01.",
        "Potassium was 6.2 u on 2026-02-01 and 4.0 u on 2026-01-01, flagged Normal.",
    ]
    assert _texts(records, *wrong) == [[]] * 4
    right = [
        "Potassium was 4.0 u on 2026-01-01 and 3.5 u on 2026-03-01, which are flagged Normal.",
        "Potassium was 4.0 u on 2026-01-01, flagged Normal, and 6.2 u on 2026-02-01, flagged Critical.",
        "Potassium rose from 4.0 u on 2026-01-01 to 6.2 u on 2026-02-01, flagged Critical.",
    ]
    assert [len(kept) for kept in _texts(records, *right)] == [1, 1, 1]


def test_results_in_general_are_not_described_by_the_newest_one():
    records = _potassium(("6.2", "Critical"), ("4.1", "Normal"))
    for name in ("potassium results are", "potassium levels are", "potassium values were"):
        assert _texts(records, f"Your {name} flagged Normal.") == [[]]
        assert len(_texts(records[1:], f"Your {name} flagged Normal.")[0]) == 1
    assert len(_texts(records, "Your potassium result is flagged Normal.")[0]) == 1


@pytest.mark.parametrize("status", ["Completed", "Canceled", "Missed", "Scheduled"])
def test_only_a_visit_that_took_place_is_told_as_one(status):
    def visit(day):
        row = {"id": 1, "title": "Colonoscopy", "appointment_date": day, "status": status}
        return list(ai_chat._dated_records("appointment", [row], "appointment_date"))

    for day, is_possible in ((_day(-9), status in {"Completed", "Scheduled"}), (_day(9), False)):
        assert bool(_texts(visit(day), f"You had Colonoscopy on {day}.")[0]) == is_possible
    is_told = status != "Canceled"
    assert bool(_texts(visit(_day(-9)), f"Colonoscopy was {status.lower()} on {_day(-9)}.")[0]) == is_told
    assert bool(_texts(visit(_day(-9)), f"On {_day(-9)}, Colonoscopy was {status.lower()}.")[0]) == is_told
    assert len(_texts(visit(_day(9)), f"Colonoscopy is on {_day(9)}.")[0]) == 1
    assert len(_texts(visit(_day(-9)), f"The appointment Colonoscopy on {_day(-9)} was {status.lower()}.")[0]) == 1


def test_a_reminder_is_told_as_done_only_when_it_is_and_never_with_its_due_date():
    records = _reminders(("Flu shot", _day(9), "Completed"), ("Eye exam", _day(-9), "Upcoming"), ("Refill", _day(-9), "Dismissed"))
    wrong = ["You had Eye exam.", "You had Refill.", f"Flu shot is completed on {_day(9)}.", f"Refill is dismissed on {_day(-9)}."]
    assert _texts(records, *wrong) == [[]] * 4
    assert _texts(records, "Flu shot is completed.") == [['"Flu shot" is completed.']]


def test_a_medicine_is_not_said_to_be_stopped_only_for_a_while():
    records = _medicines({"name": "Zoloft", "status": "Stopped", "end_date": "2026-01-01"}, {"name": "Iron", "status": "Paused", "end_date": "2026-01-01"})
    assert _texts(records, "Zoloft was stopped until 2026-01-01.", "Iron is paused until 2026-01-01.") == [[], []]


def test_no_abnormal_results_says_how_many_were_never_flagged():
    flagged = _labs(("Zinc", "61", "u", "Normal", "2026-01-01"))
    unflagged = _labs(("LDL", "400", "mg/dL", None, "2026-01-01"), ("Iron", "9", "u", None, "2026-01-01"))
    said = "There are no abnormal results recorded."
    assert _texts(flagged, said) == [[said]]
    assert _texts([*flagged, *unflagged], said) == [[f"{said} (the source gave no flag: 2)"]]


def test_an_older_or_milder_record_does_not_hide_another():
    pain = [Record(f"entry{i}", "entry", "Chest pain", (("severity", how),), day) for i, (how, day) in enumerate((("3", "2026-12-01"), ("9", "2027-01-01")))]
    assert _texts(pain, "Chest pain is 3/10.") == [[]]
    assert len(_texts(pain, "Chest pain on 2026-12-01 was 3/10.")[0]) == 1
    fever = [Record("entry1", "entry", "Fever", (), "2019-01-01")]
    assert _texts(fever, "You have Fever.") == [[]]
    assert len(_texts(fever, "You had Fever on 2019-01-01.")[0]) == 1
    allergies = [
        Record("allergy1", "allergy", "Penicillin", (("reaction", "anaphylaxis"), ("severity", "Severe"))),
        Record("allergy2", "allergy", "Penicillin", (("reaction", "itching"),)),
    ]
    assert _texts(allergies, "You are allergic to penicillin, which causes itching.") == [
        ["You are allergic to penicillin, which causes itching. (Penicillin: another record of it says anaphylaxis, severe)"]
    ]


@pytest.mark.parametrize(
    ("kind", "name", "sentences"),
    [
        ("allergy", "No known drug allergies", ["You have one allergy: No known drug allergies.", "You are allergic to No known drug allergies."]),
        ("allergy", "Drug allergies: none", ["You have one allergy.", "There is one allergy recorded."]),
        ("medication", "None", ["You have one active medication: None.", "You are taking None."]),
    ],
)
def test_a_record_that_says_nothing_is_not_counted_or_listed(kind, name, sentences):
    records = [Record("one", kind, name, marks=frozenset({"active"}))]
    assert _texts(records, *sentences) == [[]] * 2


def test_two_records_of_one_medicine_are_not_counted_as_two_medicines():
    records = _medicines({"name": "Warfarin", "dose": "5 mg"}, {"name": "warfarin", "dose": "2 mg"}, {"name": "Zinc"})
    wrong = ["You have three active medications.", "You have three active medications: Warfarin 5 mg, warfarin 2 mg and Zinc."]
    assert _texts(records, *wrong) == [[], []]
    assert len(_texts(records[1:], "You have two active medications.")[0]) == 1


@pytest.mark.parametrize(("written", "kept_number"), [(">60", 60), ("<5", 5), ("5.0", 3.0)])
def test_a_limit_or_an_old_number_is_never_compared(written, kept_number):
    rows = [
        {"id": 1, "test_name": "eGFR", "result_value": written, "numeric_value": kept_number, "unit": "u", "flag": "Normal", "lab_date": "2026-01-01"},
        {"id": 2, "test_name": "eGFR", "result_value": "4", "numeric_value": 4, "unit": "u", "flag": "Normal", "lab_date": "2026-02-01"},
    ]
    ways = [f"eGFR {way} from {written} u on 2026-01-01 to 4 u on 2026-02-01." for way in ("rose", "fell")]
    assert [bool(kept) for kept in _texts(list(ai_chat._lab_records(rows)), *ways)] == [False, written == "5.0"]


def test_an_active_medicine_is_not_told_as_past():
    records = _medicines({"name": "Warfarin", "dose": "5 mg", "start_date": "2020-01-01"})
    assert _texts(records, "Warfarin was 5 mg.", "Warfarin was active.") == [[], []]
    assert len(_texts(records, "Warfarin was started on 2020-01-01.")[0]) == 1
    assert len(_texts(records, "Warfarin is 5 mg.")[0]) == 1


def test_no_order_of_three_results_gets_a_false_change_past_the_check():
    days = ("2026-01-01", "2026-02-01", "2026-03-01")
    is_true = {"rose to": lambda a, b: b > a, "fell to": lambda a, b: b < a, "then": lambda _a, _b: True}
    for values in product((4.0, 5.0, 6.0), repeat=3):
        records = _labs(*(("Potassium", str(value), "u", "Normal", day) for value, day in zip(values, days, strict=True)))
        for order in permutations(range(3)):
            first, second, third = ((values[i], f"{values[i]} u on {days[i]}") for i in order)
            in_order = order == (0, 1, 2)
            for one, two in product(is_true, repeat=2):
                told = f"Potassium was {first[1]}, {one} {second[1]}, {two} {third[1]}."
                is_right = in_order and is_true[one](first[0], second[0]) and is_true[two](second[0], third[0])
                assert bool(_texts(records, told)[0]) == is_right, told
            [loose] = _texts(records, f"Potassium was {first[1]}, rose to {second[1]} and {third[1]}.")
            assert loose == []


def test_a_closed_visit_or_reminder_does_not_stand_for_an_open_one_of_the_same_name():
    visits = [
        {"id": i, "title": "Physical therapy", "appointment_date": day, "status": how}
        for i, (day, how) in enumerate(((_day(-90), "Canceled"), (_day(6), "Scheduled")))
    ]
    records = list(ai_chat._dated_records("appointment", visits, "appointment_date"))
    assert _texts(records, "Physical therapy is canceled.", "Physical therapy is scheduled.", "You have Physical therapy.") == [[]] * 3
    assert _texts(records, f"Physical therapy is on {_day(6)}.") == [[f'"Physical therapy" is on {_day(6)}.']]
    again = _reminders(("Refill warfarin", _day(-40), "Completed"), ("Refill warfarin", _day(-2), "Upcoming"))
    assert _texts(again, "The reminder Refill warfarin is completed.") == [[]]
    assert len(_texts(again[:1], "The reminder Refill warfarin is completed.")[0]) == 1


def test_a_date_between_two_results_belongs_to_neither():
    records = _labs(
        ("Ferritin", "9", "ng/mL", "Low", "2026-09-01"),
        ("Ferritin", "30", "ng/mL", "Normal", "2026-06-01"),
        ("LDL", "162", "mg/dL", "High", "2026-06-01"),
    )
    wrong = [
        "Ferritin was 30 ng/mL, and on 2026-06-01, LDL was 162 mg/dL.",
        "Ferritin, measured on 2026-09-01 and reported on 2026-06-01, was 30 ng/mL.",
        "Ferritin was 9 ng/mL on 2026-09-01 and on 2026-06-01, and 30 ng/mL.",
        "Your latest results for LDL were 162 mg/dL and Ferritin was 30 ng/mL on 2026-06-01.",
    ]
    assert _texts(records, *wrong) == [[]] * 4
    right = ["Ferritin was 9 ng/mL on 2026-09-01 and 30 ng/mL on 2026-06-01.", "Your latest results for LDL were 162 mg/dL and Ferritin was 9 ng/mL."]
    assert [len(kept) for kept in _texts(records, *right)] == [1, 1]


def test_another_active_record_is_told_with_how_often_it_is_taken():
    records = _medicines({"name": "Warfarin", "dose": "5 mg", "frequency": "once daily"}, {"name": "Warfarin", "dose": "5 mg", "frequency": "twice daily"})
    assert _texts(records, "You are taking Warfarin once daily.") == [
        ["You are taking Warfarin once daily. (Warfarin: another active record of it says 5 mg twice daily)"]
    ]


def test_a_reason_a_provider_or_a_past_word_never_changes_what_happened():
    records = _medicines(
        {"name": "Lisinopril", "status": "Stopped", "reason": "cough"},
        {"name": "Sertraline", "status": "Paused", "reason": "anxiety"},
        {"name": "Metformin", "dose": "500 mg", "frequency": "twice daily"},
    )
    assert _texts(records, "Lisinopril was stopped for cough.", "Sertraline is paused for anxiety.", "Metformin was taken twice daily.") == [[]] * 3
    assert [len(kept) for kept in _texts(records, "Lisinopril for cough was stopped.", "Metformin is taken twice daily.")] == [1, 1]
    canceled = [{"id": 1, "title": "MRI", "appointment_date": _day(4), "status": "Canceled", "provider": "Dr. Lee"}]
    assert _texts(list(ai_chat._dated_records("appointment", canceled, "appointment_date")), "MRI was canceled by Dr. Lee.") == [[]]
    begins = [{"id": 1, "name": "Prednisone", "dose": "10 mg", "status": "Active", "start_date": _day(20)}]
    assert _texts(list(ai_chat._medication_records(begins)), "You had Prednisone 10 mg.") == [[]]


def test_a_second_flag_before_its_value_is_not_read_as_the_first_values():
    records = _labs(("Ferritin", "9", "ng/mL", "Low", "2026-09-01"), ("Ferritin", "30", "ng/mL", "Normal", "2026-06-01"))
    wrong = [
        "Ferritin (Low) was 9 ng/mL, flagged Normal and 30 ng/mL on 2026-06-01.",
        "Ferritin was 9 ng/mL (Low), and flagged Normal, 30 ng/mL on 2026-06-01.",
        "Ferritin was flagged Low, 9 ng/mL on 2026-09-01, flagged Normal, 30 ng/mL on 2026-06-01.",
    ]
    assert _texts(records, *wrong) == [[]] * 3
    assert len(_texts(records, "Ferritin was 9 ng/mL (Low) on 2026-09-01 and 30 ng/mL (Normal) on 2026-06-01.")[0]) == 1


@pytest.mark.parametrize("question", ["What is my Augmentin 875/125 for?", "When was Bactrim DS 800/160 started?", "When did my heart medicine stop?"])
def test_a_pill_strength_or_a_stopped_medicine_is_not_an_emergency(question):
    assert not ai_notices.needs_emergency_notice(question)


@pytest.mark.parametrize("question", ["My blood pressure is 180/120", "It says 295 over 130", "My reading is 310/180", "My heart just stopped"])
def test_a_very_high_blood_pressure_still_gets_the_emergency_line(question):
    assert ai_notices.needs_emergency_notice(question)
