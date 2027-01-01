from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Literal

import db
import services
import visit_services as visits
from models import is_source_flagged
from visit_services import Rows, count_of, group, joined, line

DISCLAIMER = (
    "This report is for organization and education only. It is not a diagnosis or medical advice. "
    "Please discuss important findings, symptoms, medication questions, or abnormal results with a qualified healthcare professional."
)

URGENT_WARNING = (
    "Some symptoms may require urgent medical attention. If these symptoms are current, severe, or worsening, seek emergency care or call emergency services."
)

RED_FLAG_TERMS = [
    "chest pain",
    "stroke symptoms",
    "severe shortness of breath",
    "severe allergic reaction",
    "suicidal thoughts",
    "severe bleeding",
    "fainting",
    "loss of consciousness",
]

Focus = Literal["Everything", "Lab results", "Medicines", "Activity and sleep", "Weight", "Symptoms", "Next visit", "To do"]
Context = dict[str, Rows]
ACTIVITY = {"Steps", "Active Minutes", "Sleep", "Heart Rate", "Resting Heart Rate", "Heart Rate Variability", "Oxygen Saturation"}
MOST_CHANGES = 5
MOST_WEIGHTS = 12
GAPS = "Missing from the records"


def collect_health_context(person_id: int, date_range: tuple | None, db_path=db.DB_PATH) -> Context:
    start, end = date_range or (None, None)
    coming = visits.upcoming(person_id, db_path)
    limits = {f"timestamp__{side}": day for side, day in (("gte", start), ("lte", end)) if day}
    return {
        "medications": services.list_items("medications", person_id, order_by="name", descending=False, db_path=db_path),
        "medicine_groups": visits.medicines_sheet(person_id, date.min, db_path)["groups"],
        "allergies": services.list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path),
        "labs": services.filter_labs(person_id, start, end, db_path=db_path),
        "health_entries": services.filter_health_entries(person_id, start, end, db_path=db_path),
        "appointments": coming,
        "folder": [visits.folder(person_id, coming[0], db_path)] if coming else [],
        "reminders": services.list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path),
        "to_do": visits.to_do(person_id, db_path),
        "wearables": services.list_items("wearable_records", person_id, limits, "timestamp", True, db_path=db_path),
    }


def has_urgent_words(context: Context) -> bool:
    rows = [row for name in ("health_entries", "labs", "appointments", "reminders") for row in context[name]]
    words = " ".join(str(value).lower() for row in rows for value in row.values() if value is not None)
    return any(term in words for term in RED_FLAG_TERMS)


def _moved(difference: float, unit: str, first_day: object) -> str:
    day = visits.day_text(found) if (found := services.day_of(first_day)) else first_day
    if not difference:
        return f"The same as the first, on {day}"
    return f"{_exact(abs(round(difference, 2)), unit)} {'lower' if difference < 0 else 'higher'} than the first, on {day}"


def _sentences(*parts: object) -> str:
    return " ".join(f"{text.rstrip('.')}." for part in parts if (text := visits.text_of(part)))


def _lab_lines(rows: Rows, moved: dict[str, dict] | None = None) -> Rows:
    lines = []
    for row in rows:
        change = (moved or {}).get(visits.text_of(row["test_name"]).casefold())
        since = _moved(change["difference"], change["unit"], change["first_date"]) if change else ""
        lines.append(line(row["test_name"], visits.result_text(row), day=row.get("lab_date"), flag=row.get("flag"), note=_sentences(since, row.get("notes"))))
    return lines


def _labs(context: Context) -> tuple[Rows, Rows, Rows]:
    newest = services.newest_of_each_test(context["labs"])
    shown = {row["id"] for row in newest}
    moved = {visits.text_of(change["name"]).casefold(): change for change in visits.changes_in(context["labs"], [])}
    flagged = [row for row in newest if is_source_flagged(row.get("flag"))]
    others = [row for row in newest if row not in flagged]
    earlier = [row for row in context["labs"] if row["id"] not in shown and is_source_flagged(row.get("flag"))]
    return _lab_lines(flagged, moved), _lab_lines(others, moved), _lab_lines(earlier)


def _exact(value: float, unit: object) -> str:
    return f"{value:,.12g} {visits.text_of(unit)}".strip()


def _short(value: float, unit: str) -> str:
    return f"{round(value, 0 if abs(value) >= 1000 else 1):,.12g} {unit}".strip()


def _reading_lines(rows: Rows) -> Rows:
    lines = []
    for summary in services.summaries_of(rows):
        unit = visits.text_of(summary["unit"])
        same = services.in_latest_unit([row for row in rows if row["metric_type"] == summary["metric_type"]])
        dated = [row for row in same if services.moment_of(row.get("timestamp"))]
        change = _moved(float(dated[0]["value"]) - float(dated[-1]["value"]), unit, dated[-1]["timestamp"]) if len(dated) > 1 else ""
        average = f"Average {_short(summary['average'], unit)}"
        spread = f"From {_short(summary['minimum'], '')} to {_short(summary['maximum'], '')}" if summary["count"] > 1 else ""
        lines.append(
            line(
                summary["metric_type"],
                _exact(summary["latest"], unit),
                day=summary["latest_timestamp"],
                note=_sentences(f"{average} {summary['extent']}", spread, change),
            )
        )
    return lines


def _gaps(context: Context) -> Rows:
    names = {
        "medications": "medicines",
        "allergies": "allergies",
        "labs": "lab results",
        "health_entries": "symptoms or notes",
        "wearables": "home readings",
        "appointments": "visits ahead",
    }
    empty = [name for table, name in names.items() if not context[table]]
    return [*([line("Nothing recorded", joined(*empty))] if empty else []), *_lab_gaps(context), *_medicine_gaps(context)]


def _lab_gaps(context: Context) -> Rows:
    newest = services.newest_of_each_test(context["labs"])
    tests = [row["test_name"] for row in newest if row.get("reference_low") is None and row.get("reference_high") is None]
    return [line("No range from the lab", joined(*tests))] if tests else []


def _medicine_gaps(context: Context) -> Rows:
    names = [row["name"] for row in context["medications"] if services.is_active(row) and not visits.text_of(row.get("dose"))]
    return [line("No dose", joined(*names))] if names else []


def _systems(context: Context) -> Counter:
    return Counter(row.get("body_system") or "No body system" for row in context["health_entries"])


def _everything(context: Context) -> Rows:
    taking = sum(map(services.is_active, context["medications"]))
    flagged, others, _ = _labs(context)
    overdue = sum(row["when"] == "overdue" for row in context["to_do"])
    kinds = len(services.summaries_of(context["wearables"]))
    most = [name for name, _ in _systems(context).most_common(2)]
    next_day = services.day_of(context["appointments"][0]["appointment_date"]) if context["appointments"] else None
    counts = [
        line("Medicines", f"{taking} taken now", note=count_of(len(context["allergies"]), "allergy", "allergies")),
        line("Lab results", count_of(len(flagged) + len(others), "test"), note=f"{len(flagged) or 'None'} flagged by the lab"),
        line("Home readings", count_of(len(context["wearables"]), "reading"), note=f"Of {count_of(kinds, 'kind')}"),
        line("Notes", count_of(len(context["health_entries"]), "note"), note=f"Most about {joined(*most)}" if most else ""),
        line("Visits ahead", count_of(len(context["appointments"]), "visit"), note=f"Next on {visits.day_text(next_day)}" if next_day else ""),
        line("To do", f"{len(context['to_do']) or 'Nothing'} open", note=f"{overdue} overdue" if overdue else ""),
    ]
    changes = [
        line(
            change["name"],
            f"{change['first']} to {change['latest']} {change['unit']}".strip(),
            day=change["latest_date"],
            flag=change["flag"],
            note=f"Over {count_of(change['count'], 'record')} since {visits.day_text(services.day_of(change['first_date']) or date.min)}",
        )
        for change in visits.changes_in(context["labs"], context["wearables"])[:MOST_CHANGES]
    ]
    return [*group("At a glance", counts), *group("Flagged by the lab", flagged), *group("What has changed", changes), *group(GAPS, _gaps(context))]


def _lab_results(context: Context) -> Rows:
    flagged, others, earlier = _labs(context)
    return [
        *group("Flagged by the lab", flagged),
        *group("Other newest results" if flagged else "Newest result of each test", others),
        *group("Flagged earlier", earlier),
        *group(GAPS, _lab_gaps(context)),
    ]


def _medicines(context: Context) -> Rows:
    groups = context["medicine_groups"]
    gaps = [*_medicine_gaps(context), line("Doses taken", "The records list each medicine, not each dose")]
    return [*groups, *group(GAPS, gaps)] if groups else []


def _activity(context: Context) -> Rows:
    return group("Newest reading of each kind", _reading_lines([row for row in context["wearables"] if row.get("metric_type") in ACTIVITY]))


def _weight(context: Context) -> Rows:
    rows = [row for row in context["wearables"] if row.get("metric_type") == "Weight"]
    dated = [(row, value) for _, row in reversed(visits.dated_rows(rows, "timestamp")) if (value := services.as_number(row.get("value"))) is not None]
    each = [line("", _exact(value, row.get("unit")), day=row["timestamp"]) for row, value in dated[:MOST_WEIGHTS]]
    return [*group("Newest weight", _reading_lines(rows)), *(group("Each reading, newest first", each) if len(each) > 1 else [])]


def _symptoms(context: Context) -> Rows:
    entries = context["health_entries"]
    systems = []
    for name, count in _systems(context).most_common():
        found = [services.as_number(row.get("severity")) for row in entries if (row.get("body_system") or "No body system") == name]
        worst = max((value for value in found if value is not None), default=None)
        systems.append(line(name, count_of(count, "note"), note=f"Highest severity recorded: {worst:.12g} of 10" if worst is not None else ""))
    notes = [
        line(row["title"], f"Severity {row['severity']} of 10" if row.get("severity") else "", day=row["entry_date"], note=row.get("note")) for row in entries
    ]
    return [*group("By body system", systems), *group("Newest first", notes)]


def _next_visit(context: Context) -> Rows:
    if not context["appointments"]:
        return []
    coming, *later = context["appointments"]
    [folder] = context["folder"]
    before = [row for row in context["to_do"] if row["when"] != "undated" and row["due_date"] <= coming["appointment_date"]]
    asked = [question["text"] for question in folder["questions"]]

    def lines(rows: Rows) -> Rows:
        return [line(row["title"], joined(row.get("provider"), row.get("location")), day=row["appointment_date"], note=row.get("notes")) for row in rows]

    return [
        *group("The next visit", lines([coming])),
        *group("Questions already in the folder", [line("", text) for text in asked]),
        *group("Questions you could ask", [line("", text) for text in folder["suggestions"]]),
        *group("To do before it", _to_do_lines(before)),
        *group("Later visits", lines(later)),
    ]


def _to_do_lines(rows: Rows) -> Rows:
    return [line(row["title"], row.get("reminder_type") or "", day=row.get("due_date"), note=row.get("notes")) for row in rows]


def _to_do(context: Context) -> Rows:
    headings = {"overdue": "Overdue", "ahead": "Coming up", "undated": "No date"}
    return [part for when, heading in headings.items() for part in group(heading, _to_do_lines([row for row in context["to_do"] if row["when"] == when]))]


REPORTS = {
    "Everything": (_everything, ("medications", "allergies", "labs", "health_entries", "appointments", "reminders", "wearables")),
    "Lab results": (_lab_results, ("labs",)),
    "Medicines": (_medicines, ("medications", "allergies")),
    "Activity and sleep": (_activity, ("wearables",)),
    "Weight": (_weight, ("wearables",)),
    "Symptoms": (_symptoms, ("health_entries",)),
    "Next visit": (_next_visit, ("appointments", "reminders", "labs", "health_entries", "medications")),
    "To do": (_to_do, ("reminders",)),
}


def report(person_id: int, focuses: list[Focus], date_range: tuple | None = None, db_path=db.DB_PATH) -> dict:
    context = collect_health_context(person_id, date_range, db_path=db_path)
    headings: dict[str, Rows] = {}
    for focus in dict.fromkeys(focuses):
        for found in REPORTS[focus][0](context):
            kept = headings.setdefault(found["heading"], [])
            kept.extend(item for item in found["lines"] if item not in kept)
    groups = [{"heading": heading, "lines": lines} for heading, lines in headings.items()]
    return {"groups": groups, "warning": URGENT_WARNING if has_urgent_words(context) else None}
