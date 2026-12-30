from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

import db
import services
from models import is_source_flagged

DISCLAIMER = (
    "This report is for organization and education only. It is not a diagnosis or medical advice. "
    "Please discuss important findings, symptoms, medication questions, or abnormal results with a qualified healthcare professional."
)

URGENT_WARNING = (
    "Some symptoms may require urgent medical attention. If these symptoms are current, severe, or worsening, "
    "seek emergency care or call emergency services."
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

def collect_health_context(  # noqa: PLR0913
    person_id: int,
    date_range: tuple | None,
    include_medications: bool = True,
    include_allergies: bool = True,
    include_labs: bool = True,
    include_health_entries: bool = True,
    include_appointments: bool = True,
    include_reminders: bool = True,
    include_wearables: bool = True,
    db_path=db.DB_PATH,
) -> dict:
    start_date, end_date = date_range if date_range else (None, None)
    context = {"person": services.get_person(person_id, db_path=db_path), "date_range": date_range}
    if include_medications:
        context["medications"] = services.list_items("medications", person_id, order_by="name", descending=False, db_path=db_path)
    if include_allergies:
        context["allergies"] = services.list_items("allergies", person_id, order_by="allergen", descending=False, db_path=db_path)
    if include_labs:
        context["labs"] = services.filter_labs(person_id, start_date, end_date, db_path=db_path)
    if include_health_entries:
        context["health_entries"] = services.filter_health_entries(person_id, start_date, end_date, db_path=db_path)
    if include_appointments:
        context["appointments"] = services.upcoming_appointments(person_id, db_path=db_path)
    if include_reminders:
        context["reminders"] = services.list_items("reminders", person_id, order_by="due_date", descending=False, db_path=db_path)
    if include_wearables:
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


def _average_metric(context: dict, metric_type: str) -> float | None:
    values = [_safe_float(row.get("value")) for row in context.get("wearables", []) if row.get("metric_type") == metric_type]
    values = [value for value in values if value is not None]
    return round(sum(values) / len(values), 2) if values else None


def _weight_change(context: dict) -> float | None:
    weights = [row for row in context.get("wearables", []) if row.get("metric_type") == "Weight" and _safe_float(row.get("value")) is not None]
    if len(weights) < 2:
        return None
    weights = sorted(weights, key=lambda row: row.get("timestamp") or "")
    return round(_safe_float(weights[-1].get("value")) - _safe_float(weights[0].get("value")), 2)


def _safe_float(value: object) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def generate_rule_based_insights(context: dict, focus_area: str | None = None) -> str:  # noqa: C901
    medications = context.get("medications", [])
    reminders = context.get("reminders", [])
    labs = context.get("labs", [])
    entries = context.get("health_entries", [])
    appointments = context.get("appointments", [])
    wearables = context.get("wearables", [])

    active_med_count = len([m for m in medications if services.is_active(m)])
    today = date.today().isoformat()
    overdue = [r for r in reminders if r.get("due_date", "") < today and r.get("status") not in {"Completed", "Dismissed"}]
    abnormal = [lab for lab in labs if is_source_flagged(lab.get("flag"))]
    missing_ranges = [lab for lab in labs if lab.get("reference_low") is None or lab.get("reference_high") is None]
    body_counts = Counter(e.get("body_system") or "Unspecified" for e in entries)
    recent_cutoff = (date.today() - timedelta(days=30)).isoformat()
    recent_symptoms = [e for e in entries if e.get("entry_date", "") >= recent_cutoff]
    avg_steps = _average_metric(context, "Steps")
    avg_sleep = _average_metric(context, "Sleep")
    weight_delta = _weight_change(context)
    red_flags = detect_possible_urgent_flags(context)

    missing_data = []
    for label, rows in [
        ("medications", medications),
        ("allergies", context.get("allergies", [])),
        ("labs", labs),
        ("health timeline", entries),
        ("appointments", appointments),
        ("reminders", reminders),
        ("wearables", wearables),
    ]:
        if not rows:
            missing_data.append(label)

    trends = []
    if body_counts:
        system, count = body_counts.most_common(1)[0]
        trends.append(f"The most frequently recorded body system is {system} ({count} entries).")
    if avg_steps is not None:
        trends.append(f"Average recorded steps: {avg_steps}.")
    if avg_sleep is not None:
        trends.append(f"Average recorded sleep: {avg_sleep}.")
    if weight_delta is not None:
        trends.append(f"Weight changed by {weight_delta} over the selected records.")
    if abnormal:
        trends.append(f"{len(abnormal)} lab result(s) are marked high, low, abnormal, or critical.")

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
