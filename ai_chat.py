from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import ai_config
import services
import validation
from ai_notices import EMERGENCY_NOTICE, JUDGEMENT_NOTICE, asks_for_judgement, needs_emergency_notice
from ai_safety import KINDS, Checked, Gate, Record, normalize, same_name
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
MOST_SHOWN = 20
MOST_OF_A_KIND = 3
MOST_FLAGGED_NAMED = 6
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
WHOLE_PICTURE = r"summar\w*|overview|report|ask|bring|everything"
STATES = {
    "critical": r"critical\w*",
    "high": r"high|elevated",
    "low": r"low",
    "flagged": r"flag\w*|abnormal|out of range",
    "overdue": r"overdue|late|forg\w+|miss\w*",
    "missed": r"miss\w*",
    "canceled": r"cancel\w*",
    "completed": r"complet\w*|finish\w*|done",
    "paused": r"paus\w*|on hold",
    "stopped": r"stop\w*|quit",
    "past": r"past|previous\w*|last|old|ended|used to|no longer|stop\w*",
    "upcoming": r"upcoming|coming up|scheduled|soon|due",
    "next": r"next",
    "follow-up": r"follow[- ]up",
}
OVER_TIME = r"chang\w*|trends?|histor\w*|over time|progress\w*|compar\w*"
ORDER = ("overdue", "next", "upcoming", "undated", "active", "latest")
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
        "write",
        "short",
        "focus",
        "general",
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
        "day",
        "days",
        "daily",
        "week",
        "weekly",
        "month",
        "monthly",
        "year",
        "yearly",
        "each",
        "every",
        "one",
        "two",
        "time",
        "times",
        "still",
        "old",
        "new",
        "ever",
        "see",
        "get",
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
        key = same_name(str(row[name]))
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
        is_latest = bool(day) and day == newest[same_name(row["test_name"])]
        yield Record(
            f"lab{row['id']}",
            "lab",
            row["test_name"],
            (*facts, *undated),
            day,
            frozenset({"latest"} if is_latest else ()),
            row.get("notes") or "",
            validation.number_after_edit(row["result_value"], row.get("numeric_value")) if row.get("result_value") else row.get("numeric_value"),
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
    dated = [(row, *_day(row.get(column))) for row in rows]
    is_open = {row["id"]: str(row.get("status") or "").lower() not in CLOSED for row, _, _ in dated}
    first = min((day for row, day, _ in dated if is_open[row["id"]] and day >= today), default="")
    for row, day, undated in dated:
        status = str(row.get("status") or "")
        marks = set()
        warning = "" if is_open[row["id"]] else f"recorded as {status}"
        if is_open[row["id"]] and not day:
            marks = {"undated"}
            warning = "its date cannot be read" if undated else "it has no date"
            warning += ", and it is marked Overdue" if status == "Overdue" else ""
        elif is_open[row["id"]] and day >= today:
            marks = {"upcoming", "next"} if day == first else {"upcoming"}
        elif is_open[row["id"]] and kind == "appointment":
            warning = "its date has passed and it is not marked as done"
        elif is_open[row["id"]]:
            marks = {"overdue"}
        shown_status = None if status in {"Upcoming", "Overdue"} else status
        facts = _facts(provider=row.get("provider"), location=row.get("location"), type=row.get("reminder_type"), status=shown_status)
        yield Record(f"{kind}{row['id']}", kind, row["title"], (*facts, *undated), day, frozenset(marks), row.get("notes") or "", None, warning)


def _reading(record_id: str, name: str, value: object, unit: str | None, day: str, newest: str) -> Record:
    number = value if isinstance(value, (int, float)) else None
    is_latest = bool(day) and day == newest
    return Record(
        record_id, "reading", name, tuple(_amounts(value, unit)), day, frozenset({"latest"} if is_latest else ()), "", number, "", str(unit or "").lower()
    )


def _blood_pressures(rows: Sequence[dict]) -> Iterable[Record]:
    sides: dict[str, dict[str, list[dict]]] = defaultdict(lambda: {"systolic": [], "diastolic": []})
    for row in sorted(rows, key=lambda row: row["id"]):
        side = next((side for side in ("systolic", "diastolic") if side in row["metric_type"].lower()), None)
        if side and "pressure" in row["metric_type"].lower() and isinstance(row.get("value"), (int, float)):
            sides[row["timestamp"]][side].append(row)
    pairs = [(when, *pair) for when, found in sides.items() if len(found["systolic"]) == len(found["diastolic"]) for pair in zip(*found.values(), strict=True)]
    newest = max((_day(when)[0] for when, _, _ in pairs), default="")
    for when, systolic, diastolic in sorted(pairs, key=lambda pair: pair[0], reverse=True):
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
            yield _reading(f"reading{row['id']}", metric, row["value"], row.get("unit"), _day(row["timestamp"])[0], newest[same_name(metric)])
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
                (*_facts(severity=r.get("severity"), part=r.get("body_part")), *_day(r.get("entry_date"))[1]),
                _day(r.get("entry_date"))[0],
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
                (*_facts(source=r.get("source")), *_day(r.get("noted_date"))[1]),
                _day(r.get("noted_date"))[0],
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
    facts = _shown_facts(record) | ({"date": record.day} if record.day else {})
    details = [f"{kind}: {_line(value)}" for kind, value in facts.items()]
    details += ["overdue"] if "overdue" in record.marks else []
    is_said = any(value.lower() in record.warning.lower() for kind, value in facts.items() if kind in {"flag", "status"})
    details += [record.warning] if record.warning and not is_said else []
    return f"{label}: {_line(record.name)}{f' ({"; ".join(details)})' if details else ''}"


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MOST_NOTE_CHARS else f"{text[:MOST_NOTE_CHARS]}..."


def _is_flagged(record: Record) -> bool:
    return record.warning.startswith("the source")


def _states_of(record: Record) -> set[str]:
    said = " ".join([record.warning, *(value for kind, value in record.facts if kind in {"flag", "status", "value"})]).lower()
    states = {state for state in STATES if re.search(rf"\b{state}\b", said)} | record.marks
    is_over = record.day < date.today().isoformat() if record.day else False
    if _is_flagged(record) or "abnormal" in said:
        states.add("flagged")
    if (record.kind == "medication" and "active" not in record.marks) or (record.kind in {"appointment", "entry"} and is_over):
        states.add("past")
    return states


def _asked_kinds(question: str) -> list[str]:
    asked = normalize(question).lower()
    kinds = [kind for kind in KINDS if re.search(rf"\b(?:{ASKED_ABOUT[kind]})\b", asked)]
    return [] if kinds in ([], ["appointment"]) and re.search(rf"\b(?:{WHOLE_PICTURE})\b", asked) else kinds


def _urgency(record: Record) -> tuple[bool, int, bool]:
    place = min((ORDER.index(mark) for mark in record.marks if mark in ORDER), default=len(ORDER))
    return not (_is_flagged(record) and "latest" in record.marks), place, not _is_flagged(record)


def _by_urgency(records: Iterable[Record]) -> list[Record]:
    newest_first = sorted(records, key=lambda record: record.day, reverse=True)
    return sorted(newest_first, key=_urgency)


def _named(records: Sequence[Record], asked: str) -> list[Record]:
    words = set(re.findall(r"[a-z0-9]+", re.sub(rf"\b(?:{ANY_KIND}|{'|'.join(STATES.values())})\b", " ", asked))) - NOT_NAMES
    words = {word for word in words if len(word) > 2}
    names = {same_name(name) for name in re.findall(r"[a-z0-9-]+", asked)}
    found = []
    for record in records:
        about = " ".join([record.name, *(value for kind, value in record.facts if kind in {"reason", "provider", "location", "reaction", "part"})]).lower()
        own = set(re.findall(r"[a-z0-9]+", about))
        if words & own or any(word.rstrip("s") in own for word in words) or same_name(record.name) in names:
            found.append(record)
    return found


def _wanted(records: Sequence[Record], question: str) -> tuple[list[Record], str]:
    asked = normalize(question).lower()
    kinds = _asked_kinds(question)
    pool = [record for record in records if record.kind in kinds] if kinds else list(records)
    if named := _named(pool, asked):
        return _by_urgency(named), ""
    states = {state for state, pattern in STATES.items() if re.search(rf"\b(?:{pattern})\b", asked)}
    if matched := [record for record in pool if states & _states_of(record)]:
        return _by_urgency(matched), ""
    if kinds == ["reminder"] and states == {"overdue"} and not any("undated" in record.marks for record in pool):
        return [], "No overdue reminders are recorded here."
    lead = "Nothing here matched that exactly. This is what the records hold." if states and pool else ""
    if kinds and re.search(rf"\b(?:{OVER_TIME})\b", asked):
        return _by_urgency(pool), lead
    if kinds:
        current = [record for record in pool if record.marks or _is_flagged(record) or record.kind in {"allergy", "condition"}]
        return _by_urgency(current or pool), lead
    chosen = []
    for kind in KINDS:
        own = _by_urgency(record for record in pool if record.kind == kind and not record.id.startswith("average"))
        chosen += [
            record
            for index, record in enumerate(own)
            if index < MOST_OF_A_KIND or "overdue" in record.marks or (_is_flagged(record) and "latest" in record.marks)
        ]
    return _by_urgency(chosen), lead


def _from_records(gate: Gate) -> tuple[list[Checked], str]:
    wanted, lead = _wanted(gate.records, gate.question)
    if not wanted:
        return [], lead or f"No {' or '.join(PLURALS[kind] for kind in _asked_kinds(gate.question)) or 'records'} are recorded here."
    return [Checked(_statement(record), (record.id,)) for record in wanted[:MOST_SHOWN]], lead


def _coverage(gate: Gate, used: set[str]) -> str:
    asked = _asked_kinds(gate.question)
    partly, absent, flagged = [], [], []
    for kind, plural in PLURALS.items():
        own = [record for record in gate.of(kind) if not record.id.startswith("average")]
        left_out = [record for record in own if record.id not in used]
        shown = len(own) - len(left_out)
        if not left_out or not (shown or kind in asked or not asked):
            continue
        flagged += [f"{_line(record.name)}{f', {record.day}' if record.day else ''}" for record in _by_urgency(left_out) if _is_flagged(record)]
        if shown:
            partly.append(f"{shown} of {len(own)} {plural}")
        else:
            absent.append(plural)
    sentences = [f"This answer uses {', '.join(partly)}."] if partly else []
    sentences += [f"Not used: {', '.join(absent)}."] if absent else []
    more = f"; and {len(flagged) - MOST_FLAGGED_NAMED} more" if len(flagged) > MOST_FLAGGED_NAMED else ""
    sentences += [f"Flagged by the source but not shown: {'; '.join(flagged[:MOST_FLAGGED_NAMED])}{more}."] if flagged else []
    return f"_{' '.join(sentences)}_" if sentences else ""


def _source(record: Record) -> Source | None:
    if record.id.startswith("average"):
        return None
    return Source(TABLES[record.kind], int(record.id.lstrip("abcdefghijklmnopqrstuvwxyz")), f"{record.name}, {record.day}" if record.day else record.name)


def _notices(question: str) -> list[str]:
    return [*([EMERGENCY_NOTICE] if needs_emergency_notice(question) else []), *([JUDGEMENT_NOTICE] if asks_for_judgement(question) else [])]


def check_reply(gate: Gate, reply: str | None, problem: str | None = None) -> Answer:
    review = gate.review(reply or "")
    kept, lead = (list(review.kept), "") if review.kept else _from_records(gate)
    used = {record_id for checked in kept for record_id in checked.ids}
    body = "\n".join(f"- {checked.text}" for checked in kept) if len(kept) > 1 else "".join(checked.text for checked in kept)
    text = "\n\n".join(part for part in (*_notices(gate.question), lead, body, _coverage(gate, used) if kept else "") if part)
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
