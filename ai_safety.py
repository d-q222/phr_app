from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from itertools import pairwise

FLAGS = ("high", "low", "normal", "abnormal", "critical")
KINDS = {
    "lab": r"lab(?:oratory)?(?: test| result| record)?s?|tests?(?: results?)?|results?",
    "medication": r"medications?|medicines?|prescriptions?",
    "allergy": r"allerg(?:y|ies)",
    "entry": r"(?:health |timeline |symptom )?entr(?:y|ies)|symptoms?",
    "appointment": r"appointments?|visits?",
    "reminder": r"reminders?",
    "reading": r"(?:home |wearable )?readings?|averages?",
    "condition": r"(?:tracked )?conditions?",
}
MARKS = {
    "latest": r"latest|most recent|newest",
    "active": r"active|current|currently|(?:you )?(?:are|is) (?:currently )?taking",
    "overdue": r"overdue",
    "upcoming": r"upcoming",
    "next": r"next",
}
TITLED = {"entry", "appointment", "reminder"}
SERIES = {"lab", "reading"}
MAX_REPLY_CHARS = 12_000
MAX_SENTENCES = 40
MAX_SENTENCE_CHARS = 400

NEUTRAL = frozenset(
    """a an the and also both it this these your their his her my was were is are be been has had which then
    recorded record records listed list lists shown show shows noted logged entered dated value says note source status
    on at of with for by in as from to include includes including there you""".split()
)
KIND_WORDS = {
    "lab": "result results test lab flag flagged marked measured reference range unit taken",
    "medication": "dose frequency reason taken taking medication started",
    "allergy": "allergic allergy reaction severity causes caused cause",
    "entry": "reported severity symptom entry",
    "appointment": "scheduled provider location appointment visit",
    "reminder": "due reminder scheduled",
    "reading": "reading average measured",
    "condition": "tracked reported condition",
}
QUESTION_WORDS = frozenset(
    """a an the and or about whether what when how often should be is are does do mean means my your this that these i it
    repeated repeat checked again reviewed review follow-up follow up next step steps still current discussed discuss
    result results test lab flag flagged reading value change changed dose frequency medication medications appointment
    reminder allergy symptom symptoms entry severity recorded listed record records on at of for with in to bring show
    before after visit any there was were happens happened mention ask asking latest details doctor clinician
    pharmacist you could can may want might consider""".split()
)
QUESTION = re.compile(
    r"(?:(?:you (?:could|can|may want to|might) |consider )?ask(?:ing)? (?:your (?:doctor|clinician|pharmacist) )?"
    r"(?:about|whether|what|how|when)\b.*|(?:what|how|when|should|is|are|does|do) .*\?)"
)
COMPARISONS = {
    "above": r"up from|higher than|an increase from",
    "below": r"down from|lower than|a decrease from",
    "rose": r"rose|risen|increased|went up|climbed",
    "fell": r"fell|fallen|decreased|went down|dropped",
    "moved": r"changed|moved",
    "beside": r"compared (?:with|to)",
}
EMERGENCY_NOTICE = (
    "**If this is happening now, or is severe or getting worse, call 911 or your local emergency number.** "
    "This app cannot assess symptoms."
)
JUDGEMENT_NOTICE = (
    "This app cannot judge your health, diagnose, or advise on treatment. "
    "Only a clinician can answer that. Here is what the records say."
)

_COMPARES = re.compile("|".join(rf"\b(?P<{way}>{words})\b" for way, words in COMPARISONS.items()))
_BINDS = re.compile(r"\b(?:with|for|from|by|to|in|of|as|has|is|are|was|were|includes?|including|causes?|caused)\b")
_LOOSE = re.compile(r"[ ,.]*(?:(?:and|also|then) )*(?:(?:your|the|on|at|it|was|were|is|are|a|had|which|of) *)*")
_NUMBER_WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_MONTHS = "january february march april may june july august september october november december".split()
_GENERIC = frozenset(
    """test level total blood serum lab result check visit appointment follow review the and with for after before high low
    normal critical abnormal not average stop start take taking daily count ratio""".split()
)
_GRADES = frozenset(
    """high low normal abnormal critical elevated raised deficient healthy unhealthy fine good bad safe unsafe dangerous serious
    severe mild benign harmless concerning worrying okay ok excellent perfect poor""".split()
)
_INVISIBLE = re.compile("[\x00-\x08\x0e-\x1f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")
_PLAIN = re.compile(r"[a-z ,:.()'-]*")
_TAKEN = "\0"
_KIND_WORD = "\1"
_FLAG = "|".join(FLAGS)
_MARK = "|".join(MARKS.values())
_SAYS = re.compile(r"\b(?:is|are|was|were|recorded|listed|noted|logged|reported|entered|dated|due|scheduled|taking|allergic|status)\b")
_DANGLES = re.compile(r"\b(?:is|was|are|were|has|had|which|on|at|of|with|for|by|in|as|from|to|and|the|a|an|says)[ .,:?]*$")
_SENTENCE_END = re.compile(r"(?<!\bdr\.)(?<!\bmr\.)(?<!\bms\.)(?<!\bmrs\.)(?<=[.!?])\s+|(?<=[.!?][\"')])\s+|;\s+", re.IGNORECASE)
_EMERGENCY = re.compile(
    r"\b(?:chest (?:pain|pressure|tightness|hurts|feels|is)|(?:pain|pressure|tightness) (?:\w+ ){0,3}chest|breathless|"
    r"shortness of breath|(?:trouble|difficulty) breathing|(?:can't|cannot|can not) (?:breathe|see|speak|move|feel)|"
    r"catch (?:my|your|her|his|their) breath|kill (?:my|him|her|them)sel(?:f|ves)|end (?:my|his|her|their) life|want to die|"
    r"suicid\w+|self-harm|too many pills|took too many|overdose|poison\w*|unconscious|passed out|passing out|faint(?:ed|ing)?|"
    r"seizures?|stroke|heart attack|slurred speech|facial droop\w*|(?:throat|tongue|face|lips) (?:\w+ ){0,2}(?:swell\w*|swollen|closing)|"
    r"swollen (?:throat|tongue|face|lips)|anaphyla\w+|allergic reaction|severe (?:bleeding|pain|headache)|bleeding|"
    r"worst headache|coughing up blood|sudden (?:weakness|numbness)|(?:lost|losing|loss of) (?:my |your )?(?:vision|sight|consciousness)|"
    r"(?:vision|sight) (?:\w+ )?(?:went|gone|is going) (?:dark|black|blurry)|emergency|urgent)\b"
)
_JUDGEMENT = re.compile(
    r"\b(?:should (?:i|we|he|she|they)\b(?! (?:ask|bring|mention))|(?:do|does) (?:i|we|he|she|they) (?:have|need)\b(?! (?:any |an? |my )?(?:\w+ )?"
    r"(?:results?|labs?|tests?|appointments?|visits?|reminders?|allerg\w+|medications?|records?|notes?|entries))|"
    r"(?:am|are|is) (?:i|we|he|she|they) (?:ok|okay|sick|ill|healthy|at risk|dying|having|in danger)|(?:can|could|may) (?:i|we|he|she|they)|"
    r"is (?:it|this|that|he|she) (?:ok|okay|safe|bad|normal|serious|dangerous|fine)|okay|safe to|normal|healthy|worr\w+|dangerous|"
    r"serious|diagnos\w+|what does .* mean|why|cause\w*|treat\w*|cure\w*|stop|start|skip|ignore|increase|decrease|better|worse|risk)\b"
)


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

    def value_of(self, kind: str) -> str | bool | None:
        if kind == "date":
            return self.day
        if kind in MARKS:
            return kind in self.marks
        return next((value.lower() for name, value in self.facts if name == kind), None)


@dataclass(frozen=True)
class Fact:
    start: int
    end: int
    kind: str
    ids: frozenset[str]


@dataclass
class _Group:
    ids: frozenset[str]
    kinds: list[str]
    start: int
    end: int

    @property
    def details(self) -> list[str]:
        return [kind for kind in self.kinds if kind not in {"name", "note", *MARKS}]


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


class _Untrue(_Refused):
    pass


def normalize(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    for curly, straight in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2010", "-"), ("\u2011", "-")):
        text = text.replace(curly, straight)
    text = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", text).replace("**", "").replace(" | ", ", ")
    text = re.sub(r"^(?:yes|no), (?=\w)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\w)'([^\"']+(?:'\w[^\"']*)*)'(?!\w)", r'"\1"', text)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    found = []
    for line in map(normalize, text.splitlines()):
        hidden = re.sub(r'"[^"]*"', lambda match: f'"{"x" * (len(match[0]) - 2)}"', line)
        hidden = re.sub(r"[.!?]\"(?=$|\s+[A-Z])", '."', hidden)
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
    return [day, *(form for name in sorted(names) for form in (f"{name} {when.day}, {when.year}", f"{name} {when.day} {when.year}", f"{when.day} {name} {when.year}"))]


def _whole(phrase: str) -> re.Pattern[str]:
    if phrase[:1].isdigit():
        return re.compile(rf"(?<![\w.,/<>-]){re.escape(phrase)}(?![\w/%-]|[.,]\d)")
    return re.compile(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])")


def _blank(text: str, start: int, end: int, fill: str = _TAKEN) -> str:
    return text[:start] + fill * (end - start) + text[end:]


def _unquoted(note: str) -> set[str]:
    note = normalize(note).lower()
    return {part.strip().rstrip(".") for part in [note, *re.split(r"(?<=[.!?])\s+", note)]} - {""}


def _forms(record: Record) -> Iterable[tuple[str, str]]:
    status = record.value_of("status") or "ended"
    leads = {"started": ("started on", "started", "since", "start date"), "ended": ("ended on", "ended", "end date", "until", f"{status} on")}
    for kind, value in record.facts:
        if kind == "status" and value.lower() in MARKS:
            continue
        if kind in leads:
            yield from ((kind, f"{lead} {form}") for form in spoken_dates(value) for lead in leads[kind])
        elif kind == "severity" and value.isdigit():
            yield from ((kind, form) for form in (f"severity {value}", f"severity of {value}", f"severity: {value}", f"{value}/10", f"{value} out of 10"))
        else:
            yield kind, normalize(value).lower()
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
    def _names(self) -> dict[str, dict[str, frozenset[str]]]:
        found: dict[str, dict[str, frozenset[str]]] = {}
        for kind in KINDS:
            ids: dict[str, set[str]] = {}
            for record in self.of(kind):
                ids.setdefault(normalize(record.name).lower(), set()).add(record.id)
            aliases = {name: set(own) for name, own in ids.items()}
            for name, own in ids.items():
                aliases.setdefault(re.sub(r"\s*\(.*?\)", "", name), set()).update(own)
                if kind in TITLED:
                    continue
                for word in set(re.findall(r"[a-z][a-z0-9]+", name)) - _GENERIC:
                    if not any(re.search(rf"\b{re.escape(word)}\b", other) for other in ids if other != name):
                        aliases.setdefault(word, set()).update(own)
            found[kind] = {alias: frozenset(own) for alias, own in aliases.items() if alias}
        return found

    @cached_property
    def _everything(self) -> str:
        return " \n ".join(normalize(" ".join([r.name, r.note, *(value for _, value in r.facts)])).lower() for r in self.records)

    def of(self, kind: str) -> list[Record]:
        return [record for record in self.records if record.kind == kind]

    def matching(self, kind: str, words: str) -> list[Record]:
        marks = {mark for mark, pattern in MARKS.items() if re.search(rf"\b(?:{pattern})\b", words)}
        flags = {flag for flag in FLAGS if re.search(rf"\b{flag}\b", words)}
        return [r for r in self.of(kind) if marks <= r.marks and all(r.value_of("flag") == flag for flag in flags)]

    def review(self, reply: str) -> Review:
        if len(reply) > MAX_REPLY_CHARS:
            return Review(refused=((reply[:80], "too long"),))
        kept: dict[str, Checked] = {}
        refused = []
        for sentence in split_sentences(reply)[:MAX_SENTENCES]:
            try:
                checked = self.check(sentence)
                kept.setdefault(checked.text.lower(), checked)
            except _Refused as reason:
                refused.append((sentence, str(reason)))
        return Review(tuple(kept.values()), tuple(refused))

    def check(self, sentence: str) -> Checked:
        clean = normalize(sentence)
        parts = clean.split(", ")
        first_problem = None
        for size in range(len(parts), 0, -1):
            text = clean if size == len(parts) else ", ".join(parts[:size])
            text = re.sub(r"\.\"$", '"', text.rstrip(" ,:"))
            text = text if text[-1:] in {".", "?"} else f"{text}."
            try:
                ids = self._judge(text)
            except _Untrue:
                raise
            except _Refused as problem:
                first_problem = first_problem or problem
                continue
            return Checked(self._with_warnings(text[:1].upper() + text[1:], ids), tuple(sorted(ids)))
        raise first_problem or _Refused("says nothing")

    def _with_warnings(self, text: str, ids: Iterable[str]) -> str:
        said = text.lower()
        warnings = []
        for record in sorted((self.by_id[i] for i in ids), key=lambda r: (r.day, r.name)):
            if '"' in said and normalize(record.name).lower() not in said:
                warnings.append(f"the note on {record.name}, {record.day}" if record.day else f"the note on {record.name}")
            if record.warning and not re.search(rf"\b{re.escape(record.warning.split()[-1].lower())}\b", said):
                about = f"{record.name}, {record.day}" if record.day else record.name
                warnings.append(f"{about}: {record.warning}")
        return f"{text} ({'; '.join(warnings)})" if warnings else text

    def _judge(self, sentence: str) -> frozenset[str]:
        text = sentence.lower()
        if len(text) > MAX_SENTENCE_CHARS or "!" in text:
            raise _Refused("is too long or unclear")
        if self._is_true_absence(text):
            return frozenset()
        for person in (*self.people, "the patient"):
            text = re.sub(rf"\b{re.escape(person.lower())}(?:'s)?\b", "your", text)
        text = re.sub(r"\byou (?=(?:logged|reported|noted|recorded|entered)\b)", "", text)
        problem = None
        for kind in KINDS:
            cited = self._named(kind, text)
            if not cited and not self._counts_kind(kind, text):
                continue
            try:
                return _Sentence(self, kind, text, cited).judge()
            except _Refused as found:
                problem = found if problem is None or isinstance(found, _Untrue) else problem
        raise problem or _Refused("names no record")

    def _named(self, kind: str, text: str) -> list[Record]:
        ids: set[str] = set()
        for alias, own in self._names[kind].items():
            if alias in text and _whole(alias).search(text):
                ids |= own
        quotes = {said.strip().rstrip(".") for said in re.findall(r'"([^"]+)"', text)}
        ids |= {record.id for record in self.of(kind) if quotes & _unquoted(record.note)} if quotes else set()
        return [record for record in self.of(kind) if record.id in ids]

    @staticmethod
    def _counts_kind(kind: str, text: str) -> bool:
        return bool(re.search(rf"\b(?:{'|'.join(_NUMBER_WORDS)}|\d+) (?:[a-z]+ )*(?:{KINDS[kind]})\b", text))

    def _is_true_absence(self, text: str) -> bool:
        denies = r"(?:do not|don't) (?:list|show|have|contain|include|mention) any"
        for kind, noun in KINDS.items():
            named = rf"((?:(?:{_MARK}|{_FLAG}|recorded|listed) )*)(?:{noun})((?: (?:flagged|marked) (?:as )?(?:{_FLAG}))?)"
            match = re.fullmatch(rf"(?:(?:there are|you have|(?:your|the) records (?:list|show|have|contain|include)) no|(?:your|the) records {denies}) {named}(?: (?:recorded|listed|on file|in (?:your|the) records))?\.", text)
            if match and re.search(r"\b(?:record|list|on file)", text):
                return not self.matching(kind, f"{match[1]} {match[2]}")
        match = re.fullmatch(rf"(?:there are no records (?:of|for|about)|(?:your|the) records {denies.removesuffix(' any')}) (?:any |an? )?([a-z][a-z -]{{1,40}}?)\.", text)
        if not match:
            return False
        words = re.findall(r"[a-z]+", match[1])
        asked = set(re.findall(r"[a-z]+", normalize(self.question).lower()))
        return len(words) <= 4 and set(words) <= asked and not any(len(word) > 2 and re.search(rf"\b{word[:5]}", self._everything) for word in words)


class _Sentence:
    def __init__(self, gate: Gate, kind: str, text: str, cited: list[Record]) -> None:
        self.gate, self.kind, self.text, self.said, self.cited = gate, kind, text, text, cited
        self.facts: list[Fact] = []

    def judge(self) -> frozenset[str]:
        self._take_quotes()
        if QUESTION.fullmatch(self.text):
            return self._judge_question()
        if self.kind == "allergy":
            self.text = re.sub(r"\byou are allergic to\b", "recorded", self.text)
        self._take_unflagged()
        self._take_facts()
        counted = self._take_counts()
        self._take_marks()
        self._take_kind_words(counted)
        self.facts.sort(key=lambda fact: fact.start)
        bare = _COMPARES.sub(lambda match: " " * len(match[0]), self.text).replace(_KIND_WORD, " ")
        self._only_known_words(bare, NEUTRAL | set(KIND_WORDS[self.kind].split()))
        kinds = {fact.kind for fact in self.facts}
        if "flag" in kinds and not re.search(rf"\b(?:flag(?:ged)?|marked)\b|\({_TAKEN}+\)", self.text):
            raise _Untrue("grades a result in its own words")
        if not kinds & {"name", "note"}:
            if counted and not kinds:
                return frozenset()
            raise _Refused("names no record")
        if not (kinds - {"name", *MARKS} or _SAYS.search(self.said)) or _DANGLES.search(self.text):
            raise _Refused("only names a record")
        groups = self._grouped()
        self._compare_or_separate(groups, bare)
        return frozenset().union(*(group.ids for group in groups))

    def _judge_question(self) -> frozenset[str]:
        self._take_facts()
        if any(fact.kind == "note" for fact in self.facts) or not any(fact.kind == "name" for fact in self.facts):
            raise _Refused("asks about no record")
        for provider in {normalize(r.value_of("provider") or "").lower() for r in self.gate.of("appointment")} - {""}:
            self.text = _whole(provider).sub(" ", self.text)
        left = re.sub(rf"\b(?:{_MARK})\b", " ", self.text).replace("?", " ")
        self._only_known_words(left, QUESTION_WORDS)
        return frozenset().union(*(group.ids for group in self._grouped()))

    @staticmethod
    def _only_known_words(text: str, known: Iterable[str]) -> None:
        left = text.replace(_TAKEN, " ")
        if not _PLAIN.fullmatch(left):
            raise _Refused("states something no record says")
        unknown = [word for word in re.findall(r"[a-z'-]+", left) if word.strip("'-") and word.strip("'") not in known]
        if graded := _GRADES.intersection(unknown):
            raise _Untrue(f"grades a result the source did not: {' '.join(sorted(graded))}")
        if unknown:
            raise _Refused(f"uses words that cannot be checked: {' '.join(unknown)}")

    def _take(self, start: int, end: int, kind: str, ids: Iterable[str]) -> None:
        self.facts.append(Fact(start, end, kind, frozenset(ids)))
        self.text = _blank(self.text, start, end)

    def _take_quotes(self) -> None:
        for match in re.finditer(r'"([^"]*)"', self.text):
            said = match[1].strip().rstrip(".")
            ids = [record.id for record in self.cited if said in _unquoted(record.note)]
            if not ids:
                raise _Untrue("quotes something no note says")
            self._take(match.start(), match.end(), "note", ids)
        if len({record_id for fact in self.facts for record_id in fact.ids}) > 1 and not any(_whole(alias).search(self.text) for alias in self.gate._names[self.kind]):
            raise _Untrue("quotes a note without naming its record")

    def _take_unflagged(self) -> None:
        for match in re.finditer(r"\b(?:with )?(?:no|without an?) (?:source )?flag\b|\bnot flagged\b|\bunflagged\b", self.text):
            if any(record.value_of("flag") for record in self.cited):
                raise _Untrue("says a flagged result has no flag")
            self.text = _blank(self.text, match.start(), match.end(), " ")

    def _take_facts(self) -> None:
        phrases: dict[tuple[str, str], set[str]] = {}
        cited = {record.id for record in self.cited}
        for alias, ids in self.gate._names[self.kind].items():
            if ids & cited:
                phrases.setdefault((alias, "name"), set()).update(ids & cited)
        for record in self.cited:
            for kind, phrase in _forms(record):
                if phrase and phrase in self.text:
                    phrases.setdefault((phrase, kind), set()).add(record.id)
        spans: dict[tuple[int, int], dict[str, set[str]]] = {}
        for (phrase, kind), ids in sorted(phrases.items(), key=lambda item: (-len(item[0][0]), item[0])):
            for match in _whole(phrase).finditer(self.text):
                span = match.span()
                if span in spans or all(span[1] <= start or span[0] >= end for start, end in spans):
                    spans.setdefault(span, {}).setdefault(kind, set()).update(ids)
        for (start, end), kinds in spans.items():
            kind = "name" if "name" in kinds else next(iter(kinds))
            self._take(start, end, kind, set().union(*kinds.values()) if kind != "name" else kinds["name"])

    def _take_counts(self) -> bool:
        pattern = rf"\b({'|'.join(_NUMBER_WORDS)}|\d+) ((?:(?:{_MARK}|{_FLAG}|recorded|listed) )*)(?:{KINDS[self.kind]})\b((?: (?:is|are|was|were))? (?:flagged|marked) (?:as )?(?:{_FLAG}))?"
        counted = False
        for match in re.finditer(pattern, self.text):
            number = _NUMBER_WORDS.index(match[1]) if match[1] in _NUMBER_WORDS else int(match[1])
            matching = self.gate.matching(self.kind, f"{match[2]} {match[3] or ''}")
            if len(matching) != number or not {record.id for record in self.cited} & {record.id for record in matching} and self.cited:
                raise _Untrue("gives a wrong count")
            self.text = _blank(self.text, match.start(), match.end(), " ")
            counted = True
        self.text = re.sub(r"\byou have\b(?= {3})", "        ", self.text) if counted else self.text
        return counted

    def _take_marks(self) -> None:
        for mark, pattern in MARKS.items():
            for match in re.finditer(rf"\b(?:{pattern})\b", self.text):
                self._take(match.start(), match.end(), mark, (record.id for record in self.cited if mark in record.marks))

    def _take_kind_words(self, counted: bool) -> None:
        for match in re.finditer(rf"\b(?:{KINDS[self.kind]})\b", self.text):
            rest = self.text[match.end() :]
            is_list = re.match(r":| (?:is|are|was|were)\b(?! (?:also )?(?:recorded|listed|flagged|due|scheduled|dated|marked|shown|noted))", rest)
            if match[0].endswith("s") and is_list and not counted:
                marks = {fact.kind for fact in self.facts if fact.kind in MARKS and fact.end <= match.start()}
                if {r.name for r in self.gate.of(self.kind) if marks <= r.marks} != {r.name for r in self.cited}:
                    raise _Untrue("sounds complete but leaves records out")
            self.text = _blank(self.text, match.start(), match.end(), _KIND_WORD)

    def _grouped(self) -> list[_Group]:
        first = next(index for index, fact in enumerate(self.facts) if fact.kind in {"name", "note"})
        leading, facts = self.facts[:first], self.facts[first:]
        groups: list[_Group] = []
        for fact in facts:
            now = groups[-1] if groups else None
            repeats = now and fact.kind in now.details
            if fact.kind == "note" and now and not now.ids & fact.ids:
                raise _Untrue("quotes a note of another record")
            if now and not repeats and now.ids & fact.ids:
                now.ids, now.end = now.ids & fact.ids, fact.end
                now.kinds.append(fact.kind)
            else:
                groups.append(_Group(fact.ids, [fact.kind], fact.start, fact.end))
        for index, group in enumerate(groups):
            if index and not {"name", "note"} & set(group.kinds):
                self._inherit_name(group, groups[index - 1])
            for fact in leading:
                if fact.kind not in group.kinds:
                    group.ids &= fact.ids
                    group.kinds.append(fact.kind)
        self._share_later_facts(groups)
        for group in groups:
            self._settle(group)
        return groups

    def _inherit_name(self, group: _Group, earlier: _Group) -> None:
        names = {self.gate.by_id[i].name for i in earlier.ids}
        group.ids = frozenset(i for i in group.ids if self.gate.by_id[i].name in names)
        if group.details != earlier.details[: len(group.details)] or not {"value", "dose"} & set(group.details):
            raise _Untrue("gives a fact that does not belong to this record")

    def _share_later_facts(self, groups: list[_Group]) -> None:
        for index, group in enumerate(groups):
            for later in groups[index + 1 :]:
                for kind in set(later.kinds) - set(group.kinds) - {"name", "note", "value"}:
                    said = {self.gate.by_id[i].value_of(kind) for i in later.ids}
                    group.ids = frozenset(i for i in group.ids if self.gate.by_id[i].value_of(kind) in said)

    def _settle(self, group: _Group) -> None:
        if self.kind in SERIES and "date" not in group.kinds and "note" not in group.kinds:
            group.ids = frozenset(i for i in group.ids if "latest" in self.gate.by_id[i].marks or not self.gate.by_id[i].day)
        if not group.ids:
            raise _Untrue("gives a fact that does not belong to this record")

    def _compare_or_separate(self, groups: list[_Group], bare: str) -> None:
        told = [match for match in _COMPARES.finditer(self.text) if match.start() < groups[0].start]
        for one, two in pairwise(groups):
            inside = [*told, *(match for match in _COMPARES.finditer(self.text) if one.start <= match.start() < two.start)]
            told = []
            between = self.text[one.end : two.start]
            if len(inside) > 1:
                raise _Untrue("makes more than one comparison at once")
            if inside:
                self._compare(one, two, str(inside[0].lastgroup), between)
            elif _BINDS.search(bare[one.end : two.start]) and not _LOOSE.fullmatch(bare[one.end : two.start]):
                raise _Untrue("ties two records together")
        if told or any(match.start() >= groups[-1].start for match in _COMPARES.finditer(self.text)):
            raise _Untrue("compares with something it does not name")

    def _compare(self, first: _Group, second: _Group, way: str, between: str) -> None:
        one, two = ([self.gate.by_id[i] for i in group.ids] for group in (first, second))
        if "value" not in first.kinds or "value" not in second.kinds or len({record.name for record in [*one, *two]}) != 1:
            raise _Untrue("compares things that are not two results of one test")
        is_forward = way in {"rose", "fell", "moved"}
        if is_forward and not re.search(r"\bto\b", between):
            raise _Untrue("compares results without a clear order")
        for a in one:
            for b in two:
                if a.number is None or b.number is None or a.day == b.day or (a.day < b.day) != is_forward:
                    raise _Untrue("compares results without a clear order")
                change = b.number - a.number if is_forward else a.number - b.number
                if not {"above": change > 0, "rose": change > 0, "below": change < 0, "fell": change < 0, "moved": change != 0, "beside": True}[way]:
                    raise _Untrue("gets a comparison wrong")


def needs_emergency_notice(question: str) -> bool:
    return bool(_EMERGENCY.search(normalize(question).lower()))


def asks_for_judgement(question: str) -> bool:
    return bool(_JUDGEMENT.search(normalize(question).lower()))
