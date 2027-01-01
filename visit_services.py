from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import services
from models import is_source_flagged
from services import day_of, moment_of
from validation import parse_plain_decimal

QUESTION = "Question for a visit"
PREPARED = "Appointment prep"
OVER = {"Completed", "Canceled", "Missed"}
CLOSED = {"Completed", "Dismissed"}
RECORDS = ("medications", "allergies", "conditions", "lab_results", "wearable_records", "health_entries", "appointments", "reminders")
LOOK_BACK = timedelta(days=182)
MOST_READINGS = 30
MOST_DAYS = 28
MOST_SUGGESTIONS = 6
SEVERE = 7
MOST_QUOTED = 120
PAIR = SYSTOLIC, DIASTOLIC = "Blood Pressure Systolic", "Blood Pressure Diastolic"
PRESSURE = "Blood pressure"

Rows = list[dict]
Database = Path | str | None


def text_of(value: object) -> str:
    return str(value if value is not None else "").strip()


def day_text(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def number_text(value: float) -> str:
    return f"{round(value, 4):.10g}"


def dated_rows(rows: Rows, field: str) -> list[tuple[date, dict]]:
    found = [(moment, int(row["id"]), row) for row in rows if (moment := moment_of(row.get(field)))]
    return [(moment[0], row) for moment, _, row in sorted(found, key=lambda item: item[:2])]


def has_result(lab: dict) -> bool:
    return bool(text_of(lab.get("result_value")) or text_of(lab.get("numeric_value")))


def result_text(lab: dict) -> str:
    value = text_of(lab.get("result_value")) or text_of(lab.get("numeric_value"))
    return f"{value or 'No result recorded'} {text_of(lab.get('unit'))}".strip()


def upcoming(person_id: int, db_path: Database = None) -> Rows:
    rows = services.upcoming_appointments(person_id, db_path=db_path)
    return [row for _, row in dated_rows(rows, "appointment_date") if row.get("status") not in OVER]


def _reminders(person_id: int, db_path: Database) -> Rows:
    return services.list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path)


def _open_questions(person_id: int, db_path: Database) -> Rows:
    return [row for row in reversed(_reminders(person_id, db_path)) if row.get("reminder_type") == QUESTION and row.get("status") not in CLOSED]


def asked(person_id: int, db_path: Database = None) -> set[str]:
    return {text_of(row["title"]) for row in _open_questions(person_id, db_path)}


def _visit_days(person_id: int, db_path: Database) -> dict[str, dict]:
    rows = services.list_items("appointments", person_id, order_by="appointment_date", db_path=db_path)
    return {text_of(row["appointment_date"]): row for row in rows if row.get("status") not in {"Canceled", "Missed"}}


def questions_for(person_id: int, visit: dict, db_path: Database = None) -> Rows:
    days = _visit_days(person_id, db_path)
    coming = upcoming(person_id, db_path)
    is_next = bool(coming) and coming[0]["id"] == visit["id"]
    rows = [row for row in _open_questions(person_id, db_path) if row["due_date"] == visit["appointment_date"] or (is_next and row["due_date"] not in days)]
    return sorted(rows, key=lambda row: int(row["id"]))


def left_from_earlier(person_id: int, db_path: Database = None) -> Rows:
    days = _visit_days(person_id, db_path)
    today = date.today()
    has_next = bool(upcoming(person_id, db_path))
    found: dict[int | None, dict] = {}
    for row in sorted(_open_questions(person_id, db_path), key=lambda row: int(row["id"])):
        visit = days.get(row["due_date"])
        if (visit and ((day_of(row["due_date"]) or today) < today or visit.get("status") == "Completed")) or not (visit or has_next):
            question = {"id": row["id"], "text": row["title"]}
            found.setdefault(visit and visit["id"], {"visit": visit, "questions": []})["questions"].append(question)
    return list(found.values())


def _since(person_id: int, visit: dict, db_path: Database) -> tuple[date, bool]:
    today = date.today()
    provider = text_of(visit.get("provider")).casefold()
    rows = services.list_items("appointments", person_id, db_path=db_path)
    seen = [(day, row) for day, row in dated_rows(rows, "appointment_date") if row.get("status") == "Completed" and day <= today and row["id"] != visit["id"]]
    same = [day for day, row in seen if provider and text_of(row.get("provider")).casefold() == provider]
    return (same[-1], True) if same else (today - LOOK_BACK, False)


def line(name: str, detail: str = "", *, day: object = None, flag: object = None, note: object = None) -> dict:
    return {"name": name, "detail": detail, "date": text_of(day) or None, "flag": text_of(flag) or None, "note": text_of(note) or None}


def group(heading: str, lines: Rows) -> Rows:
    return [{"heading": heading, "lines": lines}] if lines else []


def count_of(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def joined(*parts: object) -> str:
    return ", ".join(filter(None, map(text_of, parts)))


def medicines_sheet(person_id: int, since: date, db_path: Database) -> dict:
    rows = services.list_items("medications", person_id, order_by="name", descending=False, db_path=db_path)
    taking = [row for row in rows if services.is_active(row)]
    unclear = [row for row in rows if row not in taking and text_of(row.get("status")) in {"", "Unknown"}]
    ended = [
        row for row in rows if row not in taking and row not in unclear and (row.get("status") == "Paused" or (day_of(row.get("end_date")) or since) >= since)
    ]
    allergies = services.list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path)

    def known_parts(row: dict, *fields: str) -> str:
        return joined(*(row.get(field) for field in fields if text_of(row.get(field)) != "Unknown"))

    def dated(word: str, written: object) -> str:
        day = day_of(written)
        return f"{word} {day_text(day) if day else written}" if text_of(written) else ""

    def lines(group: Rows) -> Rows:
        return [
            line(
                row["name"],
                joined(known_parts(row, "dose", "frequency"), dated("since", row.get("start_date")), dated("until", row.get("end_date"))),
                note=row.get("notes"),
            )
            for row in group
        ]

    stopped = [line(row["name"], joined(known_parts(row, "status", "dose"), dated("until", row.get("end_date"))), note=row.get("notes")) for row in ended]
    known = [line(row["allergen"], joined(row.get("reaction"), row.get("severity")), note=row.get("notes")) for row in allergies]
    summary = f"{count_of(len(taking), 'medicine')} taken now, {count_of(len(allergies), 'allergy', 'allergies')}"
    groups = [
        *group("Taking now", lines(taking)),
        *group("The record does not say if these are still taken", lines(unclear)),
        *group("Paused or stopped", stopped),
        *group("Allergies", known),
    ]
    return {"summary": summary, "groups": groups}


def _results(person_id: int, _since: date, db_path: Database) -> dict:
    latest = services.latest_labs(person_id, db_path=db_path)
    shown = {row["id"] for row in latest}
    rows = services.list_items("lab_results", person_id, order_by="lab_date", db_path=db_path)
    earlier = [row for row in rows if row["id"] not in shown and is_source_flagged(row.get("flag"))]

    def lines(group: Rows) -> Rows:
        return [line(row["test_name"], result_text(row), day=row.get("lab_date"), flag=row.get("flag"), note=row.get("notes")) for row in group]

    flagged = sum(is_source_flagged(row.get("flag")) for row in latest)
    return {
        "summary": f"{count_of(len(latest), 'result')}, {flagged or 'none'} flagged by the lab" if latest else "",
        "groups": [*group("Latest result of each test", lines(latest)), *group("Flagged earlier", lines(earlier))],
    }


def _pressure_pairs(rows: Rows) -> dict[int, dict]:
    taken = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if services.as_number(row.get("value")) is not None:
            taken[text_of(row["timestamp"]), text_of(row.get("unit"))][row["metric_type"]].append(row)
    return {kinds[SYSTOLIC][0]["id"]: kinds[DIASTOLIC][0] for kinds in taken.values() if len(kinds[SYSTOLIC]) == len(kinds[DIASTOLIC]) == 1}


def paired_readings(rows: Rows) -> dict[tuple[str, str], list[tuple[str, str, float]]]:
    lower = _pressure_pairs(rows)
    paired = {row["id"] for row in lower.values()}
    found = defaultdict(list)
    for _, row in dated_rows(rows, "timestamp"):
        moment, metric, value = text_of(row["timestamp"]), row["metric_type"], services.as_number(row.get("value"))
        if value is None:
            continue
        text = number_text(value)
        if row["id"] in paired:
            continue
        if row["id"] in lower:
            metric, text = PRESSURE, f"{text}/{number_text(services.as_number(lower[row['id']]['value']) or 0)}"
        found[metric, text_of(row.get("unit"))].append((moment, text, value))
    return dict(found)


def _readings(person_id: int, since: date, db_path: Database) -> dict:
    rows = services.list_items("wearable_records", person_id, db_path=db_path)
    recent = {name: [item for item in items if (day_of(item[0]) or since) >= since] for name, items in paired_readings(rows).items()}
    recent = {name: items for name, items in recent.items() if items}
    groups = []
    for (metric, unit), items in sorted(recent.items()):
        kept = items[-MOST_READINGS:]
        extent = f", latest {len(kept)} of {len(items)}" if len(kept) < len(items) else ""
        groups += group(f"{metric}{f' ({unit})' if unit else ''}{extent}", [line("", text, day=moment) for moment, text, _ in kept])
    total = sum(map(len, recent.values()))
    return {"summary": f"{count_of(total, 'reading')} of {count_of(len(recent), 'kind')}", "groups": groups}


def _notes(person_id: int, since: date, db_path: Database) -> dict:
    rows = services.list_items("health_entries", person_id, db_path=db_path)
    recent = [row for day, row in reversed(dated_rows(rows, "entry_date")) if day >= since]
    lines = [
        line(row["title"], f"Severity {row['severity']} of 10" if row.get("severity") else "", day=row["entry_date"], note=row.get("note")) for row in recent
    ]
    return {"summary": f"{count_of(len(lines), 'note')} you wrote", "groups": group("Newest first", lines)}


def _visits(person_id: int, since: date, db_path: Database) -> dict:
    rows = services.list_items("appointments", person_id, db_path=db_path)
    recent = [row for day, row in reversed(dated_rows(rows, "appointment_date")) if row.get("status") == "Completed" and since <= day <= date.today()]
    lines = [line(row["title"], joined(row.get("provider"), row.get("location")), day=row["appointment_date"], note=row.get("notes")) for row in recent]
    return {"summary": count_of(len(lines), "other visit"), "groups": group("Newest first", lines)}


SHEETS = {
    "medicines": ("Medicines and allergies", medicines_sheet),
    "results": ("Lab results", _results),
    "readings": ("Home readings", _readings),
    "notes": ("Notes about how things went", _notes),
    "visits": ("Other recent visits", _visits),
}


def _sheet_title(sheet: str) -> str:
    return f"In the folder: {SHEETS[sheet][0]}"


def _packed(person_id: int, visit: dict, db_path: Database) -> Rows:
    return [row for row in _reminders(person_id, db_path) if row.get("reminder_type") == PREPARED and row["due_date"] == visit["appointment_date"]]


def voice_of(person: dict) -> tuple[str, str, str]:
    is_self = text_of(person.get("relationship")).casefold() in {"self", ""}
    name = text_of(person.get("name")).split(" ")[0]
    return ("my", "me", "I") if is_self else (f"{name}'s", name, "We")


def ask_about_result(lab: dict, day: date, mine: str, me: str) -> str:
    owner = mine[0].upper() + mine[1:]
    return f"{owner} {lab['test_name']} was {result_text(lab)} on {day_text(day)}, and the lab flagged it {lab['flag']}. What does that mean for {me}?"


def short(text: object) -> str:
    written = text_of(text)
    return written if len(written) <= MOST_QUOTED else f"{written[: MOST_QUOTED - 3].rstrip()}..."


def ask_about_note(row: dict, day: date, wrote: str) -> str:
    return f'{wrote} wrote down "{short(row["title"])}" on {day_text(day)}, severity {row["severity"]} of 10. Is there anything to follow up?'


def critical_before(person_id: int, since: date, db_path: Database = None) -> list[tuple[dict, dict, str]]:
    by_test = {text_of(lab["test_name"]).casefold(): lab for lab in services.latest_labs(person_id, db_path=db_path)}
    found = []
    for day, lab in dated_rows(services.list_items("lab_results", person_id, {"flag": "Critical"}, db_path=db_path), "lab_date"):
        newest = by_test.get(text_of(lab["test_name"]).casefold(), lab)
        later = day_of(newest.get("lab_date"))
        if day >= since and newest["id"] != lab["id"] and not is_source_flagged(newest.get("flag")) and later:
            first = f"The {lab['test_name']} result was flagged Critical on {day_text(day)}"
            newer = f"The newest result was {result_text(newest)} on {day_text(later)}." if has_result(newest) else "No result is written down since."
            found.append((lab, newest, f"{first}. {newer} Does it need checking again?"))
    return found


def suggestions(person_id: int, since: date, db_path: Database = None) -> list[str]:
    mine, me, wrote = voice_of(services.get_person(person_id, db_path=db_path) or {})
    latest = services.latest_labs(person_id, db_path=db_path)
    found = [
        ask_about_result(lab, day, mine, me)
        for lab in sorted(latest, key=lambda row: text_of(row.get("flag")) != "Critical")
        if is_source_flagged(lab.get("flag")) and (day := day_of(lab.get("lab_date")))
    ]
    found += [text for _, _, text in critical_before(person_id, since, db_path)]
    entries = services.list_items("health_entries", person_id, db_path=db_path)
    found += [
        ask_about_note(row, day, wrote)
        for day, row in reversed(dated_rows(entries, "entry_date"))
        if day >= since and (services.as_number(row.get("severity")) or 0) >= SEVERE
    ]
    medicines = services.list_items("medications", person_id, db_path=db_path)
    found += [
        f"{row['name']} was stopped on {day_text(day)}. Is there anything to follow up?"
        for day, row in reversed(dated_rows(medicines, "end_date"))
        if day >= since and row.get("status") == "Stopped"
    ]
    if any(metric == PRESSURE for metric, _ in paired_readings(services.list_items("wearable_records", person_id, db_path=db_path))):
        found.append(f"What do you see in {mine} home blood pressure readings?")
    return found[:MOST_SUGGESTIONS]


def folder(person_id: int, visit: dict, db_path: Database = None) -> dict:
    since, is_same_provider = _since(person_id, visit, db_path)
    packed = {text_of(row["title"]) for row in _packed(person_id, visit, db_path)}
    questions = questions_for(person_id, visit, db_path)
    already = {text_of(row["title"]) for row in questions}
    sheets = []
    for key, (title, build) in SHEETS.items():
        sheet = build(person_id, since, db_path)
        if sheet["groups"]:
            sheets.append({"id": key, "title": title, "packed": _sheet_title(key) in packed, **sheet})
    return {
        "visit": visit,
        "days_away": ((day_of(visit["appointment_date"]) or date.today()) - date.today()).days,
        "since": since.isoformat(),
        "since_last_visit": is_same_provider,
        "sheets": sheets,
        "questions": [{"id": row["id"], "text": row["title"]} for row in questions],
        "suggestions": [text for text in suggestions(person_id, since, db_path) if text not in already],
    }


def pack(person_id: int, visit: dict, sheet: str, *, packed: bool, db_path: Database = None) -> None:
    title = _sheet_title(sheet)
    found = [row for row in _packed(person_id, visit, db_path) if text_of(row["title"]) == title]
    if packed and not found:
        data = {"reminder_type": PREPARED, "title": title, "due_date": visit["appointment_date"], "status": "Completed"}
        services.create_item("reminders", person_id, data, db_path=db_path)
    for row in [] if packed else found:
        services.delete_item("reminders", person_id=person_id, record_id=row["id"], db_path=db_path)


def move_folder(person_id: int, old_day: str, new_day: str, db_path: Database = None) -> None:
    if old_day == new_day or old_day in _visit_days(person_id, db_path):
        return
    for row in _reminders(person_id, db_path):
        is_open_question = row.get("reminder_type") == QUESTION and row.get("status") not in CLOSED
        is_sheet = row.get("reminder_type") == PREPARED and text_of(row["title"]) in {_sheet_title(sheet) for sheet in SHEETS}
        if row["due_date"] == old_day and (is_open_question or is_sheet):
            services.update_item("reminders", person_id=person_id, record_id=row["id"], data={"due_date": new_day}, db_path=db_path)


def add_question(person_id: int, visit: dict, text: str, db_path: Database = None) -> None:
    if any(text_of(row["title"]) == text for row in questions_for(person_id, visit, db_path)):
        return
    data = {"reminder_type": QUESTION, "title": text, "due_date": visit["appointment_date"], "status": "Upcoming"}
    services.create_item("reminders", person_id, data, db_path=db_path)


def to_do(person_id: int, db_path: Database = None) -> Rows:
    today = date.today()
    rows = [row for row in _reminders(person_id, db_path) if row.get("status") not in CLOSED and row.get("reminder_type") != QUESTION]
    dated = [row | {"when": "overdue" if day < today else "ahead"} for day, row in dated_rows(rows, "due_date")]
    return dated + [row | {"when": "undated"} for row in rows if not day_of(row.get("due_date"))]


def flags(person_id: int, db_path: Database = None) -> Rows:
    rows = services.list_items("lab_results", person_id, order_by="lab_date", db_path=db_path)
    found = []
    for latest in services.latest_labs(person_id, db_path=db_path):
        name = text_of(latest["test_name"]).casefold()
        same = [row for row in rows if text_of(row["test_name"]).casefold() == name and is_source_flagged(row.get("flag")) and row["id"] != latest["id"]]
        critical = next((row for row in same if row["flag"] == "Critical"), None)
        is_current = is_source_flagged(latest.get("flag"))
        if is_current:
            found.append({"test": latest["test_name"], "current": True, "flagged": latest, "latest": latest})
        worst = critical or (None if is_current else next(iter(same), None))
        if worst and latest.get("flag") != "Critical" and day_of(latest.get("lab_date")):
            found.append({"test": latest["test_name"], "current": False, "flagged": worst, "latest": latest})
    return sorted(found, key=lambda item: (not item["current"], item["flagged"]["flag"] != "Critical"))


def changes(person_id: int, db_path: Database = None) -> Rows:
    labs, readings = (services.list_items(table, person_id, db_path=db_path) for table in ("lab_results", "wearable_records"))
    return changes_in(labs, readings)


def changes_in(lab_rows: Rows, reading_rows: Rows) -> Rows:
    labs = defaultdict(list)
    for _, row in dated_rows(lab_rows, "lab_date"):
        written = text_of(row.get("result_value"))
        value = parse_plain_decimal(written or row.get("numeric_value"))
        labs[text_of(row["test_name"]).casefold()].append(
            (row["test_name"], row["lab_date"], written or text_of(value), value, text_of(row.get("unit")), row.get("flag"))
        )
    series = [points for points in labs.values() if len({point[4] for point in points}) == 1 and all(point[3] is not None for point in points)]
    readings = paired_readings(reading_rows)
    metrics = [metric for metric, _ in readings]
    newest = {side: max((day_of(items[-1][0]) or date.min for (metric, _), items in readings.items() if metric == side), default=date.min) for side in PAIR}
    newer_pressure = min(newest.values())
    series += [
        [(metric, *item, unit, None) for item in items] for (metric, unit), items in readings.items() if metrics.count(metric) == 1 and metric != "Other"
    ]
    found = []
    for points in series:
        (name, first_day, first_text, first, unit, _), (_, last_day, last_text, last, _, flag) = points[0], points[-1]
        is_outdated = name == PRESSURE and newer_pressure >= (day_of(last_day) or date.min)
        if len(points) < 2 or day_of(first_day) == day_of(last_day) or is_outdated:
            continue
        found.append(
            {
                "name": name,
                "unit": unit,
                "first": first_text,
                "first_date": first_day,
                "latest": last_text,
                "latest_date": last_day,
                "difference": None if name == PRESSURE else round(last - first, 4),
                "count": len(points),
                "flag": text_of(flag) or None,
                "rank": 0 if is_source_flagged(flag) else 1 if text_of(name).casefold() in labs else 2,
                "size": abs(last - first) / (abs(first) or 1),
            }
        )
    return sorted(found, key=lambda item: (item.pop("rank"), -item.pop("size"), item["name"]))


def recorded_days(person_id: int, db_path: Database = None) -> Rows:
    today = date.today()
    days = defaultdict(list)

    def rows(table: str) -> Rows:
        return services.list_items(table, person_id, db_path=db_path)

    def add(day: date | None, kind: str, text: str, flag: object = None) -> None:
        if day and day <= today:
            days[day].append({"kind": kind, "text": text, "flag": text_of(flag) or None})

    for row in rows("health_entries"):
        add(day_of(row["entry_date"]), "note", row["title"])
    for row in rows("lab_results"):
        add(day_of(row["lab_date"]), "result", f"{row['test_name']} {result_text(row)}", row.get("flag"))
    for (metric, unit), items in paired_readings(rows("wearable_records")).items():
        for moment, text, _ in items:
            add(day_of(moment), "reading", f"{metric} {text} {unit}".strip())
    for row in rows("appointments"):
        if row.get("status") == "Completed":
            add(day_of(row["appointment_date"]), "visit", joined(row["title"], row.get("provider")))
    for row in rows("medications"):
        add(day_of(row.get("start_date")), "medicine", f"Started {row['name']}")
        add(day_of(row.get("end_date")), "medicine", f"Last day of {row['name']}")
    return [{"date": day.isoformat(), "items": days[day]} for day in sorted(days)[-MOST_DAYS:]]


def home(person_id: int, db_path: Database = None) -> dict:
    coming = upcoming(person_id, db_path)
    return {
        "has_records": any(services.list_items(table, person_id, limit=1, db_path=db_path) for table in RECORDS),
        "medicines_now": sum(services.is_active(row) for row in services.list_items("medications", person_id, db_path=db_path)),
        "allergies": len(services.list_items("allergies", person_id, db_path=db_path)),
        "folder": folder(person_id, coming[0], db_path) if coming else None,
        "later_visits": coming[1:],
        "left_questions": left_from_earlier(person_id, db_path),
        "to_do": to_do(person_id, db_path),
        "flags": flags(person_id, db_path),
        "changes": changes(person_id, db_path),
        "days": recorded_days(person_id, db_path),
    }
