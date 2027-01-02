from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import cache, cached_property
from itertools import pairwise

FLAGS = ("high", "low", "normal", "abnormal", "critical")
KINDS = {
    "lab": r"(?:(?:lab(?:oratory)?|test) )*(?:results?|tests?|levels?|values?)|labs?",
    "medication": r"medications?|medicines?|prescriptions?",
    "allergy": r"allerg(?:y|ies)",
    "entry": r"(?:health |timeline |symptom )?entr(?:y|ies)",
    "appointment": r"appointments?|visits?",
    "reminder": r"reminders?",
    "reading": r"(?:home |wearable )?(?:readings?|measurements?)",
    "condition": r"(?:tracked )?conditions?",
}
MARKS = {"latest": r"latest|most recent|newest", "active": r"active|current", "overdue": r"overdue", "upcoming": r"upcoming", "next": r"next"}
MARKS_OF = {
    "lab": {"latest"},
    "reading": {"latest"},
    "entry": {"latest"},
    "medication": {"active"},
    "appointment": {"next", "upcoming"},
    "reminder": {"overdue", "upcoming"},
}
HAPPENED = {"entry", "appointment", "reminder"}
SERIES = {"lab", "reading"}
PAIRS = (
    {"lab": r"\b(?:lab|test)s?\b", "reading": r"\breadings?\b"},
    {"appointment": r"\b(?:appointment|visit)s?\b", "reminder": r"\b(?:reminders?|due|overdue)\b"},
)
SHARED = {"D", "V", "A", "R", "S", "W", "B", "E", "X", "Y", "P", "L", "T", "O", "G", "F", "Q"}
NOTHING = re.compile(r"(?:^|: ?)(?:no|none|nil|nkda|nka|denies|unknown|not|n/a)\b")
DISTINCT = {"medication", "allergy", "condition"}
PLURAL = re.compile(r"\b(?:results|tests|levels|values|readings|measurements|labs)\b")
SAME_TEST = (("hemoglobin a1c", "a1c", "hba1c", "hgb a1c"), ("ldl cholesterol", "ldl", "ldl-c"), ("hdl cholesterol", "hdl", "hdl-c"))
MEDICINE_FORM = re.compile(r" (?:inhaler|tablets?|capsules?|auto-injector|injection|er|xr|sr|cream|spray|drops|syrup)$")
MAX_REPLY_CHARS = 12_000
MAX_SENTENCES = 40
MAX_SENTENCE_CHARS = 400
LONGEST_UNQUOTED = 4

LETTERS = {
    "name": "N",
    "value": "V",
    "date": "D",
    "flag": "F",
    "note": "Q",
    "person": "U",
    "mark": "M",
    "dose": "A",
    "frequency": "R",
    "status": "S",
    "reason": "W",
    "started": "B",
    "ended": "E",
    "reaction": "X",
    "severity": "Y",
    "provider": "P",
    "location": "L",
    "type": "T",
    "source": "O",
    "part": "G",
}
JOINING = "was were is are has had have with and a an the of which its it also"
LINKS = {
    "V": "value result reading measured recorded at as shows showed",
    "D": "on from dated date recorded noted logged entered reported measured taken for scheduled due",
    "A": "dose at taken",
    "R": "frequency taken",
    "S": "status recorded listed marked as currently",
    "W": "for reason",
    "B": "",
    "E": "",
    "X": "reaction causes caused causing recorded listed",
    "Y": "severity rated",
    "P": "with provider",
    "L": "at in location",
    "T": "type",
    "O": "source by from recorded reported listed",
    "G": "part affecting",
    "Q": "note says reads that",
    "M": "currently status",
}
COMPARISONS = {
    "up from": "above",
    "higher than": "above",
    "down from": "below",
    "lower than": "below",
    "rose from": "rose",
    "increased from": "rose",
    "went up from": "rose",
    "fell from": "fell",
    "decreased from": "fell",
    "dropped from": "fell",
    "went down from": "fell",
    "changed from": "moved",
    "rose to": "rose",
    "increased to": "rose",
    "fell to": "fell",
    "decreased to": "fell",
    "dropped to": "fell",
    "up to": "rose",
    "down to": "fell",
    "compared with": "beside",
    "compared to": "beside",
    "then": "later",
    "finally": "last",
    "to": "to",
}
CALLED_OFF = {"canceled", "missed", "dismissed"}
BACKWARD = {"above", "below", "beside"}
VERB = re.compile(r"\b(?:is|was|are|were|has|have|had)\b")
_NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_INVISIBLE = re.compile("[\x00-\x08\x0e-\x1f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")
_SENTENCE_END = re.compile(r"(?<!\bdr\.)(?<!\bmr\.)(?<!\bms\.)(?<!\bmrs\.)(?<=[.!?])\s+|(?<=[.!?][\"')])\s+|;\s+", re.IGNORECASE)
_SHORT_MONTH = re.compile(rf"\b(?:{'|'.join(month[:3] for month in _MONTHS)}|sept)\.(?= \d)", re.IGNORECASE)
_FLAG = "|".join(FLAGS)


@dataclass(frozen=True)
class Record:
    id: str
    kind: str
    name: str
    facts: tuple[tuple[str, str], ...] = ()
    day: str = ""
    marks: frozenset[str] = frozenset()
    note: str = ""
    number: float | None = None
    warning: str = ""
    unit: str = ""

    def value_of(self, kind: str) -> str | None:
        return next((value.lower() for name, value in self.facts if name == kind), None)


@dataclass(frozen=True)
class Slot:
    start: int
    end: int
    kind: str
    ids: frozenset[str] = frozenset()
    mark: str = ""

    @property
    def letter(self) -> str:
        return LETTERS[self.kind]


@dataclass(frozen=True)
class Checked:
    text: str
    ids: tuple[str, ...]


@dataclass(frozen=True)
class Review:
    kept: tuple[Checked, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()


class _Refused(Exception):
    pass


def normalize(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    for curly, straight in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2010", "-"), ("\u2011", "-")):
        text = text.replace(curly, straight)
    text = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", text).replace("**", "").replace(" | ", ", ")
    text = re.sub(r"^(?:yes|no), (?=\w)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\w)'([^\"']+(?:'\w[^\"']*)*)'(?!\w)", r'"\1"', text)
    return re.sub(r"\s+", " ", text).strip()


def _masked(match: re.Match[str]) -> str:
    return re.sub(r"[.!?;]", "x", match[0])


def split_sentences(text: str, whole: Iterable[str] = ()) -> list[str]:
    found = []
    for line in map(normalize, text.splitlines()):
        hidden = re.sub(r'"[^"]*"', lambda match: f'"{"x" * (len(match[0]) - 2)}"', line)
        hidden = _SHORT_MONTH.sub(_masked, hidden)
        for phrase in whole:
            if phrase in line.lower():
                hidden = re.sub(re.escape(phrase), _masked, hidden, flags=re.IGNORECASE)
        start = 0
        for match in [*_SENTENCE_END.finditer(hidden), None]:
            part = line[start : match.start() if match else None].strip()
            start = match.end() if match else start
            if part:
                found.append(part)
    return found


def spoken_dates(day: str) -> list[str]:
    try:
        when = date.fromisoformat(day)
    except ValueError:
        return [day.lower()] if day else []
    month = _MONTHS[when.month - 1]
    names = {month, month[:3], f"{month[:3]}."} | ({"sept", "sept."} if month == "september" else set())
    return [
        day,
        *(form for name in sorted(names) for form in (f"{name} {when.day}, {when.year}", f"{name} {when.day} {when.year}", f"{when.day} {name} {when.year}")),
    ]


def _whole(phrase: str) -> re.Pattern[str]:
    if phrase[:1].isdigit():
        return re.compile(rf"(?<![\w.,/<>-]){re.escape(phrase)}(?![\w/%-]|[.,]\d)")
    return re.compile(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])")


def same_name(name: str) -> str:
    said = normalize(name).lower().rstrip(".")
    return next((names[0] for names in SAME_TEST if said in names), said)


def _aliases(kind: str, name: str) -> set[str]:
    found = {name, *(alias for names in SAME_TEST if name in names for alias in names)}
    if kind == "medication":
        found |= {MEDICINE_FORM.sub("", alias) for alias in found}
    return found - {""}


def _forms(record: Record) -> Iterable[tuple[str, str]]:
    status = record.value_of("status")
    leads = {
        "started": ("started on", "started", "since", "start date"),
        "ended": ("ended on", "ended", "end date", "until", f"{status if status in {'stopped', 'completed'} else 'ended'} on"),
    }
    for kind, value in record.facts:
        if kind == "status" and value.lower() in MARKS:
            continue
        if kind in leads and value > date.today().isoformat():
            continue
        if kind in leads:
            yield from ((kind, f"{lead} {form}") for form in spoken_dates(value) for lead in leads[kind])
        elif kind == "severity" and value.isdigit():
            yield from ((kind, form) for form in (f"severity {value}", f"severity of {value}", f"severity: {value}", f"{value}/10", f"{value} out of 10"))
        else:
            yield kind, normalize(value).lower().rstrip(".")
    yield from (("date", form) for form in spoken_dates(record.day))


@dataclass(frozen=True)
class Gate:
    records: Sequence[Record]
    people: tuple[str, ...] = ()
    question: str = ""
    by_id: dict[str, Record] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        self.by_id.update({record.id: record for record in self.records})

    @cached_property
    def names(self) -> dict[str, dict[str, frozenset[str]]]:
        found: dict[str, dict[str, set[str]]] = {kind: {} for kind in KINDS}
        for record in self.records:
            for alias in _aliases(record.kind, normalize(record.name).lower().rstrip(".")):
                found[record.kind].setdefault(alias, set()).add(record.id)
        return {kind: {alias: frozenset(ids) for alias, ids in aliases.items()} for kind, aliases in found.items()}

    @cached_property
    def _whole_phrases(self) -> list[str]:
        phrases = {normalize(text).lower() for record in self.records for text in (record.name, *(value for _, value in record.facts))}
        return sorted(phrase for phrase in phrases if re.search(r"[.!?;](?!$)", phrase))

    def of(self, kind: str) -> list[Record]:
        return [record for record in self.records if record.kind == kind]

    def review(self, reply: str) -> Review:
        if len(reply) > MAX_REPLY_CHARS:
            return Review(refused=((reply[:80], "too long"),))
        kept: dict[str, Checked] = {}
        refused = []
        for sentence in split_sentences(reply, self._whole_phrases)[:MAX_SENTENCES]:
            try:
                checked = self.check(sentence)
                kept.setdefault(checked.text.lower(), checked)
            except _Refused as reason:
                refused.append((sentence, str(reason)))
        return Review(tuple(kept.values()), tuple(refused))

    def check(self, sentence: str) -> Checked:
        shown = normalize(sentence).rstrip(" :,")
        shown = re.sub(r"\.\"$", '"', shown)
        shown = shown if shown[-1:] in {".", "?"} else f"{shown}."
        text = shown.lower()
        if len(text) > MAX_SENTENCE_CHARS or len(text) != len(shown) or re.search(r"[A-Z]", text):
            raise _Refused("is too long or unclear")
        if (rest := self._counted(text)) is not None:
            return Checked(shown[:1].upper() + shown[1:] + rest, ())
        problem = None
        named = {kind: {alias for alias in aliases if alias in text and _whole(alias).search(text)} for kind, aliases in self.names.items()}
        for kind, aliases in named.items():
            if aliases:
                for pair in PAIRS:
                    is_shared = kind in pair and set.intersection(*(named[one] for one in pair))
                    if is_shared and [one for one, words in pair.items() if re.search(words, text)] != [kind]:
                        raise _Refused(f"does not say which it means: {' or '.join(pair)}")
                try:
                    return _Sentence(self, kind, text).checked(shown)
                except _Refused as found:
                    problem = problem or found
        raise problem or _Refused("names no record")

    def _counted(self, text: str) -> str | None:
        people = "|".join(re.escape(person.lower()) for person in (*self.people, "the patient"))
        marks = "|".join(MARKS.values())
        for kind, noun in KINDS.items():
            match = re.fullmatch(
                rf"(?:there (?:are|is)|(?:you|{people}) (?:have|has)|(?:your|the) records (?:list|show|contain|include)) (?P<number>no|\d+|{'|'.join(_NUMBER_WORDS)})"
                rf"(?: (?P<mark>{marks}))?(?: (?P<flag>{_FLAG}))? (?:{noun})(?: (?:flagged|marked) (?:as )?(?P<later>{_FLAG}))?(?P<said> (?:recorded|listed|on file|in (?:your|the) records))?\.",
                text,
            )
            if not match or kind == "reading":
                continue
            number = "zero" if match["number"] == "no" else match["number"]
            wanted = _number(number)
            if not wanted and not match["said"] and "records" not in text:
                raise _Refused("denies something without saying it is about the records")
            flag = match["flag"] or match["later"]
            matching = self._matching(kind, match["mark"], flag)
            self.refuse_odd_counts(kind, matching if flag else self.of(kind))
            if len(matching) != wanted:
                raise _Refused("gives a wrong count")
            others = [record for record in self._matching(kind, match["mark"], None) if not (flag and record in matching)]
            warned = Counter(record.warning for record in others if record.warning)
            if flag:
                warned["the source gave no flag"] = sum(not record.value_of("flag") for record in self._matching(kind, match["mark"], None))
            notes = [f"{warning}: {number}" for warning, number in warned.items() if number]
            return f" ({'; '.join(notes)})" if notes else ""
        return None

    def refuse_odd_counts(self, kind: str, records: Sequence[Record]) -> None:
        names = [same_name(record.name) for record in records]
        if any(NOTHING.search(name) for name in names):
            raise _Refused("counts a record that says there is nothing")
        if kind in DISTINCT and len(set(names)) < len(names):
            raise _Refused("counts two records of one thing")

    def _matching(self, kind: str, mark: str | None, flag: str | None) -> list[Record]:
        records = self.of(kind)
        if mark:
            wanted = next(name for name, words in MARKS.items() if re.fullmatch(words, mark))
            if wanted not in MARKS_OF.get(kind, set()) or wanted == "latest":
                raise _Refused(f"calls a {kind} {mark}, which the records cannot say")
            if any("undated" in record.marks for record in records):
                raise _Refused("counts by date when a date cannot be read")
            records = [record for record in records if wanted in record.marks]
        if flag:
            if kind != "lab" or any(not record.value_of("flag") and (record.warning or record.number is None) for record in records):
                raise _Refused("counts flags it cannot read")
            records = [r for r in records if r.warning] if flag == "abnormal" else [r for r in records if r.value_of("flag") == flag]
        return records


@dataclass
class _Clause:
    name: Slot
    marks: list[tuple[str, bool, int]] = field(default_factory=list)
    seen: list[dict[str, Slot]] = field(default_factory=lambda: [{}])
    ways: list[str] = field(default_factory=lambda: [""])
    is_said: bool = False
    is_unflagged: bool = False
    is_due: bool = False
    is_past: bool = False
    is_done: bool = False
    is_over: bool = False
    has_verb: bool = False
    is_for_all: bool = False
    is_plural: bool = False

    def name_in(self, text: str) -> str:
        return text[self.name.start : self.name.end].strip('"')

    def has(self, *letters: str) -> bool:
        return any(letter in seen for seen in self.seen for letter in letters)


class _Sentence:
    def __init__(self, gate: Gate, kind: str, text: str) -> None:
        self.gate, self.kind, self.text = gate, kind, text
        self.slots = self._slots()
        self.shape = ""
        done = 0
        for slot in self.slots:
            self.shape += text[done : slot.start] + slot.letter
            done = slot.end
        self.shape += text[done:]
        self.grammar = _grammar_of(kind)
        self.at = 0

    def _slots(self) -> list[Slot]:
        names = self.gate.names[self.kind]
        found: list[Slot] = []

        def is_free(start: int, end: int) -> bool:
            return all(end <= slot.start or start >= slot.end for slot in found)

        for match in re.finditer(r'"([^"]*)"', self.text):
            said = match[1].strip().rstrip(".")
            ids = [record.id for record in self.gate.of(self.kind) if said and said == normalize(record.note).lower().rstrip(".")]
            if said not in names and not ids:
                raise _Refused("quotes something that is not a whole note or a name")
            found.append(Slot(*match.span(), "note", frozenset(ids)) if ids else Slot(*match.span(), "name", names[said]))
        phrases: dict[tuple[str, str], set[str]] = {
            (alias, "name"): set(ids) for alias, ids in names.items() if alias in self.text and _whole(alias).search(self.text)
        }
        for record_id in frozenset().union(*phrases.values(), *(slot.ids for slot in found)):
            for kind, phrase in _forms(self.gate.by_id[record_id]):
                if phrase and phrase in self.text:
                    phrases.setdefault((phrase, kind), set()).add(record_id)
        phrases |= {(person.lower(), "person"): set() for person in (*self.gate.people, "the patient")}
        for (phrase, kind), ids in sorted(phrases.items(), key=lambda item: (-len(item[0][0]), item[0][1] != "name", item[0])):
            found.extend(Slot(*match.span(), kind, frozenset(ids)) for match in _whole(phrase).finditer(self.text) if is_free(*match.span()))
        for mark in MARKS_OF.get(self.kind, set()):
            found.extend(Slot(*match.span(), "mark", mark=mark) for match in re.finditer(rf"\b(?:{MARKS[mark]})\b", self.text) if is_free(*match.span()))
        return sorted(found, key=lambda slot: slot.start)

    def _take(self, pattern: re.Pattern[str]) -> tuple[re.Match[str], list[Slot]] | None:
        match = pattern.match(self.shape, self.at)
        if not match:
            return None
        first = len(re.findall(r"[A-Z]", self.shape[: self.at]))
        self.at = match.end()
        return match, self.slots[first : first + len(re.findall(r"[A-Z]", match[0]))]

    def checked(self, shown: str) -> Checked:
        opening = self._take(self.grammar.opening)
        form = str(opening[0].lastgroup) if opening else "plain"
        clauses = [self._clause()]
        while joined := self._take(self.grammar.join):
            lead, letter = self.last
            if letter == "D" and "and" not in joined[0][0] and re.match(r"(?:,| and\b).* on \(?D", lead):
                raise _Refused("does not say which record the date belongs to")
            clauses.append(self._clause())
            if "and" not in joined[0][0] and re.match(r" and\b|,.*\b(?:for|with|by|at)\b", lead) and not clauses[-1].has(letter):
                raise _Refused("could be read as giving one record's fact to another")
        if form == "ask":
            self._take(self.grammar.ask_ending)
        if self.shape[self.at :] not in {".", "?"} or (self.shape[self.at :] == "?") != (form == "ask" and shown.endswith("?")):
            raise _Refused(f"has a shape that cannot be checked, from: {self.shape[self.at :][:40]}")
        is_led = [any(mark == "latest" and at == 0 for mark, _, at in clause.marks) for clause in clauses]
        _spread(clauses)
        groups = [self._settle(clause, form) for clause in clauses]
        self._share(clauses, groups)
        self._refuse_led_by_latest(is_led, groups)
        if opening and form != "ask" and any(NOTHING.search(clause.name_in(self.text)) for clause in clauses):
            raise _Refused("lists a record that says there is nothing")
        if form == "counted":
            self.gate.refuse_odd_counts(self.kind, [self.gate.by_id[i] for group in groups for i in group[0]])
        if opening and form in {"list", "one", "partly", "counted"}:
            ids = [i for group in groups for i in group[0]]
            self._is_complete([slot.mark for slot in opening[1] if slot.mark], ids, is_whole=form != "partly")
            if form == "counted" and _number(opening[0]["number"]) != len(set(ids)):
                raise _Refused("gives a wrong count")
        ids = sorted({record_id for group in groups for record_id in group[0]})
        warnings = dict.fromkeys(warning for group in groups for warning in group[1])
        text = self._quoted(shown)
        return Checked(f"{text} ({'; '.join(warnings)})" if warnings else text, tuple(ids))

    def _clause(self) -> _Clause:
        subject = self._take(self.grammar.subject)
        if not subject:
            raise _Refused(f"has a shape that cannot be checked, from: {self.shape[self.at :][:40]}")
        match, slots = subject
        clause = _Clause(next(slot for slot in slots if slot.kind == "name"))
        is_of_kind = bool(match["early"]) and not re.search(r" (?:for|of|to|called|named):? $", match["noun"] or "")
        clause.marks = [(slot.mark, is_of_kind and slot is next(s for s in slots if s.mark), 0) for slot in slots if slot.mark]
        clause.seen[0] |= {slot.letter: slot for slot in slots if slot.kind == "date"}
        clause.is_plural = bool(PLURAL.search(re.sub(r"[A-Z]", "", match[0])))
        if self.kind == "entry" and re.search(r"\b(?:have|has)\b", match["had"]) and not match["noun"]:
            raise _Refused("tells of a dated entry as if it were so now")
        clause.is_said = bool(match["had"]) or bool(clause.marks and match["noun"])
        start, pending, self.last = self.at, "", ("", "")
        while True:
            lead, letter = self.last
            if compared := self._take(self.grammar.comparison):
                if letter == "D" and COMPARISONS[compared[0]["way"]] not in BACKWARD and (re.match(r",| and\b", lead) or compared[0][0].startswith(" it ")):
                    raise _Refused("does not say which result the date belongs to")
                self.last = ("", "")
                pending = _add_comparison(clause, str(compared[0]["way"]), compared[1][-1], pending)
            elif not self._add_detail(clause):
                break
        if pending:
            raise _Refused("compares with something it does not name")
        if match[0].startswith(("on ", "as of ")) and slots[0].kind == "date" and set(clause.ways) - BACKWARD - {""}:
            raise _Refused("does not say which result the date belongs to")
        has_note = clause.has("Q")
        if bool(match["note"]) != has_note and not (has_note and re.search(r"\bnote\b", self.shape)):
            raise _Refused("quotes a note without saying it is one")
        said = self.shape[start : self.at]
        clause.is_due = bool(re.search(r"\b(?:due|scheduled|taken)\b", said))
        clause.is_over = bool(match["had"] and not re.search(r"\b(?:have|has)\b", match["had"]))
        clause.has_verb = bool(VERB.search(said)) or len(clause.seen) > 1
        clause.is_for_all = bool(re.search(r"\b(?:are|were|have)\b", said))
        clause.is_past = clause.is_over or bool(re.search(r"\b(?:was|were|had)\b", said))
        clause.is_done = bool(re.search(r"\b(?:had|taken|logged|entered|measured|reported|noted|recorded)\b", f"{match['had'] or ''} {said}"))
        return clause

    def _add_detail(self, clause: _Clause) -> bool:
        if found := next((taken for detail in self.grammar.details if (taken := self._take(detail))), None):
            slot, lead, after_mark = found[1][-1], found[0][0], self.last[1] == "M"
            if slot.letter == "V" and self.last[1] == "D" and clause.has("V") and "V" not in clause.seen[-1] and re.match(r",? and\b", lead):
                raise _Refused("gives one value two dates")
            if slot.letter == "W" and self.last[1] in {"S", "E"}:
                raise _Refused("sounds like the reason a medicine was stopped")
            self.last = (lead, slot.letter)
            if slot.mark:
                clause.marks.append((slot.mark, clause.seen == [{}] and bool(VERB.search(lead)), len(clause.seen) - 1))
            elif slot.letter in clause.seen[-1]:
                clause.seen.append({slot.letter: slot})
                clause.ways.append("")
                if after_mark and not re.search(r"[,:]|\band\b", lead):
                    clause.marks[-1] = (*clause.marks[-1][:2], len(clause.seen) - 1)
            else:
                clause.seen[-1][slot.letter] = slot
            return True
        if self._take(self.grammar.unflagged):
            clause.is_unflagged = clause.is_said = True
            return True
        is_recorded = self._take(self.grammar.recorded) is not None
        clause.is_said |= is_recorded
        return is_recorded

    def _refuse_unclear(self, clause: _Clause, form: str, named: int) -> None:
        if form == "plain" and not (clause.is_said or clause.marks or any(clause.seen)):
            raise _Refused("only names a record")
        if len(clause.seen) > 1 and (
            self.kind not in SERIES or any("V" not in seen or ("D" not in seen and not way) for seen, way in zip(clause.seen[1:], clause.ways[1:], strict=True))
        ):
            raise _Refused("gives one record two different facts")
        if len(clause.seen) > 1 and "D" in clause.seen[0] and "V" not in clause.seen[0]:
            raise _Refused("gives one value two dates")
        if any(next(iter(seen), "") == "F" for seen in clause.seen[1:]):
            raise _Refused("does not say which result a flag belongs to")
        if any(clause.ways) and "" in clause.ways[1:]:
            raise _Refused("leaves one value out of the comparison")
        if clause.is_plural and self.kind in SERIES and named > 1 and not clause.has("D"):
            raise _Refused("describes several results by one of them")

    def _settle(self, clause: _Clause, form: str) -> tuple[frozenset[str], list[str]]:
        records = [self.gate.by_id[i] for i in clause.name.ids]
        if form == "taking":
            records = [record for record in records if "active" in record.marks]
        self._refuse_unclear(clause, form, len(records))
        groups = [self._records_behind(clause, records, seen, index) for index, seen in enumerate(clause.seen)]
        flags = [seen["F"] for seen in clause.seen if "F" in seen]
        is_of_the_last = clause.ways[-1] and "F" in clause.seen[-1] and not clause.is_for_all
        if len(flags) < len(groups) and not is_of_the_last and any(record.id not in flag.ids for flag in flags for group in groups for record in group):
            raise _Refused("does not say which result a flag belongs to")
        for (one, two), way in zip(pairwise(groups), clause.ways[1:], strict=True):
            if way:
                _compare(one, two, way)
            if way == "last" and not all("latest" in record.marks for record in two):
                raise _Refused("calls a result the last one when there is a later one")
            if way in BACKWARD:
                _compare(groups[0], two, way)
        warnings = self._left_unsaid(groups, clause)
        for group, seen in zip(groups, clause.seen, strict=True):
            if len({record.warning for record in group}) > 1 and "F" not in seen:
                raise _Refused("could be about more than one record")
            for record in group:
                warnings.extend(self._warnings(clause, record, seen))
        return frozenset(record.id for group in groups for record in group), warnings

    def _left_unsaid(self, groups: Sequence[Sequence[Record]], clause: _Clause) -> list[str]:
        said = {record.id for group in groups for record in group}
        others = [record for record in self.gate.of(self.kind) if record.id in clause.name.ids and record.id not in said]
        found = []
        if self.kind == "medication" and not any("active" in record.marks for group in groups for record in group):
            found += [f"{record.name}: another record of it is active" for record in others if "active" in record.marks]
        if self.kind == "medication" and clause.has("A", "R"):
            doses = [(record.name, " ".join(filter(None, map(record.value_of, ("dose", "frequency"))))) for record in others if "active" in record.marks]
            found += [f"{name}: another active record of it says {dose}" for name, dose in doses if dose]
        if self.kind == "allergy" and clause.has("X", "Y"):
            told = [(record.name, ", ".join(value.lower() for kind, value in record.facts if kind in {"reaction", "severity"})) for record in others]
            found += [f"{name}: another record of it says {how}" for name, how in told if how]
        if self.kind in HAPPENED and others and not clause.has("D") and not clause.marks:
            raise _Refused("does not say which of two records is meant")
        if self.kind in SERIES:
            days = sorted(record.day for group in groups for record in group if record.day)
            for record in others:
                is_same_day = record.day in days and record.day
                if is_same_day or (record.warning and days and days[0] < record.day < days[-1]):
                    value = max((value for kind, value in record.facts if kind == "value"), key=len, default="no value")
                    found.append(f"{record.name}, {record.day}, was also {value}{f', and {record.warning}' if record.warning else ''}")
        return found

    def _warnings(self, clause: _Clause, record: Record, seen: dict[str, Slot]) -> Iterable[str]:
        said = {self.text[seen[letter].start : seen[letter].end] for letter in {"F", "S"} & set(seen)}
        is_dated = "D" in seen
        if {"S", "B"} <= set(seen) and "active" not in record.marks and self.text[seen["B"].start :].startswith("since"):
            raise _Refused("dates a status from the day the medicine was started")
        if {"S", "E"} <= set(seen) and self.text[seen["E"].start :].startswith("until"):
            raise _Refused("sounds as if a medicine was started again")
        if (
            self.kind == "medication"
            and "active" in record.marks
            and clause.is_past
            and not clause.is_over
            and not (clause.has("B") or (clause.is_done and not re.search(r"\btaken\b", self.shape)))
        ):
            raise _Refused("tells of an active medicine as if it were over")
        if self.kind in {"appointment", "reminder"}:
            self._refuse_wrong_past(clause, record, seen)
        if self.kind == "medication" and clause.is_over and ("active" in record.marks or record.warning.startswith("its start date")):
            raise _Refused("tells of an active medicine as if it were over")
        if self.kind in HAPPENED and clause.is_past and record.marks & {"upcoming", "undated"}:
            raise _Refused("tells of something to come as if it had happened")
        if self.kind == "reminder" and is_dated and (clause.is_past or clause.is_done) and not re.search(r"\bdue\b", self.shape):
            raise _Refused("tells of a reminder as if it had been done")
        if record.warning and not any(word in record.warning.lower() for word in said):
            if clause.is_due:
                raise _Refused("calls something due or taken that is not")
            yield f"{', '.join(part for part in (record.name, record.day) if part)}: {record.warning}"
        if self.kind == "reminder" and "overdue" in record.marks and not is_dated and all(mark != "overdue" for mark, _, _ in clause.marks):
            yield f"{record.name}: overdue since {record.day}"

    def _refuse_wrong_past(self, clause: _Clause, record: Record, seen: dict[str, Slot]) -> None:
        status = record.value_of("status")
        is_possible = status == "completed" or (self.kind == "appointment" and status not in CALLED_OFF)
        if clause.is_over and not (is_possible and record.day <= date.today().isoformat()):
            raise _Refused("tells of something as if it had happened")
        if not {"S", "D"} <= set(seen) or status == "missed":
            return
        is_its_own_day = clause.name.end < seen["D"].start < seen["S"].start
        is_planned_day = re.search(r"\b(?:due|scheduled|for)\b", self.text[seen["S"].end : seen["D"].start])
        if not (is_its_own_day or is_planned_day) and (self.kind == "reminder" or status in CALLED_OFF):
            raise _Refused("dates a status by the day something was planned for")

    def _records_behind(self, clause: _Clause, records: list[Record], seen: dict[str, Slot], index: int) -> list[Record]:
        group = [record for record in records if all(record.id in slot.ids for slot in seen.values())]
        relies_on_newest = self.kind in SERIES and "D" not in seen
        for mark, is_of_kind, at in clause.marks:
            if at != index:
                continue
            if mark == "latest":
                newest = self._newest_day() if is_of_kind or self.kind not in SERIES else max(record.day for record in records)
                group = [record for record in group if record.day == newest and newest]
                relies_on_newest = True
            else:
                group = [record for record in group if mark in record.marks]
        if relies_on_newest and self.kind in SERIES:
            newest = max(record.day for record in records)
            group = [record for record in group if record.day == newest]
            if newest and not all(record.day for record in records):
                raise _Refused("says which result is newest when a date cannot be read")
            if len({(record.number, record.value_of("value"), record.warning) for record in records if record.day == newest}) > 1:
                raise _Refused("does not say which of two results from one day is meant")
        if clause.is_unflagged and self.kind != "lab":
            raise _Refused("speaks of a flag where there are none")
        if clause.is_unflagged:
            group = [record for record in group if not record.warning and not record.value_of("flag")]
        if not group:
            raise _Refused("gives a fact that does not belong to this record")
        return group

    def _newest_day(self) -> str:
        dated = [record for record in self.gate.of(self.kind) if not record.id.startswith("average")]
        if not all(record.day for record in dated):
            raise _Refused("says which record is newest when a date cannot be read")
        return max((record.day for record in dated), default="")

    def _refuse_led_by_latest(self, is_led: Sequence[bool], groups: Sequence[tuple[frozenset[str], list[str]]]) -> None:
        for index, (ids, _) in enumerate(groups):
            if self.kind in SERIES and any(is_led[:index]) and not any("latest" in self.gate.by_id[i].marks for i in ids):
                raise _Refused("sounds as if an older result were the latest")

    def _share(self, clauses: Sequence[_Clause], groups: Sequence[tuple[frozenset[str], list[str]]]) -> None:
        for index, (clause, (ids, _)) in enumerate(zip(clauses, groups, strict=True)):
            own = {letter for seen in clause.seen for letter in seen}
            for place, other in enumerate(clauses):
                for letter, slot in ((letter, slot) for seen in other.seen for letter, slot in seen.items()):
                    if letter in SHARED - own and (place > index or letter == "D") and not ids <= slot.ids:
                        raise _Refused("could be read as giving one record's fact to another")

    def _is_complete(self, marks: Sequence[str], ids: Sequence[str], *, is_whole: bool) -> None:
        records = self.gate.of(self.kind)
        if marks and any("undated" in record.marks for record in records):
            raise _Refused("lists by date when a date cannot be read")
        choices = [{record.id for record in records if all(mark in record.marks for mark in marks)}]
        if marks == ["latest"]:
            newest = self._newest_day()
            choices.append({record.id for record in records if record.day == newest})
        named = set(ids)
        if not any(named == choice or (named <= choice and not is_whole) for choice in choices):
            raise _Refused("sounds complete but leaves records out, or calls them something they are not")

    def _quoted(self, shown: str) -> str:
        for slot in reversed(self.slots):
            said = shown[slot.start : slot.end]
            is_long = len(said.split()) > LONGEST_UNQUOTED and slot.kind not in {"date", "started", "ended", "note", "person"}
            if (is_long or (slot.kind == "name" and self.kind in HAPPENED)) and not said.startswith('"'):
                shown = f'{shown[: slot.start]}"{said}"{shown[slot.end :]}'
        return shown[:1].upper() + shown[1:]


@dataclass(frozen=True)
class _Grammar:
    opening: re.Pattern[str]
    subject: re.Pattern[str]
    comparison: re.Pattern[str]
    details: tuple[re.Pattern[str], ...]
    unflagged: re.Pattern[str]
    recorded: re.Pattern[str]
    join: re.Pattern[str]
    ask_ending: re.Pattern[str]


@cache
def _grammar_of(kind: str) -> _Grammar:
    noun, article = f"(?:{KINDS[kind]})", r"(?:(?:your|the|a|an|U(?:'s)?) )?"
    joining = JOINING.replace(" ", "|")
    who = r"(?:you are|U is)"
    had = r"(?:(?:you|U) (?:have|had|has|reported|logged|recorded|noted) )?" if kind in HAPPENED | {"medication"} else "(?!)?"
    prefix = {"medication": rf"(?P<taking>(?:{who}(?: currently)? taking|you take):? )", "allergy": rf"(?P<allergic>{who} allergic to:? )"}.get(kind, "(?!)")
    plural = noun.replace("s?", "s").replace("(?:y|ies)", "ies").replace("|value)", ")")
    opening = re.compile(
        rf"{prefix}|(?P<ask>(?:(?:you (?:could|can|may want to|might) |consider )?ask(?:ing)? (?:(?:your|the) (?:doctor|clinician|pharmacist|provider) )?(?:about|whether|if|what|when|how often)"
        rf"|what (?:does|do)|should|does) )|(?P<partly>{article}(?:M )?{plural} include(?: the following)?:? )|(?P<list>{article}(?:M )?{plural}(?: on record| recorded| listed)?(?: are:?|:) )"
        rf"|(?P<one>{article}(?:M )?{noun} is:? )"
        rf"|(?P<counted>(?:(?:you|U) (?:have|has)|there (?:are|is)) (?P<number>\d+|{'|'.join(_NUMBER_WORDS)}) (?:M )?{noun}(?: on record| recorded| listed)?: )"
    )
    join = re.compile(r"(?:[,;] and|[,;]| and)(?: also)? ")
    again = "repeated|checked again|rechecked|" if kind in SERIES else ""
    ask_ending = re.compile(
        rf"(?: (?:(?:should|needs? to|could) )?be (?:{again}reviewed|discussed|updated)(?: at (?:your|the) (?:next )?(?:visit|appointment))?| is still (?:current|needed)| means?)"
    )
    subject = re.compile(
        rf"(?:(?:on|as of) D,? )?(?P<had>{had})(?P<note>(?:the|a) note (?:for|on|about|from) )?{article}(?P<early>M (?={noun}))?(?:M )?(?P<noun>{noun}(?: (?:for|of|to|called|named))?:? )?{article}(?:M )?N(?: {noun})?(?![\w'])"
    )
    comparison = re.compile(
        rf"[,;]?(?: (?:which|is|was|and|it|has|then))*? (?P<way>{'|'.join(sorted(COMPARISONS, key=len, reverse=True))})(?: (?:a|the|value|of|was|at|to))* V"
    )
    details = [
        re.compile(rf"[,:]?(?: (?:{joining}|{words.replace(' ', '|')})[:,]?)* \(?{letter}\)?")
        if words
        else re.compile(rf"[,:]?(?: (?:{joining}))* \(?{letter}\)?")
        for letter, words in LINKS.items()
    ]
    flagged = r"(?:flagged|marked|flag)(?: (?:as|of|is|was|by the source|by the lab))*:? F"
    details.append(re.compile(rf"[,:]?(?: (?:{joining}|source))*(?: \(?{flagged}\)?| \(F\)| F flag)"))
    unflagged = re.compile(rf"[,:]?(?: (?:{joining}))* (?:no (?:source )?flag(?: (?:given|recorded))?|not flagged|unflagged)")
    recorded = re.compile(
        rf"[,:]?(?: (?:was|is|are|were|also))* (?:recorded|listed|on file|noted|logged|reported)(?: as (?:an? )?{noun})?(?: in (?:your|the) records)?"
    )
    return _Grammar(opening, subject, comparison, tuple(details), unflagged, recorded, join, ask_ending)


def _spread(clauses: Sequence[_Clause]) -> None:
    told = [(list(clause.marks), clause.is_unflagged, clause.is_over, clause.is_past, clause.is_done, clause.is_due) for clause in clauses]
    for index, clause in enumerate(clauses):
        for place, (marks, is_unflagged, is_over, is_past, is_done, is_due) in enumerate(told):
            if place == index or (clause.has_verb and not clauses[max(place, index)].is_for_all):
                continue
            if not clause.has("S", "E"):
                clause.marks += [(mark, is_of_kind, len(clause.seen) - 1) for mark, is_of_kind, _ in marks]
            clause.is_unflagged |= is_unflagged and not clause.has("F")
            clause.is_over |= is_over
            clause.is_past |= is_past
            clause.is_done |= is_done
            clause.is_due |= is_due


def _number(said: str) -> int:
    return _NUMBER_WORDS.index(said) if said in _NUMBER_WORDS else int(said)


def _add_comparison(clause: _Clause, words: str, value: Slot, pending: str) -> str:
    way = COMPARISONS[words]
    if words.endswith(" from") and way not in BACKWARD:
        if pending or "V" in clause.seen[-1]:
            raise _Refused("compares results without a clear order")
        clause.seen[-1]["V"] = value
        return way
    if way == "to" and not pending:
        raise _Refused("compares with something it does not name")
    clause.seen.append({"V": value})
    clause.ways.append(pending if way == "to" else way)
    return ""


def _compare(earlier: Sequence[Record], later: Sequence[Record], way: str) -> None:
    if way in BACKWARD:
        earlier, later = later, earlier
    for a in earlier:
        for b in later:
            if a.number is None or b.number is None or a.unit != b.unit or not a.day or a.day >= b.day:
                raise _Refused("compares results without a clear order")
            change = b.number - a.number
            is_right = {"above": change > 0, "rose": change > 0, "below": change < 0, "fell": change < 0, "moved": change != 0}.get(way, True)
            if not is_right:
                raise _Refused("gets a comparison wrong")
