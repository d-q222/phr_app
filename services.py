from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from math import isfinite
from pathlib import Path

import db
from models import is_source_flagged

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


def recent_health_entries(person_id: int, limit: int = 5, db_path: Path | str | None = None) -> list[dict]:
    db_path = db.DB_PATH if db_path is None else db_path
    return list_items("health_entries", person_id, order_by="entry_date", descending=True, limit=limit, db_path=db_path)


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


def _summary_line(summary: dict) -> str:
    unit = f" {summary['unit']}" if summary["unit"] else ""
    average = f"average {summary['average']:.12g}{unit} {summary['extent']}"
    return f"- {summary['metric_type']}: latest {summary['latest']:.12g}{unit}, {average}"


def _date_filter(field: str, start_date: str | None, end_date: str | None) -> dict:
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
    filters = _date_filter("entry_date", start_date, end_date)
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
    filters = _date_filter("lab_date", start_date, end_date)
    if test_search:
        filters["test_name__like"] = test_search
    if flag:
        filters["flag"] = flag
    return list_items("lab_results", person_id, filters, "lab_date", True, db_path=db_path)


def _condition_lines(person_id: int, db_path: Path | str | None = None) -> list[str]:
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
    return [{key: re.sub(r"([\\`*_~])", r"\\\1", value) if isinstance(value, str) else value for key, value in row.items()} for row in rows]


def generate_provider_summary(
    person_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    include_labs: bool = True,
    include_timeline: bool = True,
    include_wearables: bool = True,
    db_path: Path | str | None = None,
) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    person = _as_markdown([get_person(person_id, db_path=db_path) or {}])[0]
    lines = [
        "# Provider Summary",
        "",
        "## Patient Overview",
        f"- Name: {person.get('name', '')}",
        f"- Date of birth: {person.get('date_of_birth') or ''}",
        f"- Sex: {person.get('sex') or ''}",
        f"- Relationship: {person.get('relationship') or ''}",
        "",
        "## Emergency Contact",
        person.get("emergency_contact") or "Not recorded.",
        "",
        "## Allergies",
    ]
    allergies = _as_markdown(list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path))
    lines += [f"- {a['allergen']} ({a.get('severity') or 'severity unknown'}): {a.get('reaction') or ''}" for a in allergies] or ["None recorded."]
    lines += ["", "## Tracked Conditions"]
    lines += _condition_lines(person_id, db_path=db_path)
    lines += ["", "## Active Medications"]
    meds = _as_markdown(active_medications(person_id, db_path=db_path))
    lines += [f"- {m['name']} {m.get('dose') or ''} {m.get('frequency') or ''}".strip() for m in meds] or ["None recorded."]
    if include_timeline:
        lines += ["", "## Recent Health Timeline"]
        entries = _as_markdown(filter_health_entries(person_id, start_date, end_date, db_path=db_path))[:15]
        lines += [f"- {e['entry_date']}: {e['title']} ({e.get('body_system') or 'General'})" for e in entries] or ["None recorded."]
    if include_labs:
        lines += ["", "## Recent Labs"]
        labs = _as_markdown(filter_labs(person_id, start_date, end_date, db_path=db_path))[:20]
        lines += [
            f"- {lab['lab_date']}: {lab['test_name']} {lab.get('result_value') or lab.get('numeric_value') or ''} {lab.get('unit') or ''} [{lab.get('flag') or 'Not flagged'}]".strip()
            for lab in labs
        ] or ["None recorded."]
    lines += ["", "## Upcoming Appointments"]
    appointments = _as_markdown(upcoming_appointments(person_id, db_path=db_path))[:10]
    lines += [f"- {a['appointment_date']}: {a['title']} with {a.get('provider') or 'provider not recorded'}" for a in appointments] or ["None recorded."]
    lines += ["", "## Overdue / Active Follow-Up Items"]
    reminders = _as_markdown(overdue_reminders(person_id, db_path=db_path)) + _as_markdown(due_soon_reminders(person_id, db_path=db_path))
    lines += [f"- {r['due_date']}: {r['title']} ({r['status']})" for r in reminders] or ["None recorded."]
    if include_wearables:
        lines += ["", "## Recent Wearable Summary"]
        summaries = _as_markdown(wearable_summary(person_id, db_path=db_path))
        lines += [_summary_line(summary) for summary in summaries] or ["None recorded."]
    lines += ["", "## Patient Notes", person.get("notes") or "None recorded."]
    return "\n".join(lines)


def generate_emergency_snapshot(person_id: int, db_path: Path | str | None = None) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    person = _as_markdown([get_person(person_id, db_path=db_path) or {}])[0]
    allergies = _as_markdown(list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path))
    meds = _as_markdown(active_medications(person_id, db_path=db_path))
    critical_labs = [lab for lab in _as_markdown(latest_labs(person_id, db_path=db_path)) if is_source_flagged(lab.get("flag"))]
    entries = _as_markdown(recent_health_entries(person_id, limit=5, db_path=db_path))
    lines = [
        "# Emergency Snapshot",
        "",
        f"**Name:** {person.get('name', '')}",
        f"**Date of Birth:** {person.get('date_of_birth') or ''}",
        f"**Emergency Contact:** {person.get('emergency_contact') or 'Not recorded.'}",
        "",
        "## Allergies",
    ]
    lines += [f"- {a['allergen']}: {a.get('reaction') or ''} ({a.get('severity') or 'severity unknown'})" for a in allergies] or ["None recorded."]
    lines += ["", "## Tracked Conditions"]
    lines += _condition_lines(person_id, db_path=db_path)
    lines += ["", "## Active Medications"]
    lines += [f"- {m['name']} {m.get('dose') or ''} {m.get('frequency') or ''}".strip() for m in meds] or ["None recorded."]
    lines += ["", "## Key Health Notes"]
    lines += [f"- {e['entry_date']}: {e['title']}" for e in entries] or ["None recorded."]
    lines += ["", "## Recent Critical/Abnormal Labs"]
    lines += [
        f"- {lab['lab_date']}: {lab['test_name']} {lab.get('result_value') or lab.get('numeric_value') or ''} {lab.get('unit') or ''} [{lab.get('flag')}]".strip()
        for lab in critical_labs
    ] or ["None recorded."]
    return "\n".join(lines)
