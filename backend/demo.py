"""The hosted demo's database: the fictional sample family in a throwaway file."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import db

SAMPLE_DATA_PATH = Path(__file__).resolve().parent.parent / "sample_test_data.json"


def create_demo_database(directory: Path | None = None) -> Path:
    """Seed a new SQLite file from the sample data and return its path."""
    path = Path(directory or tempfile.mkdtemp(prefix="phr-demo-")) / "demo.db"
    tables = json.loads(SAMPLE_DATA_PATH.read_text(encoding="utf-8"))["tables"]
    db.init_db(path)
    db.import_all_tables(tables, clear_existing=True, db_path=path)
    return path
