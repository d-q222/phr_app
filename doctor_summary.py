from __future__ import annotations

import re
from datetime import date

import services
import visit_services
from healthy_living import months_old
from models import is_source_flagged
from visit_services import DIASTOLIC, LOOK_BACK, PRESSURE, SEVERE, SYSTOLIC, Database, Rows, count_of, day_text, has_result, joined, result_text, short, text_of

MOST_NOTES = 15
MOST_AHEAD = 10
MOST_BEFORE = 4
NONE = ["None recorded."]


def _plain(text: object) -> str:
    return re.sub(r"([\\`*_~])", r"\\\1", " ".join(text_of(text).split()))


def _item(name: object, *details: str) -> str:
    return f"- **{_plain(name)}**" + "".join(f"{'' if detail.startswith((',', ':', ' ')) else '. '}{detail}" for detail in details if detail)


def _day(written: object) -> str:
    day = services.day_of(written)
    return day_text(day) if day else _plain(written) or "no date"


def _section(heading: str, lines: list[str]) -> list[str]:
    return ["", f"## {heading}", *(lines or NONE)]


def _rest(count: int, what: str) -> list[str]:
    return [f"- {count_of(count, f'more {what}')} in the record, not listed here."] if count > 0 else []


def _flag(lab: dict) -> str:
    return f"[{_plain(lab.get('flag')) or 'Not flagged'}]"


def _is_critical(lab: dict) -> bool:
    return text_of(lab.get("flag")).casefold() == "critical"


def _before(earlier: Rows) -> str:
    if not earlier:
        return ""
    shown = [row for position, row in enumerate(earlier) if position < MOST_BEFORE or _is_critical(row)]
    told = [f"{_plain(result_text(row))} {_flag(row)} on {_day(row['lab_date'])}" for row in shown]
    hidden = [row for row in earlier if row not in shown]
    flagged = sum(is_source_flagged(row.get("flag")) for row in hidden)
    more = [f"and {len(hidden)} more, {flagged or 'none'} flagged"] if hidden else []
    return f"Before: {'; '.join(told + more)}"


def _limits(lab: dict) -> str:
    low, high = ("" if (limit := services.as_number(lab.get(field))) is None else f"{limit:.10g}" for field in ("reference_low", "reference_high"))
    if low and high:
        return f"Range {low} to {high}"
    return f"Range up to {high}" if high else f"Range from {low}" if low else ""


def _lab_line(newest: dict, earlier: Rows) -> str:
    value = _plain(result_text(newest)) if has_result(newest) else "no result written"
    return _item(newest["test_name"], f": {value} {_flag(newest)}, {_day(newest.get('lab_date'))}", _limits(newest), _before(earlier))


def _labs(rows: Rows) -> tuple[list[str], list[str]]:
    newest = services.newest_of_each_test(rows)
    shown = {row["id"] for row in newest}
    earlier = [row for _, row in reversed(visit_services.dated_rows(rows, "lab_date")) if row["id"] not in shown]

    def before(lab: dict) -> Rows:
        same = text_of(lab["test_name"]).casefold()
        return [row for row in earlier if text_of(row["test_name"]).casefold() == same] if services.day_of(lab.get("lab_date")) else []

    told = [(lab, before(lab)) for lab in newest]
    told.sort(key=lambda item: not any(map(_is_critical, [item[0], *item[1]])))
    now = [item for item in told if is_source_flagged(item[0].get("flag"))]
    then = [item for item in told if item not in now and any(is_source_flagged(row.get("flag")) for row in item[1])]
    other = [item for item in told if item not in now and item not in then]
    flagged = [
        *_section("Flagged by the Lab", [_lab_line(*item) for item in now]),
        *(_section("Flagged Before, Not in the Newest Result", [_lab_line(*item) for item in then]) if then else []),
    ]
    return flagged, _section("Other Lab Results", [_lab_line(*item) for item in other]) if other else []


def _medicines(person_id: int, since: date, db_path: Database) -> list[str]:
    sheet = visit_services.medicines_sheet(person_id, since, db_path)
    groups = {group["heading"]: group["lines"] for group in sheet["groups"]}

    def lines(heading: str) -> list[str]:
        return [_item(row["name"], f": {_plain(row['detail'])}" if row["detail"] else "", _plain(short(row["note"]))) for row in groups.get(heading, [])]

    taking, unclear, stopped = (lines(heading) for heading in ("Taking now", "The record does not say if these are still taken", "Paused or stopped"))
    total = len(services.list_items("medications", person_id, db_path=db_path))
    older = total - len(taking) - len(unclear) - len(stopped)
    return [
        *_section("Medicines Taken Now", taking),
        *(_section("Medicines That May Still Be Taken", unclear) if unclear else []),
        *(_section("Medicines Paused or Stopped", stopped + _rest(older, "stopped earlier")) if stopped or older else []),
    ]


def _notes(rows: Rows) -> list[str]:
    dated = [row for _, row in reversed(visit_services.dated_rows(rows, "entry_date"))]
    ordered = dated + [row for row in rows if row not in dated]
    severity = {row["id"]: services.as_number(row.get("severity")) for row in ordered}
    shown = [row for position, row in enumerate(ordered) if position < MOST_NOTES or (severity[row["id"]] or 0) >= SEVERE]
    told = [
        _item(
            row["title"],
            f", {_day(row.get('entry_date'))}",
            f", severity {severity[row['id']]:g} of 10" if severity[row["id"]] else "",
            _plain(row.get("note")),
        )
        for row in shown
    ]
    return told + _rest(len(ordered) - len(shown), "note")


def _amount(value: float) -> str:
    return f"{round(value) if abs(value) >= 1000 else round(value, 1):.10g}"


def _readings(rows: Rows) -> list[str]:
    kinds = {row["metric_type"]: row for row in services.summaries_of(rows)}
    upper, lower = kinds.get(SYSTOLIC), kinds.get(DIASTOLIC)
    told = []
    if upper and lower and all(upper[part] == lower[part] for part in ("unit", "count", "latest_timestamp", "extent")):
        pair = {part: f"{_amount(upper[part])}/{_amount(lower[part])}" for part in ("latest", "average")}
        told = [(PRESSURE, pair["latest"], pair["average"], kinds.pop(SYSTOLIC))]
        kinds.pop(DIASTOLIC)
    told += [(name, f"{row['latest']:.12g}", _amount(row["average"]), row) for name, row in sorted(kinds.items())]
    lines = []
    for name, latest, average, row in told:
        unit = f" {_plain(row['unit'])}" if text_of(row["unit"]) else ""
        lines.append(_item(name, f": latest {latest}{unit} on {_day(row['latest_timestamp'])}, average {average}{unit} {row['extent']}"))
    return lines


def _ahead(person_id: int, db_path: Database) -> list[str]:
    visits = visit_services.upcoming(person_id, db_path)
    due = visit_services.to_do(person_id, db_path)
    when = {"overdue": " (overdue)", "ahead": "", "undated": ""}
    return [
        *_section(
            "Upcoming Appointments",
            [_item(row["title"], f", {_plain(joined(row.get('provider'), _day(row['appointment_date'])))}") for row in visits[:MOST_AHEAD]]
            + _rest(len(visits) - MOST_AHEAD, "appointment"),
        ),
        *_section(
            "Follow-Up Items",
            [_item(row["title"], f", due {_day(row['due_date'])}{when[row['when']]}" if text_of(row.get("due_date")) else "") for row in due[:MOST_AHEAD]]
            + _rest(len(due) - MOST_AHEAD, "follow-up item"),
        ),
    ]


def _period(start: str | None, end: str | None) -> str:
    if start and end:
        return f"from {_day(start)} to {_day(end)}"
    return f"from {_day(start)} on" if start else f"up to {_day(end)}"


def _opening(person: dict, period: str, left_out: list[str]) -> list[str]:
    day = services.day_of(person.get("date_of_birth"))
    age = f" ({count_of(months_old(day, date.today()) // 12, 'year')} old)" if day and day <= date.today() else ""
    born = f"{_day(person['date_of_birth'])}{age}" if text_of(person.get("date_of_birth")) else "Not recorded"
    return [
        "# Provider Summary",
        "",
        f"- **{_plain(person.get('name'))}**",
        f"- Date of birth: {born}",
        f"- Sex: {_plain(person.get('sex')) or 'Not recorded'}",
        f"- Emergency contact: {_plain(person.get('emergency_contact')) or 'Not recorded'}",
        f"- Written on {day_text(date.today())} from records kept by the family",
        *([f"- Lab results, notes and home readings are {period}"] if period else []),
        *([f"- Left out of this copy: {', '.join(left_out)}"] if left_out else []),
    ]


def write(
    person_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    include_labs: bool = True,
    include_timeline: bool = True,
    include_wearables: bool = True,
    db_path: Database = None,
) -> str:
    person = services.get_person(person_id, db_path=db_path) or {}
    left_out = [name for name, kept in (("lab results", include_labs), ("notes", include_timeline), ("home readings", include_wearables)) if not kept]
    since = services.day_of(start_date) or date.today() - LOOK_BACK
    allergies = services.list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path)
    lines = _opening(person, _period(start_date, end_date) if start_date or end_date else "", left_out)
    lines += _section("Questions to Ask", [f"- {_plain(row['title'])}" for row in visit_services.open_questions(person_id, db_path)])
    flagged, other = _labs(services.filter_labs(person_id, start_date, end_date, db_path=db_path)) if include_labs else ([], [])
    lines += flagged
    lines += _medicines(person_id, since, db_path)
    lines += _section(
        "Allergies", [_item(row["allergen"], f" ({_plain(row.get('severity')) or 'severity unknown'})", _plain(row.get("reaction"))) for row in allergies]
    )
    lines += ["", "## Tracked Conditions", *services.condition_lines(person_id, db_path=db_path)]
    if include_timeline:
        lines += _section("Health Notes", _notes(services.filter_health_entries(person_id, start_date, end_date, db_path=db_path)))
    lines += other
    if include_wearables:
        readings = services.list_items("wearable_records", person_id, services.date_filter("timestamp", start_date, end_date), db_path=db_path)
        lines += _section("Home Readings", _readings(readings))
    lines += _ahead(person_id, db_path)
    lines += ["", "## About This Person", _plain(person.get("notes")) or NONE[0]]
    return "\n".join(lines)
