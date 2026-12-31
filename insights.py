from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from datetime import date, timedelta

import db
import services
from models import is_source_flagged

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


SECTIONS = ("medications", "allergies", "labs", "health_entries", "appointments", "reminders", "wearables")


def collect_health_context(
    person_id: int,
    date_range: tuple | None,
    include: Collection[str] = SECTIONS,
    db_path=db.DB_PATH,
) -> dict:
    start_date, end_date = date_range or (None, None)
    context = {"person": services.get_person(person_id, db_path=db_path), "date_range": date_range}
    if "medications" in include:
        context["medications"] = services.list_items("medications", person_id, order_by="name", descending=False, db_path=db_path)
    if "allergies" in include:
        context["allergies"] = services.list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path)
    if "labs" in include:
        context["labs"] = services.filter_labs(person_id, start_date, end_date, db_path=db_path)
    if "health_entries" in include:
        context["health_entries"] = services.filter_health_entries(person_id, start_date, end_date, db_path=db_path)
    if "appointments" in include:
        context["appointments"] = services.upcoming_appointments(person_id, db_path=db_path)
    if "reminders" in include:
        context["reminders"] = services.list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path)
    if "wearables" in include:
        filters = {}
        if start_date:
            filters["timestamp__gte"] = start_date
        if end_date:
            filters["timestamp__lte"] = end_date
        context["wearables"] = services.list_items("wearable_records", person_id, filters, "timestamp", True, db_path=db_path)
    return context


def detect_possible_urgent_flags(context: dict) -> list[str]:
    text_parts = []
    for collection_name in ["health_entries", "labs", "appointments", "reminders"]:
        for row in context.get(collection_name, []):
            text_parts.extend(str(value).lower() for value in row.values() if value is not None)
    haystack = " ".join(text_parts)
    return [term for term in RED_FLAG_TERMS if term in haystack]


def _amount(number: float, row: dict) -> str:
    return f"{round(number, 2):.12g} {row.get('unit') or ''}".strip()


def _of(context: dict, metric_type: str) -> tuple[list[dict], list[dict]]:
    rows = [row for row in context.get("wearables", []) if row.get("metric_type") == metric_type]
    return services.in_latest_unit(rows), rows


def _average_metric(context: dict, metric_type: str) -> str | None:
    used, rows = _of(context, metric_type)
    return f"{_amount(sum(float(row['value']) for row in used) / len(used), used[0])} {services.over_readings(used, rows)}" if used else None


def _weight_change(context: dict) -> str | None:
    used, rows = _of(context, "Weight")
    dated = [(moment[0], row) for row in used if (moment := services.moment_of(row.get("timestamp")))]
    if len(dated) < 2:
        return None
    (last_day, last), (first_day, first) = dated[0], dated[-1]
    return f"{_amount(float(last['value']) - float(first['value']), last)} from {first_day} to {last_day}, {services.over_readings(used, rows)}"


def _trends(context: dict, body_counts: Counter, abnormal_count: int) -> list[str]:
    avg_steps = _average_metric(context, "Steps")
    avg_sleep = _average_metric(context, "Sleep")
    weight_delta = _weight_change(context)
    trends = []
    if body_counts:
        system, count = body_counts.most_common(1)[0]
        trends.append(f"The most frequently recorded body system is {system} ({count} entries).")
    if avg_steps is not None:
        trends.append(f"Average recorded steps: {avg_steps}.")
    if avg_sleep is not None:
        trends.append(f"Average recorded sleep: {avg_sleep}.")
    if weight_delta is not None:
        trends.append(f"Weight changed by {weight_delta}.")
    if abnormal_count:
        trends.append(f"{abnormal_count} lab result(s) are marked high, low, abnormal, or critical.")
    return trends


def generate_rule_based_insights(context: dict, focus_area: str | None = None) -> str:
    medications = context.get("medications", [])
    reminders = context.get("reminders", [])
    labs = context.get("labs", [])
    entries = context.get("health_entries", [])
    appointments = context.get("appointments", [])

    active_med_count = len([m for m in medications if services.is_active(m)])
    today = date.today().isoformat()
    overdue = [r for r in reminders if r.get("due_date", "") < today and r.get("status") not in {"Completed", "Dismissed"}]
    abnormal = [lab for lab in labs if is_source_flagged(lab.get("flag"))]
    missing_ranges = [lab for lab in labs if lab.get("reference_low") is None or lab.get("reference_high") is None]
    body_counts = Counter(e.get("body_system") or "Unspecified" for e in entries)
    recent_cutoff = (date.today() - timedelta(days=30)).isoformat()
    recent_symptoms = [e for e in entries if e.get("entry_date", "") >= recent_cutoff]
    red_flags = detect_possible_urgent_flags(context)

    names = {"health_entries": "health timeline"}
    missing_data = [names.get(section, section) for section in SECTIONS if not context.get(section)]

    trends = _trends(context, body_counts, len(abnormal))
    followups = []
    followups += [f"Review overdue reminder: {r['title']} due {r['due_date']}." for r in overdue]
    followups += [f"Prepare for appointment: {a['title']} on {a['appointment_date']}." for a in appointments[:5]]
    if missing_ranges:
        followups.append(f"Add reference ranges for {len(missing_ranges)} lab result(s) where available.")

    questions = []
    if abnormal:
        questions.append("Which abnormal lab results need follow-up, repeat testing, or monitoring?")
    if active_med_count:
        questions.append("Are all active medications, doses, and frequencies still current?")
    if recent_symptoms:
        questions.append("Do recent symptoms suggest anything that should be tracked more closely before the next visit?")
    if not questions:
        questions.append("What health information would be most useful to track before the next appointment?")

    safety_notes = [DISCLAIMER]
    if red_flags:
        safety_notes.insert(0, URGENT_WARNING)

    sections = {
        "1. Overall Summary": [
            f"Focus area: {focus_area or 'General overview'}.",
            f"Active medications: {active_med_count}.",
            f"Overdue reminders: {len(overdue)}.",
            f"Upcoming appointments: {len(appointments)}.",
        ],
        "2. Notable Trends": trends or ["No strong trends were detected from the selected records."],
        "3. Possible Areas for Improvement": [
            "Keep medication status and dates current.",
            "Add notes to symptom entries when context may help a provider.",
            "Record units and reference ranges for lab results when available.",
        ],
        "4. Suggested Questions for Doctor": questions,
        "5. Data Gaps": [f"Missing or sparse areas: {', '.join(missing_data)}."] if missing_data else ["Selected data areas have at least one record."],
        "6. Follow-Up Items": followups or ["No overdue reminders or immediate follow-up items were detected."],
        "7. Safety Notes": safety_notes,
    }

    lines = ["# Health Insights Report", ""]
    for heading, items in sections.items():
        lines.extend([f"## {heading}", *[f"- {item}" for item in items], ""])
    return "\n".join(lines).strip()
