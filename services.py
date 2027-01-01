from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

import db
from models import is_source_flagged

LOOK_BACK = timedelta(days=182)
SEVERE = 7
NEWEST_NOTES = 5
ALLERGY_ORDER = {"severe": 0, "mild": 2}

_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(?:([ap])\.?m\b)?", re.IGNORECASE)


def _parse_iso_date(value: object) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def as_number(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def day_of(written: object) -> date | None:
    try:
        return date.fromisoformat(str(written or "")[:10])
    except ValueError:
        return None


def age_of(person: dict) -> int | None:
    born, today = day_of(person.get("date_of_birth")), date.today()
    return None if born is None or born > today else today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def moment_of(written: object) -> tuple[date, int] | None:
    day = day_of(written)
    if day is None:
        return None
    found = _CLOCK.match(str(written)[11:].strip())
    if not found:
        return day, 0
    hour, minute, second = (int(part or 0) for part in found.group(1, 2, 3))
    half = (found[4] or "").lower()
    if minute > 59 or second > 59 or hour > (12 if half else 23) or (half and hour == 0):
        return day, 0
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return day, (hour * 60 + minute) * 60 + second


def get_person(person_id: int, db_path: Path | str | None = None) -> dict | None:
    db_path = db.DB_PATH if db_path is None else db_path
    return db.get_record("people", person_id, db_path=db_path)


def list_people(db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return db.list_people(db_path=db_path)


def create_person(data: dict, db_path: Path | str | None = None, connection=None) -> int:
    db_path = db.DB_PATH if db_path is None else db_path
    return db.create_person(data, db_path=db_path, connection=connection)


def update_person(person_id: int, data: dict, db_path: Path | str | None = None) -> None:
    db_path = db.DB_PATH if db_path is None else db_path
    db.update_record("people", person_id, data, db_path=db_path)


def delete_person(person_id: int, db_path: Path | str | None = None) -> None:
    db_path = db.DB_PATH if db_path is None else db_path
    db.delete_person(person_id, db_path=db_path)


def create_item(table: str, person_id: int, data: dict, db_path: Path | str | None = None, connection=None) -> int:
    db_path = db.DB_PATH if db_path is None else db_path
    if person_id is None:
        raise ValueError("person_id is required")
    data = dict(data)
    data["person_id"] = person_id
    return db.create_record(table, data, db_path=db_path, connection=connection)


def update_item(table: str, *, person_id: int, record_id: int, data: dict, db_path: Path | str | None = None) -> None:
    db_path = db.DB_PATH if db_path is None else db_path
    if person_id is None:
        raise ValueError("person_id is required")
    if "person_id" in data:
        raise ValueError("person_id cannot be changed by an ordinary update")
    db.update_record(table, record_id, data, db_path=db_path, person_id=person_id)


def delete_item(table: str, *, person_id: int, record_id: int, db_path: Path | str | None = None) -> None:
    db_path = db.DB_PATH if db_path is None else db_path
    if person_id is None:
        raise ValueError("person_id is required")
    db.delete_record(table, record_id, db_path=db_path, person_id=person_id)


def list_items(
    table: str,
    person_id: int,
    filters: dict | None = None,
    order_by: str = "id",
    descending: bool = True,
    limit: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return db.list_records(table, person_id, filters, order_by, descending, limit, db_path=db_path)


def is_active(medication: dict) -> bool:
    status = str(medication.get("status") or "").strip().lower()
    ended = _parse_iso_date(medication.get("end_date"))
    return status == "active" or (not status and not (ended and ended < date.today()))


def active_medications(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    rows = list_items("medications", person_id, order_by="name", descending=False, db_path=db_path)
    return [row for row in rows if is_active(row)]


def tracked_conditions(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return list_items("conditions", person_id, order_by="condition_name", descending=False, db_path=db_path)


def latest_labs(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return newest_of_each_test(list_items("lab_results", person_id, db_path=db_path))


def newest_of_each_test(rows: list[dict]) -> list[dict]:
    labs = sorted(rows, key=lambda lab: int(lab.get("id") or 0), reverse=True)
    undated = [lab for lab in labs if db.dayless(lab.get("lab_date"))]
    dated = [lab for lab in labs if not db.dayless(lab.get("lab_date"))]
    latest_by_test = {}
    for lab in sorted(dated, key=lambda lab: (lab["lab_date"], int(lab.get("id") or 0)), reverse=True):
        latest_by_test.setdefault(str(lab["test_name"]).lower(), lab)
    return [*latest_by_test.values(), *undated]


def upcoming_appointments(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return list_items(
        "appointments",
        person_id,
        {"appointment_date__gte": date.today().isoformat()},
        order_by="appointment_date",
        descending=False,
        db_path=db_path,
    )


def overdue_reminders(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    reminders = list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path)
    today = date.today()
    result = []
    for reminder in reminders:
        if reminder.get("status") in {"Completed", "Dismissed"}:
            continue
        due_date = _parse_iso_date(reminder.get("due_date"))
        if due_date and due_date < today:
            result.append(reminder)
    return result


def due_soon_reminders(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    reminders = list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path)
    today = date.today()
    result = []
    for reminder in reminders:
        if reminder.get("status") in {"Completed", "Dismissed"}:
            continue
        due_date = _parse_iso_date(reminder.get("due_date"))
        if not due_date:
            continue
        if 0 <= (due_date - today).days <= 7:
            result.append(reminder)
    return result


def _unit_of(reading: dict) -> str:
    return str(reading.get("unit") or "").strip().casefold()


def in_latest_unit(readings: list[dict]) -> list[dict]:
    readable = [row for row in readings if as_number(row.get("value")) is not None]
    dated = [(moment, int(row.get("id") or 0), row) for row in readable if (moment := moment_of(row.get("timestamp")))]
    newest_first = [row for *_, row in sorted(dated, key=lambda item: item[:2], reverse=True)]
    newest_first += [row for row in readable if moment_of(row.get("timestamp")) is None]
    return [row for row in newest_first if _unit_of(row) == _unit_of(newest_first[0])]


def over_readings(used: list[dict], readings: list[dict]) -> str:
    others = left_out(used, readings)
    said = f" ({others} with a different or missing unit left out)" if others else ""
    return f"over {len(used)} {'reading' if len(used) == 1 else 'readings'}{said}"


def left_out(used: list[dict], readings: list[dict]) -> int:
    return sum(as_number(row.get("value")) is not None for row in readings) - len(used)


def wearable_summary(person_id: int, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return summaries_of(list_items("wearable_records", person_id, order_by="timestamp", descending=True, db_path=db_path))


def summaries_of(readings: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for record in readings:
        groups[record["metric_type"]].append(record)

    summaries = []
    for metric_type, records in groups.items():
        used = in_latest_unit(records)
        if not used:
            continue
        numbers = [float(record["value"]) for record in used]
        summaries.append(
            {
                "metric_type": metric_type,
                "latest": numbers[0],
                "unit": used[0].get("unit"),
                "latest_timestamp": used[0]["timestamp"],
                "average": round(sum(numbers) / len(numbers), 2),
                "minimum": min(numbers),
                "maximum": max(numbers),
                "count": len(numbers),
                "left_out": left_out(used, records),
                "extent": over_readings(used, records),
            }
        )
    return summaries


def date_filter(field: str, start_date: str | None, end_date: str | None) -> dict:
    filters = {}
    if start_date:
        filters[f"{field}__gte"] = start_date
    if end_date:
        filters[f"{field}__lte"] = end_date
    return filters


def filter_health_entries(
    person_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    body_system: str | None = None,
    body_part: str | None = None,
    search: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    filters = date_filter("entry_date", start_date, end_date)
    if body_system:
        filters["body_system"] = body_system
    if body_part:
        filters["body_part__like"] = body_part
    if search:
        title_matches = list_items("health_entries", person_id, {**filters, "title__like": search}, "entry_date", True, db_path=db_path)
        note_matches = list_items("health_entries", person_id, {**filters, "note__like": search}, "entry_date", True, db_path=db_path)
        seen = set()
        merged = []
        for item in title_matches + note_matches:
            if item["id"] not in seen:
                merged.append(item)
                seen.add(item["id"])
        return sorted(merged, key=lambda item: item["entry_date"], reverse=True)
    return list_items("health_entries", person_id, filters, "entry_date", True, db_path=db_path)


def filter_labs(
    person_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    test_search: str | None = None,
    flag: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    filters = date_filter("lab_date", start_date, end_date)
    if test_search:
        filters["test_name__like"] = test_search
    if flag:
        filters["flag"] = flag
    return list_items("lab_results", person_id, filters, "lab_date", True, db_path=db_path)


def condition_lines(person_id: int, db_path: Path | str | None = None) -> list[str]:
    db_path = db.DB_PATH if db_path is None else db_path
    rows = _as_markdown(tracked_conditions(person_id, db_path=db_path))
    lines = []
    for row in rows:
        name = str(row.get("condition_name") or "").strip()
        if not name:
            continue
        source = str(row.get("source") or "").strip()
        lines.append(f"- {name} (reported by {source})" if source else f"- {name}")
    return lines or ["None recorded."]


def _as_markdown(rows: list[dict]) -> list[dict]:
    return [{key: re.sub(r"([\\`*_~])", r"\\\1", " ".join(value.split())) if isinstance(value, str) else value for key, value in row.items()} for row in rows]


def _may_be_taken(medication: dict) -> bool:
    status = str(medication.get("status") or "").strip().lower()
    ended = _parse_iso_date(medication.get("end_date"))
    return status == "paused" or (status == "unknown" and not (ended and ended < date.today()))


def _lab_text(lab: dict) -> str:
    return " ".join(f"{lab.get('result_value') or lab.get('numeric_value') or ''} {lab.get('unit') or ''} [{lab.get('flag') or 'Not flagged'}]".split())


def _labs_to_know(person_id: int, since: date, db_path: Path | str) -> list[str]:
    newest = _as_markdown(latest_labs(person_id, db_path=db_path))
    shown = {lab["id"] for lab in newest}
    now = [f"- {lab['lab_date']}: {lab['test_name']} {_lab_text(lab)}" for lab in newest if is_source_flagged(lab.get("flag"))]
    by_test = {lab["test_name"].lower(): lab for lab in reversed(newest) if day_of(lab.get("lab_date"))}
    before = []
    for lab in _as_markdown(list_items("lab_results", person_id, order_by="lab_date", db_path=db_path)):
        day = day_of(lab.get("lab_date"))
        if lab["id"] in shown or str(lab.get("flag") or "").strip().lower() != "critical" or not day or day < since:
            continue
        later = by_test.get(lab["test_name"].lower())
        newer = f", newest {_lab_text(later)} on {later['lab_date']}" if later else ""
        before.append(f"- {lab['lab_date']}: {lab['test_name']} {_lab_text(lab)}{newer}")
    return now + before


def _notes_to_know(person_id: int, since: date, db_path: Path | str) -> list[str]:
    entries = _as_markdown(list_items("health_entries", person_id, order_by="entry_date", descending=True, db_path=db_path))
    lines = []
    for position, entry in enumerate(entries):
        severity = as_number(entry.get("severity")) or 0
        is_severe = severity >= SEVERE and (day_of(entry.get("entry_date")) or since) >= since
        if position < NEWEST_NOTES or is_severe:
            lines.append(f"- {entry['entry_date']}: {entry['title']}" + (f" (severity {severity:g} of 10)" if severity >= SEVERE else ""))
    return lines


def generate_emergency_snapshot(person_id: int, db_path: Path | str | None = None) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    person = _as_markdown([get_person(person_id, db_path=db_path) or {}])[0]
    allergies = _as_markdown(list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path))
    allergies.sort(key=lambda allergy: ALLERGY_ORDER.get(str(allergy.get("severity") or "").lower(), 1))
    medicines = _as_markdown(list_items("medications", person_id, order_by="name", descending=False, db_path=db_path))
    unsure = [row for row in medicines if not is_active(row) and _may_be_taken(row)]
    since, age = date.today() - LOOK_BACK, age_of(person)
    none = ["None recorded."]

    def told(row: dict) -> str:
        return " ".join(["-", row["name"], *(row[field] for field in ("dose", "frequency") if row.get(field) not in {None, "", "Unknown"})])

    lines = [
        "# Emergency Snapshot",
        "",
        f"**Name:** {person.get('name', '')}",
        f"**Date of Birth:** {person.get('date_of_birth') or 'Not recorded.'}{f' (age {age})' if age is not None else ''}",
        f"**Emergency Contact:** {person.get('emergency_contact') or 'Not recorded.'}",
        f"**Written:** {date.today().isoformat()}",
        "",
        "## Allergies",
    ]
    lines += [f"- {a['allergen']}: {a.get('reaction') or 'reaction not recorded'} ({a.get('severity') or 'severity unknown'})" for a in allergies] or none
    lines += ["", "## Tracked Conditions", *condition_lines(person_id, db_path=db_path)]
    lines += ["", "## Active Medications", *([told(row) for row in medicines if is_active(row)] or none)]
    if unsure:
        lines += [
            "",
            "## Paused, or Not Sure If Still Taken",
            *(f"{told(row)} ({'paused' if row['status'].lower() == 'paused' else 'not sure'})" for row in unsure),
        ]
    lines += ["", "## Recent Critical/Abnormal Labs", *(_labs_to_know(person_id, since, db_path) or none)]
    lines += ["", "## Key Health Notes", *(_notes_to_know(person_id, since, db_path) or none)]
    return "\n".join(lines)
