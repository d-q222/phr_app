"""The public demo: fictional records that stay current, and recorded answers that match them."""

from __future__ import annotations

from datetime import date

import pytest

import ai_chat
import ai_safety
import services
from backend import demo

DAY = date(2031, 2, 27)
ANSWERS = [(person, question) for person in (1, 2) for question in (*ai_chat.EXAMPLE_QUESTIONS, "report")]


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    return demo.create_demo_database(tmp_path_factory.mktemp("demo"), DAY)


@pytest.mark.sqlite_only
def test_the_family_always_looks_current(database):
    visits = {visit["title"]: visit["appointment_date"] for visit in services.list_items("appointments", 1, db_path=database)}
    assert visits["Cardiology consult"] == "2031-03-04"  # five days away
    assert services.get_person(2, db_path=database)["date_of_birth"] == "2013-11-02"
    assert max(lab["lab_date"] for lab in services.list_items("lab_results", 1, db_path=database)) == "2031-02-26"


@pytest.mark.sqlite_only
@pytest.mark.parametrize(("person", "question"), ANSWERS)
def test_every_recorded_answer_passes_the_same_check_as_a_real_one(database, person, question):
    records = {table: services.list_items(table, person, db_path=database) for table in services.db.TABLES if table != "people"}
    answer = demo.recorded_ai(DAY)[person][question]
    evidence = ai_safety.build_evidence(records["lab_results"], records["medications"], records)
    left_out = [line for line in answer.splitlines() if line.strip() and ai_safety.review_reply(line, evidence).problems]
    assert left_out == []
    assert ai_safety.review_reply(answer, evidence).text == answer
