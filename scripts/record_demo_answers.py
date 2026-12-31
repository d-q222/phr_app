from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta
from pathlib import Path

import ai_chat
import ai_config
import services
from backend import demo


def _as_first_written(reply: str) -> str:
    moved = date.today() - demo.WRITTEN_AS_IF_ON
    return demo.RECORD_DATE.sub(lambda found: (date.fromisoformat(found[0]) - timedelta(moved.days)).isoformat(), reply)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record a local model's replies about the fictional family.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default="")
    parser.add_argument("--person", type=int, choices=(1, 2), action="append")
    chosen = parser.parse_args()
    ai_config.AI_MODEL = chosen.model or ai_config.AI_MODEL
    database = demo.create_demo_database()
    recorded = json.loads(chosen.output.read_text()) if chosen.output.exists() else {}
    for person_id in chosen.person or (1, 2):
        person = services.get_person(person_id, db_path=database) or {}
        records = ai_chat.records_of(person_id, database)
        for name in (*ai_chat.EXAMPLE_QUESTIONS, "report"):
            started = time.monotonic()
            question = ai_chat.report_question("General overview") if name == "report" else name
            reply = ai_config.complete(ai_chat.messages_for(question, records))
            answer = ai_chat.check_reply(ai_chat.gate_for(person, question, records), reply)
            recorded.setdefault(str(person_id), {})[name] = _as_first_written(reply)
            print(f"{time.monotonic() - started:5.1f}s  {answer.written_by:5}  {answer.left_out} left out  {person_id} {name}", flush=True)
    chosen.output.write_text(json.dumps(recorded, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
