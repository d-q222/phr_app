from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import ai_config
import services
from ai_safety import (
    EMERGENCY_NOTICE,
    JUDGEMENT_NOTICE,
    KINDS,
    Checked,
    Gate,
    Record,
    asks_for_judgement,
    needs_emergency_notice,
    normalize,
)
from models import LAB_FLAGS, is_source_flagged

PRIVACY_NOTICE = "Answers come from a model running on this computer. Your records and questions are not sent anywhere."
EXAMPLE_QUESTIONS = [
    "Summarize my recent labs.",
    "What medications am I currently taking?",
    "What should I ask my doctor?",
    "Are any reminders overdue?",
    "Make a provider visit summary.",
    "How have my lab results changed?",
    "What changed recently in this profile?",
]
RULES = """You answer a question about one person's own health records, using only the records listed.
Write 1 to 8 short, friendly sentences, one per line. A strict program compares every sentence with the records and deletes any that says something else, so:
- Name the record in every sentence. Never write only "it" or "this result".
- Copy names, values, units, dates, flags, doses and statuses exactly as listed.
- Give a lab result with its value and date, and with its flag in these words: flagged High.
- Give a medication with its dose, frequency and status.
- Say only what is recorded. No explanations, causes, opinions, reassurance, predictions, advice or general medical knowledge.
- You may compare two results of one test: LDL was 106 mg/dL on DATE, down from 118 mg/dL on DATE.
- You may quote a whole note: The note for NAME says "...".
- You may suggest a question: Ask your doctor whether the NAME result should be repeated.
- If nothing is recorded about the question, write: There are no records of X. For a kind of record write: There are no overdue reminders recorded. Then give the closest records.
"""
KIND_LABELS = {"lab": "lab result", "entry": "health entry", "reading": "home reading"}
TABLES = {
    "lab": "lab_results",
    "medication": "medications",
    "allergy": "allergies",
    "entry": "health_entries",
    "appointment": "appointments",
    "reminder": "reminders",
    "condition": "conditions",
}
PLURALS = {
    "lab": "lab results",
    "medication": "medications",
    "allergy": "allergies",
    "entry": "health entries",
    "appointment": "appointments",
    "reminder": "reminders",
    "reading": "home readings",
    "condition": "tracked conditions",
}
MOST_LISTED = {"lab": 24, "medication": 20, "allergy": 20, "entry": 12, "appointment": 10, "reminder": 12, "reading": 24, "condition": 12}
MOST_NOTE_CHARS = 200
MOST_SOURCES_SHOWN = 8
ASKED_ABOUT = {
    "lab": r"labs?|results?|tests?|blood ?work|panels?|levels?",
    "medication": r"medications?|medicines?|meds?|drugs?|pills?|prescriptions?|dos(?:e|es|age)|taking",
    "allergy": r"allerg\w+|react\w*",
    "entry": r"symptoms?|feel\w*|pain|timeline|entr(?:y|ies)|logged",
    "appointment": r"appointments?|visits?|see (?:my|the)|when",
    "reminder": r"reminders?|overdue|due|forg\w+",
    "reading": r"readings?|steps?|sleep|weight|heart|pressure|wearables?|glucose",
    "condition": r"conditions?|diagnos\w+|have",
}


@dataclass(frozen=True)
class Source:
    table: str
    id: int
    label: str


@dataclass(frozen=True)
class Answer:
    text: str
    written_by: str
    left_out: int = 0
    sources: tuple[Source, ...] = ()
    problem: str | None = None


def _facts(**values: object) -> tuple[tuple[str, str], ...]:
    return tuple((kind, str(value)) for kind, value in values.items() if value not in (None, ""))


def _amounts(number: object, unit: str | None) -> list[tuple[str, str]]:
    figures = [f"{number:g}", f"{number:,g}"] if isinstance(number, (int, float)) else [str(number)]
    forms = [form for figure in figures for form in (figure, *((f"{figure} {unit}", f"{figure}{unit}") if unit else ()))]
    return [("value", form) for form in dict.fromkeys(forms)]


def _lab_records(rows: Iterable[dict]) -> Iterable[Record]:
    seen: set[str] = set()
    for row in rows:
        marks = frozenset() if row["test_name"] in seen else frozenset({"latest"})
        seen.add(row["test_name"])
        flag = str(row.get("flag") or "")
        facts = _amounts(row["result_value"], row.get("unit")) if row.get("result_value") else []
        if flag in LAB_FLAGS and flag != "Unknown":
            facts.append(("flag", flag))
        warning = f"the source flagged it {flag}" if is_source_flagged(flag) else ""
        yield Record(
            f"lab{row['id']}", "lab", row["test_name"], tuple(facts), row.get("lab_date") or "", marks, row.get("notes") or "", row.get("numeric_value"), warning
        )


def _medication_records(rows: Iterable[dict]) -> Iterable[Record]:
    for row in rows:
        is_active = services.is_active(row)
        status = row.get("status") or "Unknown"
        dates = {"started": row.get("start_date"), "ended": row.get("end_date")}
        facts = _facts(dose=row.get("dose"), frequency=row.get("frequency"), status=status, reason=row.get("reason"), **dates)
        marks = frozenset({"active"}) if is_active else frozenset()
        yield Record(f"medication{row['id']}", "medication", row["name"], facts, "", marks, row.get("notes") or "", None, "" if is_active else f"recorded as {status}")


def _dated_records(kind: str, rows: Iterable[dict], day: str) -> Iterable[Record]:
    today = date.today().isoformat()
    found_next = False
    for row in rows:
        when, status = row.get(day) or "", row.get("status") or ""
        is_open = status not in {"Completed", "Dismissed", "Canceled", "Missed"}
        marks = {"upcoming" if when >= today else "overdue"} if is_open and when else set()
        if kind == "appointment":
            marks.discard("overdue")
            if marks and not found_next:
                marks.add("next")
                found_next = True
        facts = _facts(provider=row.get("provider"), location=row.get("location"), type=row.get("reminder_type"), status=None if status in {"Upcoming", "Overdue"} else status)
        warning = "" if is_open else f"recorded as {status}"
        yield Record(f"{kind}{row['id']}", kind, row["title"], facts, when, frozenset(marks), row.get("notes") or "", None, warning)


def _blood_pressures(rows: Sequence[dict]) -> Iterable[Record]:
    pairs: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in rows:
        side = next((side for side in ("systolic", "diastolic") if side in row["metric_type"].lower()), None)
        if side and "pressure" in row["metric_type"].lower():
            pairs[row["timestamp"]].setdefault(side, row)
    whole = [(when, pair) for when, pair in sorted(pairs.items(), reverse=True) if len(pair) == 2]
    for index, (when, pair) in enumerate(whole):
        systolic, diastolic = pair["systolic"], pair["diastolic"]
        facts = _amounts(f"{systolic['value']:g}/{diastolic['value']:g}", systolic.get("unit"))
        yield Record(f"pressure{systolic['id']}", "reading", "Blood pressure", tuple(facts), when[:10], frozenset() if index else frozenset({"latest"}))


def _reading_records(rows: Sequence[dict]) -> Iterable[Record]:
    yield from _blood_pressures(rows)
    by_metric: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if isinstance(row.get("value"), (int, float)):
            by_metric[row["metric_type"]].append(row)
    for metric, found in by_metric.items():
        for index, row in enumerate(found):
            facts = tuple(_amounts(row["value"], row.get("unit")))
            yield Record(f"reading{row['id']}", "reading", metric, facts, row["timestamp"][:10], frozenset() if index else frozenset({"latest"}), "", row["value"])
        if len({row.get("unit") for row in found}) == 1:
            average = round(sum(row["value"] for row in found) / len(found), 2)
            yield Record(f"average{found[0]['id']}", "reading", f"Average {metric}", tuple(_amounts(average, found[0].get("unit"))), "", frozenset(), "", average)


def records_of(person_id: int, db_path: Path | str | None = None) -> list[Record]:
    def rows(table: str, order_by: str, descending: bool) -> list[dict]:
        return services.list_items(table, person_id, order_by=order_by, descending=descending, db_path=db_path)

    entries = rows("health_entries", "entry_date", True)
    return [
        *_lab_records(rows("lab_results", "lab_date", True)),
        *_medication_records(rows("medications", "name", False)),
        *(Record(f"allergy{r['id']}", "allergy", r["allergen"], _facts(reaction=r.get("reaction"), severity=r.get("severity")), "", frozenset(), r.get("notes") or "") for r in rows("allergies", "allergen", False)),
        *(
            Record(f"entry{r['id']}", "entry", r["title"], _facts(severity=r.get("severity"), part=r.get("body_part")), r.get("entry_date") or "", frozenset({"latest"}) if r is entries[0] else frozenset(), r.get("note") or "")
            for r in entries
        ),
        *_dated_records("appointment", rows("appointments", "appointment_date", False), "appointment_date"),
        *_dated_records("reminder", rows("reminders", "due_date", False), "due_date"),
        *_reading_records(rows("wearable_records", "timestamp", True)),
        *(Record(f"condition{r['id']}", "condition", r["condition_name"], _facts(source=r.get("source")), r.get("noted_date") or "", frozenset(), r.get("notes") or "") for r in services.tracked_conditions(person_id, db_path=db_path)),
    ]


def _shown_facts(record: Record) -> dict[str, str]:
    facts: dict[str, str] = {}
    for kind, value in record.facts:
        facts[kind] = max(facts.get(kind, ""), value, key=lambda form: (" " in form, len(form)))
    return facts


def describe(record: Record) -> str:
    parts = [f"{KIND_LABELS.get(record.kind, record.kind)}: {record.name}", *(f"{kind} {value}" for kind, value in _shown_facts(record).items())]
    parts += [f"date {record.day}"] if record.day else []
    parts += sorted(record.marks)
    parts += [f'note "{record.note}"'] if 0 < len(record.note) <= MOST_NOTE_CHARS else []
    return "- " + " | ".join(parts)


def _listed(records: Sequence[Record]) -> list[Record]:
    taken: Counter[str] = Counter()
    listed = []
    for record in sorted(records, key=lambda r: not r.marks):
        taken[record.kind] += 1
        if taken[record.kind] <= MOST_LISTED[record.kind]:
            listed.append(record)
    return sorted(listed, key=records.index)


def _statement(record: Record) -> str:
    facts = _shown_facts(record)
    match record.kind:
        case "lab":
            flag = f", flagged {facts['flag']}" if "flag" in facts else ""
            value = f"was {facts['value']}" if "value" in facts else "is recorded"
            return f"{record.name} {value} on {record.day}{flag}."
        case "medication":
            details = " ".join(facts[kind] for kind in ("dose", "frequency") if facts.get(kind, "Unknown") != "Unknown")
            return f"{record.name}{f' {details}' if details else ''} is recorded with the status {facts['status']}."
        case "allergy":
            reaction = f", with the reaction {facts['reaction']}" if "reaction" in facts else ""
            return f"{record.name} is recorded as an allergy{reaction}."
        case "reading":
            return f"{record.name} was {facts['value']}{f' on {record.day}' if record.day else ''}."
        case "appointment":
            return f"The {record.name} appointment is dated {record.day}{f' with {facts["provider"]}' if 'provider' in facts else ''}."
        case "reminder":
            overdue = " and is overdue" if "overdue" in record.marks else ""
            return f"The reminder {record.name} is due on {record.day}{overdue}." if record.day else f"The reminder {record.name} is recorded."
        case _:
            return f"{record.name} is recorded{f' on {record.day}' if record.day else ''}."


def _wanted(records: Sequence[Record], question: str) -> list[Record]:
    asked = normalize(question).lower()
    words = {word for word in re.findall(r"[a-z0-9]+", asked) if len(word) > 3}
    named = [r for r in records if words & set(re.findall(r"[a-z0-9]+", r.name.lower())) - {"average", "blood", "with", "after"}]
    kinds = [kind for kind in KINDS if re.search(rf"\b(?:{ASKED_ABOUT[kind]})\b", asked)]
    if named:
        return named
    chosen = [r for r in records if r.kind in kinds]
    if "overdue" in asked:
        chosen = [r for r in chosen if "overdue" in r.marks]
    current = [r for r in chosen if r.marks or r.kind in {"allergy", "condition"}]
    overview = [r for r in records if r.marks & {"active", "next", "overdue"} or r.warning.startswith("the source") and "latest" in r.marks]
    return current or chosen or overview or list(records)


def _from_records(gate: Gate) -> list[Checked]:
    found = []
    for record in _wanted(gate.records, gate.question)[:MOST_SOURCES_SHOWN]:
        found.extend(gate.review(_statement(record)).kept)
    return found


def _coverage(gate: Gate, used: set[str]) -> str:
    parts = []
    for kind, plural in PLURALS.items():
        own = [record.id for record in gate.of(kind)]
        shown = len(used & set(own))
        if kind != "reading" and 0 < shown < len(own):
            parts.append(f"{shown} of {len(own)} {plural}")
    return f"_This answer uses {', '.join(parts)}._" if parts else ""


def _source(record: Record) -> Source | None:
    table = TABLES.get(record.kind)
    if table is None:
        return None
    return Source(table, int(record.id.removeprefix(record.kind)), f"{record.name}, {record.day}" if record.day else record.name)


def check_reply(gate: Gate, reply: str | None, problem: str | None = None) -> Answer:
    review = gate.review(reply or "")
    kept = list(review.kept) or _from_records(gate)
    used = {record_id for checked in kept for record_id in checked.ids}
    notices = [EMERGENCY_NOTICE] if needs_emergency_notice(gate.question) else []
    notices += [JUDGEMENT_NOTICE] if asks_for_judgement(gate.question) else []
    body = "\n".join(f"- {checked.text}" for checked in kept) if len(kept) > 1 else "".join(checked.text for checked in kept)
    text = "\n\n".join(part for part in (*notices, body or "Nothing in these records matches this question.", _coverage(gate, used)) if part)
    sources = [source for record in gate.records if record.id in used and (source := _source(record))]
    return Answer(text, "model" if review.kept else "app", len(review.refused), tuple(sources), problem)


def gate_for(person: dict, question: str, records: Sequence[Record]) -> Gate:
    name = str(person.get("name") or "")
    return Gate(records, tuple(dict.fromkeys([name, *name.split()[:1]])) if name else (), question)


def ask(person: dict, question: str, records: Sequence[Record], history: Sequence[dict] = ()) -> Answer:
    if not records:
        return Answer("No health records match this yet. Add some, then ask again.", "app")
    listed = "\n".join(map(describe, _listed(records)))
    earlier = [{"role": turn["role"], "content": turn["content"]} for turn in history[-4:]]
    messages = [{"role": "system", "content": RULES}, *earlier, {"role": "user", "content": f"Records:\n{listed}\n\nQuestion: {question}"}]
    try:
        reply, problem = ai_config.complete(messages), None
    except ai_config.AIUnavailable as error:
        reply, problem = None, str(error)
    return check_reply(gate_for(person, question, records), reply, problem)


def report(person: dict, focus: str, records: Sequence[Record]) -> Answer:
    return ask(person, f"Write a short report on these records. Focus: {focus}.", records)
