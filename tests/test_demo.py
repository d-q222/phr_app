"""The public demo: fictional records that stay current, and recorded answers that match them."""

from __future__ import annotations

from datetime import date

import pytest

import ai_chat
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
def test_recorded_answers_still_pass_the_live_check(monkeypatch, tmp_path):
    class Day(date):
        @classmethod
        def today(cls):
            return DAY

    monkeypatch.setattr(ai_chat, "date", Day)
    database = demo.create_demo_database(tmp_path, DAY)
    recorded = demo.recorded_ai(DAY)
    written_by = []
    for person, question in ANSWERS:
        gate = ai_chat.gate_for(services.get_person(person, db_path=database), question, ai_chat.records_of(person, database))
        answer = ai_chat.check_reply(gate, recorded[person][question])
        assert answer.sources, question
        written_by.append(answer.written_by)
    assert written_by.count("model") >= len(ANSWERS) - 2
