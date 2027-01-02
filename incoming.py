from __future__ import annotations

import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection

import services
from clinical_codes import SOURCE
from validation import parse_plain_decimal

MOST_BYTES = 4 * 1024**3
MOST_ENTRIES = 50_000
MOST_RECORD_BYTES = 20 * 1024 * 1024
ALWAYS_ALLOWED_BYTES = 100 * 1024 * 1024
MOST_SQUEEZED = 200
SAME_RECORD = {
    "allergies": ("allergen",),
    "medications": ("name", "start_date", "dose"),
    "lab_results": ("test_name", "lab_date", "result_value", "unit"),
    "health_entries": ("title", "entry_date", "note"),
    "appointments": ("title", "appointment_date", "provider"),
    "reminders": ("title", "due_date"),
    "wearable_records": ("metric_type", "timestamp", "source"),
    "conditions": ("condition_name", "noted_date"),
}
RETOLD = ("medications", "health_entries")
OPTIONAL_DATES = {"medications": (("start_date", "start"), ("end_date", "end")), "conditions": (("noted_date", "start"),)}
Record = tuple[str, dict]
_KIND = {"allergies": "allergy", "medications": "medicine", "conditions": "condition"}
_AFTER_ALL = re.compile(
    r"\b(?:except\w*|excluding|other than|besides|apart from|aside from|but|however|history|hx|rash|hives|swelling|anaphyla\w*|reacts?|reactions? to)\b",
    re.IGNORECASE,
)
_NONE_KNOWN = re.compile(
    r"(?:patient )?(?:has |reports )?no (?:known|current|active)\b.*|no (?:\w+ )?(?:allerg(?:y|ies)|problems|medications|medicines|conditions)\b.*"
    r"|(?:nkda|nka|nkfa)\b.*|none(?: known| reported| recorded)?\.?|denies\b.*",
    re.IGNORECASE,
)


def says_none(table: str, data: dict) -> str | None:
    written = str(data.get(SAME_RECORD[table][0]) or "").strip()
    if table in _KIND and _NONE_KNOWN.fullmatch(written) and not _AFTER_ALL.search(written):
        return f"The source says there is no known {_KIND[table]}."
    return None


def with_whole_dates(table: str, data: dict) -> dict:
    for column, word in OPTIONAL_DATES.get(table, ()):
        written = str(data.get(column) or "")
        if re.fullmatch(r"\d{4}(-\d\d)?", written):
            notes = " ".join(filter(None, (data.get("notes"), f"The source gives the {word} only as {written}.")))
            data = data | {column: None, "notes": notes}
    return data


def refuse_unsafe(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    for entry in entries:
        parts = entry.orig_filename.replace("\\", "/").split("/")
        if ".." in parts or not parts[0] or ":" in parts[0]:
            raise ValueError("This zip holds a file path that points outside it.")
    unpacked, packed = sum(entry.file_size for entry in entries), sum(entry.compress_size for entry in entries)
    if len(entries) > MOST_ENTRIES or unpacked > MOST_BYTES or unpacked > max(ALWAYS_ALLOWED_BYTES, packed * MOST_SQUEEZED):
        raise ValueError("This zip unpacks to far more than a health record should.")


def instant(written: str) -> str:
    try:
        moment = datetime.fromisoformat(written)
    except ValueError:
        return written
    return moment.astimezone(UTC).isoformat() if moment.tzinfo else written.replace("T", " ")


def _identity(table: str, record: dict) -> tuple:
    parts = [str(record.get(column) or "").strip().casefold() for column in SAME_RECORD[table]]
    if table == "lab_results":
        number = parse_plain_decimal(parts[2])
        parts[2] = parts[2] if number is None else str(number)
    if table == "wearable_records" and record.get("source") == SOURCE:
        parts[1:] = [instant(str(record.get("timestamp") or "")), str(parse_plain_decimal(record.get("value")))]
    return table, *parts


def _as_told_before(table: str, data: dict, earlier: list[dict]) -> dict | None:
    if table not in RETOLD:
        return None
    *same, retold = SAME_RECORD[table]
    told = str(data.get(retold) or "").casefold()
    for row in earlier:
        before = str(row.get(retold) or "").casefold()
        if all(str(row.get(column) or "").casefold() == str(data.get(column) or "").casefold() for column in same) and (
            not before or not told or told.startswith(f"{before};")
        ):
            return row
    return None


def save_new(records: Iterable[Record], person_id: int, connection: Connection, db_path: Path | str) -> tuple[Counter[str], int, Counter[str]]:
    records = list(records)
    tables = {table for table, _ in records}
    earlier = {table: services.list_items(table, person_id, db_path=db_path) for table in tables}
    known = {_identity(table, row): row for table in tables for row in earlier[table]}
    added: Counter[str] = Counter(dict.fromkeys(tables, 0))
    already_there, differing = 0, Counter()
    for table, data in records:
        same = _identity(table, data)
        found = known.setdefault(same, known.get(same) or _as_told_before(table, data, earlier[table]) or data)
        if found is data:
            services.create_item(table, person_id, data, connection=connection)
            added[table] += 1
            continue
        already_there += 1
        if any(value not in (None, "") and found.get(column) != value for column, value in data.items()):
            differing[f"of the {table.replace('_', ' ')} already here with other details. Nothing was changed."] += 1
    return added, already_there, differing
