from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import ai_config
import services
from ai_notices import EMERGENCY_NOTICE, JUDGEMENT_NOTICE, asks_for_judgement, needs_emergency_notice
from ai_safety import KINDS, Checked, Gate, Record, normalize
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
Write 1 to 8 short sentences, one per line. A strict program compares every sentence with the records and deletes any it cannot check, so use only sentences like these, with real names and values copied exactly:
- Zinc was 61 ug/dL on 2019-02-03, flagged Low.
- Zinc was 61 ug/dL on 2019-02-03, down from 74 ug/dL on 2018-10-12.
- You are currently taking Metformin 500 mg twice daily.
- Atorvastatin has a dose of 20 mg and status Stopped.
- Penicillin is recorded as an allergy, with the reaction hives.
- The appointment "Follow-up visit" is on 2019-04-01 with Dr. Lee.
- The reminder "Book eye exam" is overdue.
- The note for Zinc says "...the whole note...".
- There are no overdue reminders recorded.
- Ask your doctor whether the Zinc result should be repeated.
Every sentence names its record. No explanations, causes, opinions, reassurance, predictions, advice or general medical knowledge. Leave out anything that is not recorded.
"""
KIND_LABELS = {"lab": "lab result", "entry": "health entry", "reading": "home reading"}
CLOSED = {"completed", "dismissed", "canceled", "missed"}
TABLES = {
    "lab": "lab_results",
    "medication": "medications",
    "allergy": "allergies",
    "entry": "health_entries",
    "appointment": "appointments",
    "reminder": "reminders",
    "condition": "conditions",
    "reading": "wearable_records",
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
    "entry": r"symptoms?|feel\w*|timeline|entr(?:y|ies)|logged",
    "appointment": r"appointments?|visits?",
    "reminder": r"reminders?|overdue|due|forg\w+",
    "reading": r"readings?|wearables?",
    "condition": r"conditions?|diagnos\w+",
}
ANY_KIND = "|".join(ASKED_ABOUT.values())
STATES = {"overdue": r"overdue|late|missed", "upcoming": r"upcoming|coming up|scheduled", "next": r"next"}
PAST = r"stop\w*|past|previous\w*|ended|old|used to|no longer"
NOT_NAMES = frozenset(
    [
        "the",
        "and",
        "for",
        "with",
        "after",
        "before",
        "from",
        "about",
        "any",
        "all",
        "are",
        "was",
        "were",
        "did",
        "does",
        "have",
        "has",
        "had",
        "what",
        "when",
        "which",
        "who",
        "how",
        "why",
        "can",
        "could",
        "should",
        "would",
        "you",
        "your",
        "his",
        "her",
        "our",
        "its",
        "not",
        "now",
        "tell",
        "show",
        "list",
        "summarize",
        "summary",
        "recent",
        "latest",
        "last",
        "current",
        "currently",
        "make",
        "give",
        "changed",
        "change",
        "profile",
        "provider",
        "doctor",
        "health",
        "record",
        "records",
        "report",
        "write",
        "short",
        "focus",
        "general",
        "overview",
        "these",
        "this",
        "that",
        "there",
        "average",
        "blood",
        "start",
        "stop",
        "take",
        "high",
        "low",
        "normal",
        "test",
        "level",
        "visit",
        "appointment",
        "schedule",
        "check",
        "repeat",
        "review",
        "annual",
    ]
)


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
    figures = [f"{number:.12g}", f"{number:,.12g}"] if isinstance(number, (int, float)) else [str(number)]
    forms = [form for figure in figures for form in (figure, *((f"{figure} {unit}", f"{figure}{unit}") if unit else ()))]
    return [("value", form) for form in dict.fromkeys(forms)]


def _day(written: object) -> tuple[str, tuple[tuple[str, str], ...]]:
    text = str(written or "")
    try:
        return date.fromisoformat(text[:10]).isoformat(), ()
    except ValueError:
        return "", _facts(date=text)


def _newest(rows: Sequence[dict], name: str, day: str) -> dict[str, str]:
    newest: dict[str, str] = {}
    for row in rows:
        key = normalize(str(row[name])).lower()
        newest[key] = max(newest.get(key, ""), _day(row.get(day))[0])
    return newest


def _lab_records(rows: Sequence[dict]) -> Iterable[Record]:
    newest = _newest(rows, "test_name", "lab_date")
    for row in rows:
        day, undated = _day(row.get("lab_date"))
        flag = str(row.get("flag") or "")
        facts = _amounts(row["result_value"], row.get("unit")) if row.get("result_value") else []
        if flag in LAB_FLAGS and flag != "Unknown":
            facts.append(("flag", flag))
        is_latest = bool(day) and day == newest[normalize(row["test_name"]).lower()]
        yield Record(
            f"lab{row['id']}",
            "lab",
            row["test_name"],
            (*facts, *undated),
            day,
            frozenset({"latest"} if is_latest else ()),
            row.get("notes") or "",
            row.get("numeric_value"),
            f"the source flagged it {flag}" if is_source_flagged(flag) else "",
            str(row.get("unit") or "").lower(),
        )


def _medication_records(rows: Iterable[dict]) -> Iterable[Record]:
    today = date.today().isoformat()
    for row in rows:
        status = row.get("status") or "Unknown"
        dates = {"started": row.get("start_date"), "ended": row.get("end_date")}
        warning = "" if services.is_active(row) else f"recorded as {status}"
        if not warning and dates["ended"] and str(dates["ended"]) < today:
            warning = f"its end date was {dates['ended']}"
        if not warning and dates["started"] and str(dates["started"]) > today:
            warning = f"its start date is {dates['started']}"
        facts = _facts(dose=row.get("dose"), frequency=row.get("frequency"), status=status, reason=row.get("reason"), **dates)
        marks = frozenset() if warning else frozenset({"active"})
        yield Record(f"medication{row['id']}", "medication", row["name"], facts, "", marks, row.get("notes") or "", None, warning)


def _dated_records(kind: str, rows: Iterable[dict], column: str) -> Iterable[Record]:
    today = date.today().isoformat()
    found_next = False
    for row in rows:
        day, undated = _day(row.get(column))
        status = str(row.get("status") or "")
        is_open = status.lower() not in CLOSED
        marks = {"upcoming" if day >= today else "overdue"} if is_open and day else set()
        if kind == "appointment":
            marks.discard("overdue")
            if marks and not found_next:
                marks.add("next")
                found_next = True
        shown_status = None if status in {"Upcoming", "Overdue"} else status
        facts = _facts(provider=row.get("provider"), location=row.get("location"), type=row.get("reminder_type"), status=shown_status)
        warning = "" if is_open else f"recorded as {status}"
        if kind == "appointment" and is_open and day and day < today:
            warning = "its date has passed and it is not marked as done"
        yield Record(f"{kind}{row['id']}", kind, row["title"], (*facts, *undated), day, frozenset(marks), row.get("notes") or "", None, warning)


def _reading(record_id: str, name: str, value: object, unit: str | None, day: str, newest: str) -> Record:
    number = value if isinstance(value, (int, float)) else None
    is_latest = bool(day) and day == newest
    return Record(
        record_id, "reading", name, tuple(_amounts(value, unit)), day, frozenset({"latest"} if is_latest else ()), "", number, "", str(unit or "").lower()
    )


def _blood_pressures(rows: Sequence[dict]) -> Iterable[Record]:
    pairs: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in rows:
        side = next((side for side in ("systolic", "diastolic") if side in row["metric_type"].lower()), None)
        if side and "pressure" in row["metric_type"].lower() and isinstance(row.get("value"), (int, float)):
            pairs[row["timestamp"]].setdefault(side, row)
    whole = {when: pair for when, pair in pairs.items() if len(pair) == 2}
    newest = max((_day(when)[0] for when in whole), default="")
    for when, pair in sorted(whole.items(), reverse=True):
        systolic, diastolic = pair["systolic"], pair["diastolic"]
        value = f"{systolic['value']:.12g}/{diastolic['value']:.12g}"
        yield _reading(f"pressure{systolic['id']}", "Blood pressure", value, systolic.get("unit"), _day(when)[0], newest)


def _reading_records(rows: Sequence[dict]) -> Iterable[Record]:
    yield from _blood_pressures(rows)
    newest = _newest(rows, "metric_type", "timestamp")
    by_metric: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("value") not in (None, ""):
            by_metric[row["metric_type"]].append(row)
    for metric, found in by_metric.items():
        for row in found:
            yield _reading(f"reading{row['id']}", metric, row["value"], row.get("unit"), _day(row["timestamp"])[0], newest[normalize(metric).lower()])
        values = [row["value"] for row in found if isinstance(row["value"], (int, float))]
        if len({row.get("unit") for row in found}) == 1 and len(values) == len(found):
            yield _reading(f"average{found[0]['id']}", f"Average {metric}", round(sum(values) / len(values), 2), found[0].get("unit"), "", "")


def records_of(person_id: int, db_path: Path | str | None = None) -> list[Record]:
    def rows(table: str, order_by: str, descending: bool) -> list[dict]:
        return services.list_items(table, person_id, order_by=order_by, descending=descending, db_path=db_path)

    entries = rows("health_entries", "entry_date", True)
    return [
        *_lab_records(rows("lab_results", "lab_date", True)),
        *_medication_records(rows("medications", "name", False)),
        *(
            Record(
                f"allergy{r['id']}",
                "allergy",
                r["allergen"],
                _facts(reaction=r.get("reaction"), severity=r.get("severity")),
                "",
                frozenset(),
                r.get("notes") or "",
            )
            for r in rows("allergies", "allergen", False)
        ),
        *(
            Record(
                f"entry{r['id']}",
                "entry",
                r["title"],
                _facts(severity=r.get("severity"), part=r.get("body_part")),
                r.get("entry_date") or "",
                frozenset(),
                r.get("note") or "",
            )
            for r in entries
        ),
        *_dated_records("appointment", rows("appointments", "appointment_date", False), "appointment_date"),
        *_dated_records("reminder", rows("reminders", "due_date", False), "due_date"),
        *_reading_records(rows("wearable_records", "timestamp", True)),
        *(
            Record(
                f"condition{r['id']}",
                "condition",
                r["condition_name"],
                _facts(source=r.get("source")),
                r.get("noted_date") or "",
                frozenset(),
                r.get("notes") or "",
            )
            for r in services.tracked_conditions(person_id, db_path=db_path)
        ),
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
    label = KIND_LABELS.get(record.kind, record.kind).capitalize()
    facts = _shown_facts(record) | ({"date": record.day} if record.day else {}) | ({"overdue": "yes"} if "overdue" in record.marks else {})
    details = "; ".join(f"{kind}: {_line(value)}" for kind, value in facts.items())
    return f"{label}: {_line(record.name)}{f' ({details})' if details else ''}"


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MOST_NOTE_CHARS else f"{text[:MOST_NOTE_CHARS]}..."


def _wanted(records: Sequence[Record], question: str) -> tuple[list[Record], str]:
    asked = normalize(question).lower()
    kinds = [kind for kind in KINDS if re.search(rf"\b(?:{ASKED_ABOUT[kind]})\b", asked)]
    words = {word for word in re.findall(r"[a-z0-9]+", re.sub(rf"\b(?:{ANY_KIND})\b", " ", asked)) if len(word) > 2} - NOT_NAMES
    pool = [record for record in records if record.kind in kinds] if kinds else list(records)
    named = [record for record in pool if words & set(re.findall(r"[a-z0-9]+", record.name.lower()))]
    if named:
        return named, ""
    states = [state for state, pattern in STATES.items() if re.search(rf"\b(?:{pattern})\b", asked)]
    if kinds and set(kinds) <= {"reminder", "appointment"} and states:
        return [r for r in pool if set(states) & r.marks], " or ".join(states)
    if kinds == ["medication"] and re.search(rf"\b(?:{PAST})\b", asked):
        return [record for record in pool if "active" not in record.marks], "stopped"
    if kinds:
        current = [record for record in pool if record.marks or record.kind in {"allergy", "condition"}]
        return current or pool, ""
    return [r for r in records if r.marks & {"active", "next", "overdue"} or (r.warning.startswith("the source") and "latest" in r.marks)] or pool, ""


def _from_records(gate: Gate) -> tuple[list[Checked], str]:
    wanted, state = _wanted(gate.records, gate.question)
    if not wanted:
        kinds = [plural for kind, plural in PLURALS.items() if re.search(rf"\b(?:{ASKED_ABOUT[kind]})\b", normalize(gate.question).lower())]
        return [], f"No {f'{state} ' if state else ''}{' or '.join(kinds) or 'records'} are recorded here."
    return [Checked(_statement(record), (record.id,)) for record in wanted[:MOST_SOURCES_SHOWN]], ""


def _coverage(gate: Gate, used: set[str]) -> str:
    parts = []
    for kind, plural in PLURALS.items():
        own = {record.id for record in gate.of(kind) if not record.id.startswith("average")}
        shown = len(used & own)
        if 0 < shown < len(own):
            parts.append(f"{shown} of {len(own)} {plural}")
    return f"_This answer uses {', '.join(parts)}._" if parts else ""


def _source(record: Record) -> Source | None:
    if record.id.startswith("average"):
        return None
    return Source(TABLES[record.kind], int(record.id.lstrip("abcdefghijklmnopqrstuvwxyz")), f"{record.name}, {record.day}" if record.day else record.name)


def _notices(question: str) -> list[str]:
    return [*([EMERGENCY_NOTICE] if needs_emergency_notice(question) else []), *([JUDGEMENT_NOTICE] if asks_for_judgement(question) else [])]


def check_reply(gate: Gate, reply: str | None, problem: str | None = None) -> Answer:
    review = gate.review(reply or "")
    kept, nothing = (list(review.kept), "") if review.kept else _from_records(gate)
    used = {record_id for checked in kept for record_id in checked.ids}
    body = "\n".join(f"- {checked.text}" for checked in kept) if len(kept) > 1 else "".join(checked.text for checked in kept)
    text = "\n\n".join(part for part in (*_notices(gate.question), body or nothing, _coverage(gate, used)) if part)
    sources = [source for record in gate.records if record.id in used and (source := _source(record))]
    return Answer(text, "model" if review.kept else "app", len(review.refused), tuple(sources), problem)


def gate_for(person: dict, question: str, records: Sequence[Record]) -> Gate:
    name = str(person.get("name") or "")
    return Gate(records, tuple(dict.fromkeys([name, *name.split()[:1]])) if name else (), question)


def messages_for(question: str, records: Sequence[Record], history: Sequence[dict] = ()) -> list[dict]:
    listed = "\n".join(map(describe, _listed(records)))
    earlier = [{"role": turn["role"], "content": turn["content"]} for turn in history[-4:]]
    return [{"role": "system", "content": RULES}, *earlier, {"role": "user", "content": f"Records:\n{listed}\n\nQuestion: {question}"}]


def report_question(focus: str) -> str:
    return f"Write a short report on these records. Focus: {focus}."


def ask(person: dict, question: str, records: Sequence[Record], history: Sequence[dict] = ()) -> Answer:
    if not records:
        return Answer("\n\n".join([*_notices(question), "No health records match this yet. Add some, then ask again."]), "app")
    try:
        reply, problem = ai_config.complete(messages_for(question, records, history)), None
    except ai_config.AIUnavailable as error:
        reply, problem = None, str(error)
    return check_reply(gate_for(person, question, records), reply, problem)


def report(person: dict, focus: str, records: Sequence[Record]) -> Answer:
    return ask(person, report_question(focus), records)
