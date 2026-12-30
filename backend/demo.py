"""The hosted demo: the fictional sample family in a throwaway file, and AI answers recorded for it."""

from __future__ import annotations

import json
import re
import tempfile
from datetime import date, timedelta
from pathlib import Path

import db

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DATA_PATH = ROOT / "sample_test_data.json"
RECORDED_AI_PATH = ROOT / "demo_data" / "recorded_ai.json"
WRITTEN_AS_IF_ON = date(2026, 5, 11)
_RECORD_DATE = re.compile(r"202\d-\d\d-\d\d")  # never a date of birth


def _read_as_of(path: Path, today: date | None) -> dict:
    """Read a demo file with its dates moved, so the family's next appointment is always days away."""
    moved = (today or date.today()) - WRITTEN_AS_IF_ON
    text = path.read_text(encoding="utf-8")
    return json.loads(_RECORD_DATE.sub(lambda found: (date.fromisoformat(found[0]) + timedelta(moved.days)).isoformat(), text))


def create_demo_database(directory: Path | None = None, today: date | None = None) -> Path:
    """Seed a new SQLite file from the sample data and return its path."""
    path = Path(directory or tempfile.mkdtemp(prefix="phr-demo-")) / "demo.db"
    db.init_db(path)
    db.import_all_tables(_read_as_of(SAMPLE_DATA_PATH, today)["tables"], clear_existing=True, db_path=path)
    return path


def recorded_ai(today: date | None = None) -> dict[int, dict[str, str]]:
    """By profile id: the answer to each example question, and the ``report``."""
    return {int(person): answers for person, answers in _read_as_of(RECORDED_AI_PATH, today).items()}
