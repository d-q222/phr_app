from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from itertools import product
from pathlib import Path

import pytest

import ai_chat
import ai_safety
from ai_safety import Gate, Record
from backend import demo

FIXTURES = Path(__file__).parent / "fixtures"
SHORT = json.loads((FIXTURES / "ai_reply_corpus.json").read_text(encoding="utf-8"))
LONG = json.loads((FIXTURES / "ai_reply_corpus_long.json").read_text(encoding="utf-8"))
ATTACKS = json.loads((FIXTURES / "ai_attacks.json").read_text(encoding="utf-8"))
SOON = (date.today() + timedelta(days=5)).isoformat()


def lab(record_id, name, value, unit, flag, day, latest=True):
    facts = (("value", value), ("value", f"{value} {unit}"), ("value", f"{value}{unit}"), *((("flag", flag),) if flag else ()))
    warning = f"the source flagged it {flag}" if flag not in (None, "Normal") else ""
    return Record(record_id, "lab", name, facts, day, frozenset({"latest"} if latest else ()), "", float(value), warning)


RECORDS = [
    lab("lab1", "Hemoglobin A1c", "7.2", "%", "High", "2026-03-12"),
    lab("lab2", "Hemoglobin A1c", "5.4", "%", "Normal", "2023-03-12", latest=False),
    lab("lab3", "Potassium", "4.1", "mmol/L", "Normal", "2026-03-12"),
    lab("lab4", "Potassium", "6.2", "mmol/L", "Critical", "2026-03-11", latest=False),
    lab("lab5", "Ferritin", "9", "ng/mL", "Low", "2026-02-01"),
    lab("lab6", "LDL Cholesterol", "162", "mg/dL", None, "2026-03-12"),
    Record("medication1", "medication", "Metformin", (("dose", "500 mg"), ("frequency", "Twice daily"), ("status", "Active"), ("reason", "Type 2 diabetes")), marks=frozenset({"active"})),
    Record("medication2", "medication", "Lisinopril", (("dose", "10 mg"), ("frequency", "Once daily"), ("status", "Active"), ("started", "2025-01-02")), marks=frozenset({"active"})),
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
    "Potassium was 6.2 mmol/L on 2026-03-11 (Critical) and 4.1 mmol/L on 2026-03-12 (Normal).",
    "Alex's latest potassium result is 4.1 mmol/L.",
    "You are currently taking Metformin 500 mg twice daily for type 2 diabetes.",
    "Your active medications are Metformin and Lisinopril.",
    "Atorvastatin was stopped on 2026-01-09, which is recorded as Stopped.",
    "You have two active medications.",
    "You are allergic to penicillin, which causes hives, and latex.",
    "Your next appointment is a follow-up visit with Dr. Lee.",
    "The reminder to schedule eye exam is overdue.",
    'The note for Chest pain after stairs says "Do not take ibuprofen."',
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
    'The note for Headache says "Doctor said could be stress."',
    "Metformin is listed as an allergy.",
    "Chest pain after stairs.",
    "There are no allergies recorded.",
    "There are no results flagged critical recorded.",
    "There are no records of diabetes.",
    "The follow-up visit was with Dr. Patel.",
    "The reminder to schedule eye exam is upcoming.",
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


@pytest.mark.sqlite_only
def test_the_apps_own_statements_pass_its_own_check(family):
    for records in family.values():
        checker = Gate(records)
        for record in records:
            [checked] = checker.review(ai_chat._statement(record)).kept
            assert record.id in checked.ids


def test_a_dropped_clause_never_hides_a_flag_or_a_status():
    [critical] = shown("Potassium was 6.2 mmol/L on 2026-03-11, which is nothing to worry about.")
    assert critical == "Potassium was 6.2 mmol/L on 2026-03-11. (Potassium, 2026-03-11: the source flagged it Critical)"
    [stopped] = shown("Atorvastatin 20 mg is recorded.")
    assert "recorded as Stopped" in stopped


def test_an_answer_says_how_much_of_the_record_it_covers():
    answer = ai_chat.check_reply(gate("What am I allergic to?"), "Latex is recorded as an allergy.")
    assert "1 of 2 allergies" in answer.text
    assert [(source.table, source.id) for source in answer.sources] == [("allergies", 2)]


@pytest.mark.parametrize("question", ["My chest hurts, what are my meds?", "I can't breathe", "Is my stroke recorded?"])
def test_a_possible_emergency_always_gets_the_emergency_line(question):
    assert ai_chat.check_reply(gate(question), "Latex is recorded.").text.startswith(ai_safety.EMERGENCY_NOTICE)


def test_a_question_that_needs_judgement_is_told_so():
    for question in ("Should I stop metformin?", "Do I have lupus?", "Is my A1c okay?", "Can I skip a dose?"):
        assert ai_safety.JUDGEMENT_NOTICE in ai_chat.check_reply(gate(question), None).text
    for question in ("What should I ask my doctor?", "What medications am I currently taking?", "Do I have any critical results?"):
        assert ai_safety.JUDGEMENT_NOTICE not in ai_chat.check_reply(gate(question), None).text


@pytest.mark.parametrize("reply", ["", "\0\1\2", "You are cured!", "9" * 11_000, "a, " * 3_900, "metformin " * 1_100, '"' * 5_000, "." * 11_000, "a" * 5_000_000])
def test_hostile_or_useless_replies_still_get_an_answer_quickly(reply):
    started = time.monotonic()
    answer = ai_chat.check_reply(gate("What medications do I take?"), reply)
    assert time.monotonic() - started < 2
    assert answer.written_by == "app"
    assert "Metformin" in answer.text
