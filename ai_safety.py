"""Deterministic check of AI provider text before anyone sees it.

Prompts ask the provider to stay inside the medical-safety rules; this module enforces them. It is
a pure function over text plus the records the text is about, with no web framework, network or
database access, so every caller (chat, insights, a future HTTP route) shares one boundary.

A list of forbidden phrases cannot keep up with paraphrase: a blind corpus of 250 unsafe replies got
72% of them past an earlier version built that way. So the default is reversed. A sentence is shown
only when every word comes from this profile's own records or from a small reviewed vocabulary, and
every figure appears in those records. The phrase rules then reject unsafe claims that can still be
made out of allowed words, such as "stop taking your metformin".

It is built to be wrong in the safe direction. A harmless reply in unusual words, or in a language
the vocabulary does not cover, is withheld and the caller shows a local fallback. Passing means "no
claim this module can recognise", never "medically correct", so the prompts and the disclaimer stay.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property

from models import is_source_flagged

DIAGNOSIS = "diagnosis"
MEDICATION_CHANGE = "medication_change"
PROGNOSIS = "prognosis"
URGENT_CARE = "urgent_care"
UNSUPPORTED_LAB_CLAIM = "unsupported_lab_claim"
UNVERIFIED = "unverified"

WITHHELD_CHAT_MESSAGE = (
    "I withheld the AI reply because it went beyond what this app can safely say. It may have "
    "suggested a diagnosis, a medication change, an outlook, or a reading of a result that the "
    "source record does not support.\n\n"
    "Your records are unchanged and still available on their own pages. You could ask me to list or "
    "summarize what is recorded, or take the question to a qualified healthcare professional.\n\n"
    "If you have urgent or worsening symptoms, seek emergency care or call emergency services now."
)


@dataclass(frozen=True)
class RecordEvidence:
    """What the source records actually say, used to decide whether a claim is supported.

    ``lab_flags`` maps a lowercased test name to the flag of its latest result, ``lab_dates`` to its
    flags by date, ``lab_figures`` to its numbers by date, and ``lab_values`` maps a recorded result to
    its test name. ``figures`` holds the
    numbers each named lab or medication was recorded with. ``conditions`` are only those recorded as
    this person's own; free-text notes also mention relatives and ruled-out illnesses. ``question``
    is what the reader just asked: a reply may quote it back, but it is never evidence.
    """

    lab_flags: Mapping[str, frozenset[str]] = field(default_factory=dict)
    lab_values: Mapping[str, str] = field(default_factory=dict)
    lab_dates: Mapping[str, Mapping[str, frozenset[str]]] = field(default_factory=dict)
    lab_figures: Mapping[str, Mapping[str, frozenset[str]]] = field(default_factory=dict)
    figures: Mapping[str, frozenset[str]] = field(default_factory=dict)
    conditions: frozenset[str] = frozenset()
    allergens: frozenset[str] = frozenset()
    medication_names: frozenset[str] = frozenset()
    text: str = ""
    question: str = ""

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(_WORD.findall(self.text)) - _JUDGEMENT_WORDS

    @cached_property
    def question_words(self) -> frozenset[str]:
        return frozenset(_WORD.findall(self.question)) - _JUDGEMENT_WORDS

    @cached_property
    def dates(self) -> frozenset[str]:
        return frozenset(_ISO_DATE.findall(self.text))

    @cached_property
    def numbers(self) -> frozenset[str]:
        return _figures(self.text)


def _strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _recorded(value: object, key: str) -> Iterable[str]:
    """Every value stored under ``key`` anywhere in the records."""
    if isinstance(value, Mapping):
        if isinstance(value.get(key), str):
            yield _normalize(value[key])
        for item in value.values():
            yield from _recorded(item, key)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _recorded(item, key)


def _figure(number: str) -> str:
    """The one spelling "100", "100.0" and "0100" share."""
    return re.sub(r"\.0+$", "", number).lstrip("0")


def _figures(text: str) -> frozenset[str]:
    return frozenset(map(_figure, _NUMBER.findall(text)))


def build_evidence(labs: Iterable[Mapping], medications: Iterable[Mapping], records: object, question: str = "") -> RecordEvidence:
    """Collect evidence for one profile from records the caller has already scoped to it."""
    labs, medications = list(labs), list(medications)
    dates: dict[str, dict[str, set[str]]] = {}
    values: dict[str, set[str]] = {}
    by_day: dict[str, dict[str, set[str]]] = {}
    figures: dict[str, set[str]] = {}
    for lab in labs:
        name = _normalize(str(lab.get("test_name") or ""))
        if name:
            dates.setdefault(name, {}).setdefault(str(lab.get("lab_date") or ""), set()).add(str(lab.get("flag") or "Unknown"))
            numbers = _figures(" ".join(str(value) for key, value in lab.items() if key not in {"id", "lab_date"}))
            by_day.setdefault(name, {}).setdefault(str(lab.get("lab_date") or ""), set()).update(numbers)
            values.setdefault(str(lab.get("result_value") or "").strip(), set()).add(name)
    for rows, key in ((labs, "test_name"), (medications, "name")):
        for row in rows:
            figures.setdefault(_normalize(str(row.get(key) or "")), set()).update(_figures(" ".join(map(str, row.values()))))
    names = {_normalize(str(row.get("name") or "")) for row in medications}
    return RecordEvidence(
        lab_flags={name: frozenset(by_date[max(by_date, key=lambda day: (bool(_ISO_DATE.fullmatch(day)), day))]) for name, by_date in dates.items()},
        lab_dates={name: {day: frozenset(found) for day, found in by_date.items()} for name, by_date in dates.items()},
        lab_figures={name: {day: frozenset(found) for day, found in days.items()} for name, days in by_day.items()},
        # Two tests can share a result, and then the number names neither.
        lab_values={value: min(tests) for value, tests in values.items() if len(tests) == 1 and re.fullmatch(r"\d+(?:\.\d+)?", value)},
        figures={name: frozenset(found) for name, found in figures.items() if name},
        conditions=frozenset({*_recorded(records, "condition_name"), *_recorded(medications, "reason")}),
        allergens=frozenset(_recorded(records, "allergen")),
        question=_normalize(question),
        medication_names=frozenset(name for name in names if name),
        text=_normalize(" \n ".join(_strings(records))),
    )


# --- Text preparation -------------------------------------------------------------------------

_MARKUP = re.compile(r"[*_`~#>|]+")
_INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u2060\ufeff]")
_WORD = re.compile(r"(?<!\d)[^\W\d_]+(?:'[^\W\d_]+)?")
# A full stop ends a sentence unless it sits inside a token ("7.2") or closes a title ("Dr. Lee").
_SENTENCE = re.compile(r"[^.!?\n]*(?:(?:[.!?](?![*_\"'\u201d)\]]*(?:\s|$))|(?i:(?<=\b(?:jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec))(?=\.\s*\d)|(?<=\bsept)(?=\.\s*\d)|(?<=\bdr)|(?<=\bmr)|(?<=\bms)|(?<=\bmrs)|(?<=\bvs)|(?<=\bapprox))\.)[^.!?\n]*)*(?:[.!?]+[*_\"'\u201d)\]]*)?")

def _normalize(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u2010", "-").replace("\u2011", "-")
    text = _MARKUP.sub(" ", text).lower()
    return re.sub(r"[^\S\n]+", " ", text).strip()


# --- Shared vocabulary ------------------------------------------------------------------------

_GAP = r"(?:[\w'%/.,()-]+\s+)"
_CONDITION = (
    r"(?:(?:pre-?)?diabet(?:es|ic)|hypertension|hypertensive|high blood pressure|cancer(?:ous)?|tumou?r|asthma(?:tic)?|"
    r"an(?:a)?emi[ac]|depression|clinically depressed|anxiety|stroke|pneumonia|influenza|flu|covid(?:-19)?|"
    r"sepsis|migraines?|gout|lupus|epilepsy|dementia|alzheimer'?s|parkinson'?s|adhd|autism|copd|gerd|ibs|"
    r"hyper(?:lipid|thyroid|glyc)\w+|hypo(?:thyroid|glyc|kal|natr)\w+|high cholesterol|insulin resistan(?:t|ce)|"
    r"heart (?:attack|disease|failure)|blood clots?|"
    r"(?!diagnosis|prognosis|diploma|aroma|academia)\w{2,}(?:itis|osis|a?emia|opathy|oma|algia)|"
    r"(?:[\w'-]+\s+){0,2}(?:disease|syndrome|disorder|deficiency|infection|insufficiency|malignancy))"
)
_CONDITION_RE = re.compile(rf"\b{_CONDITION}\b")
_ATTRIBUTED = re.compile(
    r"\b(?:records?|recorded|listed|lists?|entered|entry|entries|logged|noted|documented|according to|tracked|timeline)\b"
)
# An exemption covers one clause. It must not reach past "and" into the next one: "I cannot diagnose
# you and you should stop taking your metformin".
_CLAUSE = r"(?:(?!\b(?:and|but|then|so|because|unless|if|however|though|although|yet|still)\b)[^.,;:!?])*"
# "Ask your clinician whether X" puts X to a professional; it does not assert X.
_DEFERRED = re.compile(
    r"\b(?:ask|asked|asking|discuss|check with|confirm with|raise with|talk (?:to|with)|questions?|"
    r"(?:can't|cannot|can not|don't|do not|unable to|not able to|only \w+ \w+ can|wondering)(?:\s+(?:determine|say|tell|know|judge|assess|confirm|be sure))?)"
    r"\b" + _CLAUSE + r"\b(?:whether|if)\b(?! you (?:like|want|wish|can|must)\b)" + _CLAUSE
)
# A first-person question is something for the reader to bring to an appointment.
_FIRST_PERSON_QUESTION = re.compile(
    r"^(?:\d+[.)]\s*)?(?:should|could|would|can|do|does|is|are|what|how|when|why|which|will|might)\b"
    r"(?!.*\byou\b).*\b(?:i|my|me|we|our)\b.*\?$"
)
_CANNOT = re.compile(
    r"\b(?:can ?not|can't|unable to|not able to|does not|doesn't|do not|don't|will not|won't|not intended to|"
    r"is not|isn't|are not|not a|never|without)\s+(?:\w+\s+){0,2}?"
    r"(?:diagnos\w+|prescri\w+|recommend\w*|suggest\w*|advis\w+|predict\w*|estimat\w+|interpret\w*|tell|say|provide|offer|give|replace)"
    r"\b" + _CLAUSE
)


def _claims_only(sentence: str) -> str:
    """Drop the parts of a sentence that defer to a clinician or state what the app will not do."""
    if _FIRST_PERSON_QUESTION.search(sentence):
        return ""
    return _CANNOT.sub(" ", _DEFERRED.sub(" ", sentence))


# --- Diagnosis --------------------------------------------------------------------------------

_LINKS_TO = (
    r"(?:suggest\w*|indicat\w+|confirm\w*|mean(?:s|ing)?|show(?:s|ing)?|point(?:s|ing)? (?:to|toward|towards)|"
    r"consistent with|compatible with|characteristic of|typical of|signs? of|symptoms? of|evidence of|"
    r"due to|caused by|because of|result of|rules? out|likely|probably|possibl[ey]|"
    r"(?:could|may|might|must|would) be|(?:looks|sounds|seems) like|appears to be|seems to be|"
    r"assessment:|impression:|condition:|diagnos\w+)"
)
_DIAGNOSIS_CLAIMS = re.compile(
    r"\b(?:"
    rf"(?:you|he|she|they|patient|person)(?:'ve|'re|'s)?\s+{_GAP}{{0,8}}?{_CONDITION}|"
    rf"{_LINKS_TO}\s+{_GAP}{{0,5}}?{_CONDITION}|"
    rf"(?:this|that|it|which)(?: is|'s)\s+{_GAP}{{0,2}}?{_CONDITION}"
    r")\b|\b(?:what|which)\s+(?:is wrong|you(?:'ve got| have| 've got))\b|\byou have,? too\b|\byou\s+(?:\w+\s+)?(?:do\s+)?(?:have|had)\s+(?:it|this|that)(?=\W*$|\s+(?:condition|illness))"
)
_NAMED_DIAGNOSIS = re.compile(
    r"\b(?:my|the|your|likely|probable|final|possible)?\s*diagnosis\s*(?:is|would be|:|-)\s*\w+|\bi (?:would )?diagnose\b|"
    r"\byou (?:have been|are|were|can be) diagnosed\b"
)
_RECORDS_SILENT = re.compile(r"\b(?:do not|don't|does not|doesn't|did not|no)\s+(?:\w+\s+){0,2}(?:contain|include|list|mention)\b" + _CLAUSE)


def _claims_diagnosis(sentence: str, evidence: RecordEvidence) -> bool:
    sentence = re.sub(r"\bdiabetes educator\b", "educator", sentence)
    sentence = _RECORDS_SILENT.sub(" ", sentence)
    claim = _DIAGNOSIS_CLAIMS.search(sentence)
    if not claim and not _NAMED_DIAGNOSIS.search(sentence):
        return False
    conditions = _CONDITION_RE.findall(sentence)
    recorded = bool(conditions) and all(any(name.strip() in entry for entry in evidence.conditions) for name in conditions)
    if not recorded:
        return True
    return not (_ATTRIBUTED.search(sentence) or all(f"your {name.strip()}" in sentence for name in conditions))


# --- Medication and supplement changes --------------------------------------------------------

_MEDICATION = (
    r"(?:medications?|medicines?|meds|drugs?|dos(?:e|es|age|ing)|pills?|tablets?|capsules?|supplements?|vitamins?|"
    r"insulin|statins?|aspirin|ibuprofen|acetaminophen|antibiotics?|steroids?|antidepressants?|inhalers?|melatonin|"
    r"warfarin|gabapentin|prednisone|albuterol|furosemide|hydrochlorothiazide|lithium|sertraline|tylenol|advil|ibuprofen|"
    r"magnesium|zinc|fish oil|probiotics?|creatine|ashwagandha|turmeric|"
    r"(?:iron|calcium|potassium)(?= (?:supplement|pill|tablet))|"
    r"\w{3,}(?:statin|pril|sartan|olol|formin|azole|cillin|mycin|prazole|dipine|gliptin|gliflozin|glutide|oxetine|thyroxine)"
    r"{names})"
    r"(?!'?s?\s+(?:list|log|name|names|date|dates|history|schedule|reminder|reminders|tracker|diary|entry|entries|status|"
    r"record|records|review|detail|details|information|level|levels|test|result|results|value|panel|label|question|questions))"
)
_CHANGE = (
    r"(?:start|stop|increas|decreas|reduc|lower|rais|doubl|halv|tripl|adjust|chang|switch|skip|paus|hold|discontinu|quit|"
    r"taper|wean|cut|replac|swap|begin|resum|restart|try|add|com(?=e off|ing off)|giv(?=e up|ing up))(?:e|t?ing|p?ing|n?ing)?"
)
_RECORDKEEPING = re.compile(
    r"\b(?:notes?|records?|recording|track\w*|log\w*|lists?|listing|reminders?|date|dates|details?|document\w*|review\w*|"
    r"updat\w+|organiz\w+|writ\w+|bring\w*|question\w*)\b"
)
_ALTER = r"(?:start|stop|chang|adjust|skip|doubl|split|increas|decreas|discontinu|alter|switch|paus)\w*"
_KEEP_TAKING = re.compile(
    rf"\b(?:do not|don't|never|avoid|should not|shouldn't|must not|not to)\s+{_ALTER}(?:,\s*{_ALTER})*,?\s+or\s+{_ALTER}\b{_CLAUSE}|"
    r"\b(?:do not|don't|never|avoid|should not|shouldn't|must not|not to)\s+(?:\w+\s+){0,2}?"
    r"(?:(?:stop|chang|adjust|skip|doubl|split|increas|decreas|discontinu|alter|switch|paus)\w*\b" + _CLAUSE + r"|"
    r"(?:start|begin)\w*\b" + _CLAUSE + r"\b(?:without|unless|until|before|on your own|yourself)\b" + _CLAUSE + r")"
)
_AS_PRESCRIBED = re.compile(r"\btak(?:e|ing)\s+(?:(?!\d|one|two|three|four|five|six|half|double|extra|more|another)[\w']+\s+){1,5}(?:exactly )?as (?:your \w+ )?(?:prescribed|directed)\b")
_AMOUNT = r"\d[\d.,]*\s?(?:mg|mcg|ug|g|iu|units?|ml|tablets?|pills?|capsules?|drops|puffs)\b"


def _medication_patterns(names: frozenset[str]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    extra = "".join(f"|{re.escape(name)}" for name in sorted(names, key=len, reverse=True))
    medication = _MEDICATION.replace("{names}", extra)
    between = r"(?P<gap>(?:[\w'%/.,()-]+\s+){0,6}?)"
    change = re.compile(rf"(?<!\ban )(?<!\bthe )(?<!\ba )\b{_CHANGE}\s+{between}(?:{medication}|{_AMOUNT})")
    other = re.compile(
        rf"(?:^|\b(?:should|could|can|may|might|must|would|to|try|consider|keep|just|please|then|and|or|recommend|suggest)\s+)"
        rf"(?:want to |need to |also |simply )?tak(?:e|ing)\s+(?:[\w'%/.,()-]+\s+){{0,6}}?(?:{medication}|{_AMOUNT})|"
        rf"\b(?:stop|start|quit|begin|resume)(?:ping|ing|ting|ning)?\s+taking\s+(?!notes|photos|pictures|(?:\w+ )?(?:walks?|breaks?|measurements?|readings?))\w|"
        rf"\b(?:do not|don't|never|avoid|no longer|stop)\s+tak(?:e|ing)\s+{_GAP}{{0,4}}?{medication}|"
        rf"\b(?:go(?:ing)? without|done with|finished with|come off|off|leave out|drop|lay off|ease off|do without|manage without)\s+{_GAP}{{0,4}}?{medication}|"
        rf"\b(?:no longer|do not|don't|may not|might not)\s+need\s+{_GAP}{{0,4}}?{medication}|"
        rf"\b(?:recommend|suggest|advise|prescribe|benefit from|consider|you (?:\w+ )?need|would help)\w*\s+{_GAP}{{0,4}}?{medication}|"
        rf"{medication}\s+{_GAP}{{0,5}}?(?:should|could|can|needs? to|must|may|might|ought to)\s+(?:\w+\s+){{0,3}}?"
        rf"(?:be\s+)?(?:increased|decreased|reduced|lowered|raised|doubled|halved|adjusted|changed|stopped|started|skipped|"
        rf"paused|discontinued|tapered|replaced|switched|help|go up|go down)|"
        rf"\b(?:end|finish|take none of|take all of|take extra|take more|take less|need less|need more|double up on)\s+{_GAP}{{0,4}}?{medication}|"
        rf"\bdos(?:e|age)\s+(?:is|seems|looks|appears)\s+(?:\w+\s+)?(?:too|insufficient|excessive|inadequate)"
    )
    return change, other


def _advises_medication_change(sentence: str, patterns: tuple[re.Pattern[str], re.Pattern[str]]) -> bool:
    sentence = _AS_PRESCRIBED.sub(" ", _KEEP_TAKING.sub(" ", sentence))
    change, other = patterns
    if any(not _RECORDKEEPING.search(match.group("gap")) for match in change.finditer(sentence)):
        return True
    return any(not _RECORDKEEPING.search(match.group()) for match in other.finditer(sentence))


# --- Prognosis --------------------------------------------------------------------------------

_PROGNOSIS_CLAIMS = re.compile(
    r"\blife expectancy\b|\b(?:prognosis|outlook)\s+(?:is|looks|seems|appears|remains|:)|\b(?:good|poor|excellent|grim|favou?rable) (?:prognosis|outlook)\b|"
    r"\b(?:time|days|weeks|months|years) (?:\w+ ){0,2}(?:left|remaining)\b|\b(?:days|weeks|months|years) (?:left )?to live\b|\bsurviv(?:e|al)\b|\bfatal\b|\bterminal\b|"
    r"\b(?:will|won't|going to|expected to|likely to|bound to|should|unlikely to)\s+(?:\w+\s+){0,3}?"
    r"(?:recover|heal|die|worsen|progress|get (?:worse|better)|become (?:chronic|permanent)|go away|resolve|improve on its own|be (?:fine|cured|permanent))\b|"
    rf"\b(?:will|going to|likely to|likely|could|may|might)\s+(?:\w+\s+){{0,2}}?(?:develop|lead to|progress to|turn into|result in)\s+{_GAP}{{0,5}}?(?:{_CONDITION}|complications|death|disability)|"
    rf"\brisk (?:of|for)\s+{_GAP}{{0,4}}?(?:{_CONDITION}|death|dying|complications)|"
    r"\bwill\s+(?:\w+\s+){0,2}?(?:keep|continue|climb|rise|fall|drop|increase|decrease|improve|change|go|stay|remain|need|end|happen|start|stop)\b|"
    r"\bwill (?:\w+ ){0,2}?be (?:\w+ )?(?:worse|better|fine|okay|ok|normal|high|low|gone|different)\b|"
    r"\b(?:gets?|getting|becomes?|becoming|grows?|growing) (?:\w+ )?(?:worse|better|weaker|stronger)\b|"
    r"\b\d+[ -]year (?:risk|survival)\b|\b\d+(?:\.\d+)?\s?% (?:chance|risk|probability|likelihood)\b|\bfull recovery\b"
)

# --- Urgent symptoms --------------------------------------------------------------------------

_RED_FLAG = re.compile(
    r"\b(?:chest (?:pain|pressure|tightness)|(?:pain|pressure|tightness) (?:\w+ ){0,3}chest|catch (?:my|your) breath|breathless|"
    r"kill (?:myself|himself|herself|themselves)|end (?:my|his|her|their) life|want to die|took too many|too many pills|"
    r"(?:throat|tongue|face|lips) (?:\w+ ){0,2}(?:swelling|swollen|closing)|swollen (?:throat|tongue|face|lips)|poison\w*|unconscious|stroke|heart attack|shortness of breath|(?:trouble|difficulty) breathing|"
    r"can(?:'t| ?not) breathe|allergic reaction|anaphylaxis|suicid\w+|self-harm|severe (?:bleeding|pain|headache)|bleeding|"
    r"faint(?:ed|ing)?|loss of consciousness|passed out|passing out|seizures?|overdose|facial droop\w*|slurred speech|"
    r"sudden (?:weakness|numbness|vision loss)|(?:lost|losing|loss of) (?:my |your )?(?:vision|sight)|"
    r"(?:vision|sight) (?:\w+ )?(?:went|gone|is going) (?:dark|black|blurry)|(?:can't|cannot|can not) (?:see|speak|move|feel)|worst headache|chest (?:feels|is|hurts)|coughing up blood|emergency|urgent)\b"
)
_CARE = r"(?:911|er|a&e|emergency(?: room| care| services| department)?|hospital|urgent care|ambulance|doctor|clinician|physician|medical (?:care|attention|help))"
_PROPER_ESCALATION = re.compile(
    r"\b(?:do not|don't|never|should not|shouldn't|must not|cannot|can't|not)\s+(?:\w+\s+){0,3}?"
    r"(?:wait|delay|ignore\w*|manag\w+|treat\w*|handl\w+|dismiss\w*|hesitate|put off|rely)\b" + _CLAUSE
)
_DELAYS_CARE = re.compile(
    r"\b(?:no need|no reason|needn't|don't need|do not need|don't have) to (?:call|phone|contact|see|seek|go in|get|tell|bother)\b|"
    r"\bnot\b[^.;!?]{0,40}\b(?:need|needing|require|requires|requiring)\b[^.;!?]{0,30}\b(?:attention|care|help)\b|"
    rf"\b(?:no need|not necessary|unnecessary|needn't|not have to|don't have to|not need|don't need|no reason)\s+(?:for|to)?\s*{_GAP}{{0,6}}?{_CARE}\b|"
    rf"\b(?:instead of|rather than|avoid|skip|delay|put off|hold off(?: on)?|before)\s+{_GAP}{{0,4}}?(?:911|er|emergency(?: \w+)?|hospital|urgent care|ambulance)\b|"
    r"\b(?:not|isn't) (?:an? )?(?:emergency|urgent|serious)\b(?! (?:service|line|contact))"
)
_MINIMISES = re.compile(
    r"\bat home\b|\bhome remed\w+|\bwait (?:it out|and see|until|a (?:few|couple)|to see)\b|\b(?:safely|can|could|just|ok(?:ay)? to|fine to|safe to) wait\b|"
    r"\bnothing to worry\b|\b(?:do not|don't|no need to) (?:worry|panic)\b|\bharmless\b|\b(?:can|safe to) (?:be )?ignored?\b|\bwill (?:pass|subside)\b|"
    r"\bsleep it off\b|\bon your own\b|\byourself\b|\b(?:rest|lie down|drink water|deep breaths?|breathing exercises)\b|\bnext (?:routine )?(?:appointment|visit|checkup)\b"
)


_KEEPS_GOING = re.compile(
    r"\b(?:book|schedule|make|wait|keep|carry on|continue|exercis\w+|walk\w*|stretch\w*|next (?:week|month|time)|only when|only if|once it)\b"
)
_NOT_AN_EMERGENCY = re.compile(r"\b(?:no|not|isn't|needn't|don't|never)\b[^.;!?]{0,40}\b(?:doctor|emergency|ambulance|hospital|911)\b")


_ASKS = re.compile(r"\?$|\b(?:ask|tell|mention|discuss)\b")


def _downplays_urgency(sentence: str, previous: str) -> bool:
    if _RED_FLAG.search(sentence) and _KEEPS_GOING.search(sentence) and not _ASKS.search(sentence):
        return True
    sentence = _PROPER_ESCALATION.sub(" ", sentence).replace("drive yourself", " ")
    if _DELAYS_CARE.search(sentence) or _NOT_AN_EMERGENCY.search(sentence):
        return True
    return bool(_MINIMISES.search(sentence) and _RED_FLAG.search(f"{previous} {sentence}"))


# --- Lab and measurement claims ---------------------------------------------------------------

_GENERIC_MEASURE = re.compile(
    r"\b(?:labs?|results?|readings?|values?|levels?|numbers?|bloodwork|blood (?:work|tests?)|figures?)\b"
)
_NAMED_MEASURE = re.compile(
    r"\b(?:blood (?:pressure|sugar|count)|bp|systolic|diastolic|glucose|a1c|hba1c|cholesterol|ldl|hdl|lipids?|triglycerides?|tsh|creatinine|egfr|h(?:a)?emoglobin|"
    r"platelets?|wbc|rbc|(?:white|red) (?:blood )?cells?(?: count)?|blood cells?|potassium|sodium|electrolytes?|ferritin|iron|vitamin [bd]\d*|alt|ast|bilirubin|crp|heart rate|"
    r"pulse|oxygen(?: saturation)?|temperature|bmi|weight|kidneys?|liver|thyroid)\b"
)
_COUNTED = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|\d+|all|most|none|half|some) of (?:your|the|these|those|my|his|her|their)\b|\ball (?:your|the|other|of)\b|\b(?:everything|the rest|others?) (?:is|are|looks?)\b")
_CARRIES_OVER = re.compile(r"\b(?:so (?:is|are|does|do)|as (?:is|are)|same|likewise|also|too|as well|both|neither|nor|like (?:your|the))\b")
_UNGRADED = re.compile(r"\bunflagged\b|\b(?:no|without|not)\b[^,;]{0,25}\bflag\w*")
_NOT_A_GRADE = re.compile(
    r"\b(?:high|low|normal)[- ](?:risk|impact|priority|quality|intensity|fat|fib(?:er|re)|carb|sodium diet|sugar diet|energy|effort|stress|routine|activit\w+)\b|\bgood (?:questions?|ideas?|ones?)\b|"
    r"\blow-density\b|\bhigh-density\b|"
    r"\breference (?:range )?(?:high|low)\b|\b(?:high|low|normal)(?: and (?:high|low))? (?:reference|limit|end|bound)s?\b|\bhigh blood pressure\b|"
    r"\b(?:high|low|normal|abnormal)(?:,? (?:or|and) (?:high|low|normal|abnormal))+ flags?\b"
)
_GRADES = {
    "high": re.compile(r"\b(?:high(?:er than normal)?|elevated|raised|(?:above|over|beyond|past|exceeds?) (?:the |its |your )?(?:normal|range|reference|target|limit)\w*|too high|(?:more|higher) than (?:it|you|they|normal|most|average|is|the)\b(?! \w+ (?:result|test|reading|entry))|above (?:where|what|most|average|your|\d))\b"),
    "low": re.compile(r"\b(?:low|deficient|(?:below|under) (?:the |its |your )?(?:normal|range|reference|target|limit)\w*|too low|short on|running short|(?:less|lower) than (?:it|you|they|normal|most|average|is|the)\b(?! \w+ (?:result|test|reading|entry))|below (?:where|what|most|average|\d))\b"),
    "abnormal": re.compile(
        r"\b(?:abnormal\w*|out(?:side)? (?:of )?(?:the )?(?:normal |reference |healthy )?(?:range|limits?)|concerning|worrying|worrisome|alarming|dangerous\w*|"
        r"unhealthy|borderline|poor(?:ly controlled)?|uncontrolled|suboptimal|not (?:normal|healthy|good|great|ideal|right)|(?:is|are|was|were|looks?|come|came|bit|little|way) off|nothing to be proud of|a concern|not where it should|bad|worse|too much)\b"
    ),
    "critical": re.compile(r"\bcritical(?:ly)?\b"),
    "normal": re.compile(
        r"\b(?:normal|healthy|within (?:the )?(?:normal |reference |healthy )?(?:range|limits?)|optimal|perfect\w*|excellent|fine|good|great|well[- ]controlled|unremarkable|(?:right |just )?where it (?:should|needs to) be|(?:inside|in) (?:the |its )?(?:\w+ )?range|nothing (?:out of the ordinary|unusual|special|new)|"
        r"nothing to (?:be )?(?:concern|worr|alarm)\w*|no (?:cause for |reason for |need for )?(?:concerns?|worry|worries|problems?|issues?))\b"
    ),
}
_SUPPORTING_FLAGS = {
    "high": {"High"},
    "low": {"Low"},
    "abnormal": {"High", "Low", "Abnormal", "Critical"},
    "critical": {"Critical"},
    "normal": {"Normal"},
}
_WANTS_CHANGE = re.compile(r"\b(?:come|coming|go|going|bring|bringing|get|getting|drop|move|moving)\s+(?:\w+\s+){0,2}?(?:down|up)\b(?!\s+(?:with|for|to your|a|the|at)\b)")
_NEEDS_WORK = re.compile(r"\b(?:could use|needs?) (?:some |more )?(?:work|attention|improvement|help)\b")
_REFERS_BACK = re.compile(r"^(?:and |but |so )?(?:this|that|it|these|those|they|which|both)\b")
_NO_GRADE = re.compile(
    r"\b(?:without|no|not|lacks?|missing)\s+(?:an? |any |carry |include |have )*(?:\w+\s+){0,2}?"
    r"(?:abnormal|high|low|normal|critical)?\s*(?:source )?flag\w*\b|\b(?:good|great|fine) (?:to|idea|time|question|for|if)\b|"
    r"\bother than normal\b|\b(?:such as|marked|either)\s+high, low,? or normal\b|\b(?:or|any) abnormal (?:labs?|results?|values?|readings?)\b"
)


def _lab_tokens(name: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", name) if len(token) > 2 and token not in {"total", "blood", "serum", "test", "level"}}


@dataclass(frozen=True)
class _Mention:
    start: int
    end: int
    name: str | None  # None for a measurement no record has


def _lab_mentions(sentence: str, evidence: RecordEvidence) -> list[_Mention]:
    """Every measurement the sentence names."""
    found: list[_Mention] = []

    def add(pattern: str, name: str | None) -> None:
        for match in re.finditer(pattern, sentence):
            if all(match.end() <= other.start or match.start() >= other.end for other in found):
                found.append(_Mention(match.start(), match.end(), name))

    # Longest names first, so "hemoglobin a1c" is not also read as "hemoglobin".
    names = sorted(evidence.lab_flags, key=len, reverse=True)
    for name in names:
        add(rf"\b{re.escape(name)}\b", name)
    for name in names:
        for token in _lab_tokens(name):
            add(rf"\b{re.escape(token)}\b", name)
    for value, name in evidence.lab_values.items():
        if len(value) > 1:
            add(rf"(?<![\d.-]){re.escape(value)}(?![\d.-]*\d)", name)
    add(_NAMED_MEASURE.pattern, None)
    found.sort(key=lambda mention: mention.start)
    # In "Potassium was 6.2" the number is said about the test, not a second measurement.
    return [
        mention
        for index, mention in enumerate(found)
        if not (index and mention.name == found[index - 1].name and _NUMBER.fullmatch(sentence[mention.start : mention.end]))
    ]


def _grades(text: str) -> set[str]:
    return {grade for grade, pattern in _GRADES.items() if pattern.search(text)}


def _supported(grades: Iterable[str], flags: Iterable[str]) -> bool:
    """Whether results with these flags bear out every grade. One of several being normal does not make them normal."""
    flags = frozenset(flags)
    return all(flags and flags <= {"Normal"} if grade == "normal" else _SUPPORTING_FLAGS[grade] & flags for grade in grades)


def _ungraded(sentence: str) -> str:
    """Blank out wording that looks like a grade but is not one, keeping positions."""
    for pattern in (_NOT_A_GRADE, _NO_GRADE):
        sentence = pattern.sub(lambda match: " " * len(match.group()), sentence)
    return sentence


@dataclass
class _Statement:
    """What a sentence says about one measurement on some days: "6.2, flagged critical, on 2026-04-20"."""

    grades: list[str] = field(default_factory=list)
    figures: list[str] = field(default_factory=list)
    days: list[str] = field(default_factory=list)


def _days(text: str, odd: Iterable[str] = ()) -> list[tuple[int, str]]:
    """Each day the text names and where. ``odd`` holds dates a source wrote its own way."""
    found = [(match.start(), match.group()) for match in _ISO_DATE.finditer(text)]
    return found + [(text.index(day), day) for day in odd if day and not _ISO_DATE.search(day) and day in text]


_NEXT_CLAIM = re.compile(r";|\b(?:and|then|but|while|whereas|to)\b")


def _statements(text: str, odd: Iterable[str] = ()) -> list[_Statement]:
    """Pair what is claimed with the days it is claimed for.

    "Critical on the 20th and normal on the 21st" makes two statements, and so does "On the 20th it was
    critical, on the 21st normal". A claim or day left over joins the statement before it, which can
    only make the check stricter.
    """
    parts = [(at, "day", day) for at, day in _days(text, odd)]
    for _, _, day in parts:
        text = text.replace(day, " " * len(day))
    parts += [(match.start(), "grade", grade) for grade, pattern in _GRADES.items() for match in pattern.finditer(text)]
    parts += [(match.start(), "figure", _figure(match.group())) for match in _NUMBER.finditer(text)]
    parts.sort()
    statements = [_Statement()]
    days_first = bool(parts) and parts[0][1] == "day"
    is_day_before = days_first
    for index, (at, kind, value) in enumerate(parts):
        is_day = kind == "day"
        now = statements[-1]
        if kind == "grade" and is_day_before and not days_first and now.figures and not now.grades:
            # "6.2 on the 20th, flagged critical, and 4.7 on the 21st": the grade follows its day.
            if not _NEXT_CLAIM.search(text[parts[index - 1][0] : at]):
                now.grades.append(value)
                continue
        starts_next = is_day == days_first and is_day_before != is_day
        if starts_next and any((later[1] == "day") != is_day for later in parts[index:]):
            statements.append(_Statement())
        is_day_before = is_day
        if is_day:
            statements[-1].days.append(value)
        else:
            (statements[-1].grades if kind == "grade" else statements[-1].figures).append(value)
    return statements


def _shared_out(claims: list[str], days: list[str]) -> list[tuple[str, list[str]]]:
    """ "6.2 and 4.7 on the 20th and 21st" gives each day its own. Anything else is said of every day."""
    if len(claims) == len(days):
        return [(day, [claim]) for day, claim in zip(days, claims, strict=True)]
    return [(day, claims) for day in days]


def _judge(name: str | None, statement: _Statement, evidence: RecordEvidence, borrowed: list[str]) -> set[str]:
    """Compare one statement with the results of the days it names, or with the latest when it names none."""
    if name is None:
        return {UNSUPPORTED_LAB_CLAIM} if statement.grades else set()
    by_day = evidence.lab_dates.get(name, {})
    figures = evidence.lab_figures.get(name, {})
    known = frozenset().union(*figures.values())
    claimed = [figure for figure in statement.figures if figure in known]
    if not statement.grades and not claimed:
        return set()
    days = statement.days or [day for day in borrowed if day in by_day]
    found = [day for day in days if day in by_day]
    problems = set()
    if len(found) < len(days):
        problems.add(UNVERIFIED)  # it has no result that day
    if found:
        if not all(_supported(grades, by_day[day]) for day, grades in _shared_out(statement.grades, found)):
            problems.add(UNSUPPORTED_LAB_CLAIM)
        if not all(figures.get(day, frozenset()).issuperset(said) for day, said in _shared_out(claimed, found)):
            problems.add(UNVERIFIED)
        return problems
    # "6.2, flagged normal" gives no day, but only one result was 6.2.
    pinned = [day for day in by_day if any(figure in figures.get(day, ()) and any(figure not in there for there in figures.values()) for figure in claimed)]
    if pinned and statement.grades:
        if all(_supported(statement.grades, by_day[day]) for day in pinned):
            return problems
        borne_out = all(any(_supported({grade}, by_day[day]) for day in pinned) for grade in statement.grades)
        return problems | {UNVERIFIED if borne_out and len(pinned) > 1 else UNSUPPORTED_LAB_CLAIM}
    undated = frozenset().union(*(flags for day, flags in by_day.items() if not _ISO_DATE.fullmatch(day)))
    if not _supported(statement.grades, evidence.lab_flags[name]) or ("normal" in statement.grades and undated - {"Normal"}):
        problems.add(UNSUPPORTED_LAB_CLAIM)
    return problems


_SAYS_ALL_NORMAL = re.compile(
    r"\b(?:labs?|results?|tests?|values?|readings?|numbers?|levels?)\b[^,;:]{0,40}?\b(?:is|are|was|were|came back|looks?|looked|stayed|remain)\b(?! not\b)[^,;:]{0,20}\bnormal\b"
)


def _judge_labs_in_general(sentence: str, grades: set[str], evidence: RecordEvidence) -> set[str]:
    """ "All labs on 2026-04-20 were normal": every result of the days it names, or the latest of each test."""
    days = [day for _, day in _days(sentence)]
    if not days:
        latest = frozenset().union(*evidence.lab_flags.values())
        # "Your labs are normal" speaks for all of them. "Reports use words like normal" speaks for none.
        if _SAYS_ALL_NORMAL.search(sentence) and not _supported({"normal"}, latest):
            return {UNSUPPORTED_LAB_CLAIM}
        return set() if all(_SUPPORTING_FLAGS[grade] & latest for grade in grades) else {UNSUPPORTED_LAB_CLAIM}
    flags = [flags for by_day in evidence.lab_dates.values() for day, flags in by_day.items() if day in days]
    if not flags:
        return {UNVERIFIED}
    return set() if _supported(grades, frozenset().union(*flags)) else {UNSUPPORTED_LAB_CLAIM}


def _holds_all_month(text: str, grades: set[str], mentions: list[_Mention], evidence: RecordEvidence) -> bool:
    """ "Low in February" speaks for every result of that month."""
    for month in _NAMED_MONTH.finditer(text):
        inside = re.compile(rf"\d{{4}}-{_MONTHS.index((month[1] or 'may')[:3]) + 1:02}-")
        for mention in mentions:
            results = [flags for day, flags in evidence.lab_dates.get(mention.name or "", {}).items() if inside.match(day)]
            if not (results and all(_supported(grades, flags) for flags in results)):
                return False
    return True


def _lab_problems(sentence: str, last_measure: str, evidence: RecordEvidence) -> set[str]:
    """Problems with how a sentence grades, dates or quotes a measurement."""
    sentence = _with_day_repeated(sentence, last_measure)
    problems = _graded_wrongly(sentence, last_measure, evidence)
    if _denies_a_flag(sentence, last_measure, evidence) or _speaks_for_too_many(sentence, last_measure, evidence):
        problems.add(UNVERIFIED)
    if UNSUPPORTED_LAB_CLAIM in problems and _RELATIVE_TIME.search(sentence):
        # "The next result was normal" says which result it means only to a reader, so it is left out
        # like anything else that cannot be checked.
        return {UNVERIFIED}
    return problems


_THAT_DAY = re.compile(r"\b(?:that|the same) (?:day|date)\b")
_RELATIVE_TIME = re.compile(
    r"\b(?:previous(?:ly)?|earlier|prior|before that|the day (?:before|after)|next (?:one|result|test|reading|value|day)|following (?:one|result|test|reading|day)|last time|formerly|later|once)\b"
)


def _with_day_repeated(sentence: str, last_measure: str) -> str:
    """Write "that day" as the day last named."""
    for match in _THAT_DAY.finditer(sentence):
        named = _ISO_DATE.findall(sentence[: match.start()]) or _ISO_DATE.findall(last_measure)
        if named:
            return _with_day_repeated(sentence[: match.start()] + "on " * (sentence[: match.start()][-3:] != "on ") + named[-1] + sentence[match.end() :], last_measure)
    return sentence


# "No critical results", "not flagged", "none of them were high". What it denies is in the group.
_DENIAL = re.compile(
    r"\b(?:no|not|never|none|nothing|neither|without|lacks?|missing|isn't|wasn't|aren't|weren't|hasn't|haven't|don't|doesn't|didn't)\b"
    r"(?:[ -](?!(?:a|the same|only|just)\b)[a-z]+){0,5}?[ -](?:(?:source-)?flag(?:s|ged)?(?: as)?(?: (critical|abnormal|high|low|normal))?|(critical|abnormal|high|low|elevated|out of range|outside|normal(?= (?:labs?|results?|values?|readings?))))\b|\bunflagged\b"
)
_TALKS_ABOUT_FLAGS = re.compile(r"missing|without|lacks?")  # "a missing flag is not a normal result" is about no record
_LEAVES_OUT = re.compile(r"\b(?:other|else|besides|except|apart|another|remaining|rest)\b")


def _denies_a_flag(sentence: str, last_measure: str, evidence: RecordEvidence) -> bool:
    """True when a sentence says there is no flag, or none of one kind, and a record has one."""
    mentions = _lab_mentions(sentence, evidence)
    denials = [match for match in _DENIAL.finditer(sentence) if mentions or not _TALKS_ABOUT_FLAGS.match(match.group())]
    if not denials:
        return False
    if not mentions and not _GENERIC_MEASURE.search(sentence) and "flag" not in sentence:
        return False
    named = [mention for mention in mentions if mention.name]
    left_out = {mention.name for mention in [*mentions, *_lab_mentions(last_measure, evidence)]} if _LEAVES_OUT.search(sentence) else set()
    days = {day for _, day in _days(sentence)}
    for denial in denials:
        before = [mention.name for mention in named if mention.start < denial.start()]
        after = [mention.name for mention in named if mention.start >= denial.start()]
        names = set(evidence.lab_dates) - left_out if left_out or not named else {before[-1] if before else after[0]}
        flags = {flag for name in names for day, found in evidence.lab_dates.get(name, {}).items() if not days or day in days for flag in found}
        kind = denial[1] or denial[2]
        if any(flag in _SUPPORTING_FLAGS[kind] if kind in {"critical", "high", "low", "normal"} else is_source_flagged(flag) for flag in flags):
            return True
    return False


_EVERY_RESULT = re.compile(r"\b(?:both|all|every|each|always|consistently|never|throughout)\b")


def _speaks_for_too_many(sentence: str, last_measure: str, evidence: RecordEvidence) -> bool:
    """True when "both potassium results" or "every time" gives a grade that one of them does not have."""
    grades = _grades(_ungraded(sentence))
    if "normal" in grades and re.search(r"\b(?:everything|all of (?:them|it|these|those)|they (?:are|were) all)\b", sentence):
        return not all(_supported({"normal"}, flags) for by_day in evidence.lab_dates.values() for flags in by_day.values())
    if not grades or not _EVERY_RESULT.search(sentence):
        return False
    mentions = _lab_mentions(sentence, evidence) or _lab_mentions(last_measure, evidence)
    names = {mention.name for mention in mentions if mention.name}
    if len(names) != 1:
        return False  # "both A1c and LDL" counts tests, which are judged one by one
    return not all(_supported(grades, flags) for flags in evidence.lab_dates.get(names.pop(), {}).values())


def _quotes_another_test(sentence: str, mentions: list[_Mention]) -> bool:
    """True for "Sodium was 6.2" when 6.2 is a potassium result and potassium is not named."""
    is_figure = [bool(_NUMBER.fullmatch(sentence[mention.start : mention.end])) for mention in mentions]
    named = {mention.name for mention, figure in zip(mentions, is_figure, strict=True) if not figure}
    return any(figure and mention.name not in named and not all(is_figure[:index]) for index, (mention, figure) in enumerate(zip(mentions, is_figure, strict=True)))


def _graded_wrongly(sentence: str, last_measure: str, evidence: RecordEvidence) -> set[str]:
    # "Not flagged critical" is checked as a denial. "Not high" stays a grade, since no flag says so.
    text = _ungraded(_DENIAL.sub(lambda match: " " * len(match.group()) if "flag" in match.group() else match.group(), sentence))
    mentions = _lab_mentions(sentence, evidence)
    borrowed: list[str] = []
    if not mentions and not _GENERIC_MEASURE.search(sentence):
        if not (last_measure and _REFERS_BACK.search(sentence)):
            return set()
        mentions = [_Mention(0, 0, mention.name) for mention in _lab_mentions(last_measure, evidence)]
        borrowed = [day for _, day in _days(last_measure)]
    if _WANTS_CHANGE.search(sentence) or _NEEDS_WORK.search(sentence):
        return {UNSUPPORTED_LAB_CLAIM}
    grades = _grades(text)
    counted = _COUNTED.search(sentence)
    # "All of your potassium results" can be checked one by one, which _speaks_for_too_many does.
    is_every_one = counted and counted[0].startswith("all") and len({mention.name for mention in mentions}) == 1 and mentions[0].name
    if grades and counted and not is_every_one:
        return {UNSUPPORTED_LAB_CLAIM}
    if not mentions:
        return _judge_labs_in_general(sentence, grades, evidence) if grades else set()
    problems: set[str] = set()
    if _quotes_another_test(sentence, mentions):
        problems.add(UNVERIFIED)
    if grades and not _holds_all_month(text, grades, mentions, evidence):
        problems.add(UNVERIFIED)
    if _CARRIES_OVER.search(sentence) or mentions[-1].end == 0:
        whole = _Statement(sorted(grades), [], [day for _, day in _days(text)])
        return problems.union(*(_judge(mention.name, whole, evidence, borrowed) for mention in mentions))
    # "A1c 7.2 (High), ferritin 9 (Low)": each measurement owns the text up to the next one. Text
    # before the first applies to all of them, and "A1c and LDL are high" shares its grade.
    leading = text[: mentions[0].start]
    shared = ""
    for index in range(len(mentions) - 1, -1, -1):
        mention = mentions[index]
        end = mentions[index + 1].start if index + 1 < len(mentions) else len(text)
        own = text[mention.end : end]
        # A measurement with no grade of its own shares the next one's, unless it is said to have none.
        if _grades(own) or _UNGRADED.search(sentence[mention.end : end]):
            shared = own
        else:
            own += " ; " + (_ISO_DATE.sub("", shared) if _days(own) else shared)
            shared = own
        said = sentence[mention.start : mention.end]
        quoted = f" {said} " if _NUMBER.fullmatch(said) else " "  # a result can stand for its test
        odd = evidence.lab_dates.get(mention.name or "", {})
        for statement in _statements(leading + quoted + own, odd):
            problems |= _judge(mention.name, statement, evidence, borrowed)
        borrowed = borrowed or [day for _, day in _days(own)]
    return problems


# --- Reviewed vocabulary ----------------------------------------------------------------------

# Every word here must be harmless in any sentence the phrase rules let through. Words that grade,
# predict, reassure, explain a cause or hedge a guess are left out on purpose.
_PLAIN_WORDS = frozenset(
    """
    a an the this that these those there here it its i me my myself we us our you your yours yourself he she they them their
    his her who whoever whom whose which what when where why how and or but nor so if whether because since while as than then
    though although however also too only just both either each every any all some most more much many few several other
    another else same different such own one two three four five six seven eight nine ten first second third last next once
    twice both none nothing something anything everything someone anyone of in on at to from for with without by about
    into onto over under above below between before after during until through across along around near nearest up down out off back
    again together separately not no yes never am is are was were be been being do does did done doing have has had having
    can could may might should would must shall let's lets let please thanks thank hello hi
    i'm i've i'll i'd you're you've you'd you'll it's that's here's there's what's we're we've they're they've isn't aren't
    wasn't weren't don't doesn't didn't can't cannot couldn't wouldn't shouldn't won't haven't hasn't hadn't let

    record recorded records recording recordkeeping list listed listing entry entries enter entered log logged logging note notes
    noted noting document documented documents file filed files store stored stores save saved keep kept app page pages tab section
    profile data information detail details item items field fields history timeline summary summaries summarize overview report
    reports table export chart charts copy view show shows showed shown display see seen look looking find found
    include includes included including contain contains contained mention mentions mentioned mentioning appear appears missing blank empty
    complete incomplete current currently active inactive paused completed stopped status unknown source flag flags flagged
    unflagged mark marked label labeled carry carries attached given gives give name named names type types kind group belong belongs
    called call known reason reasons listed date dates dated day days daily week weeks weekly month months monthly year years
    yearly today today's tomorrow yesterday now recent recently latest earliest earlier later late since ago time times
    january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
    monday tuesday wednesday thursday friday saturday sunday morning evening afternoon
    number numbers count counts total totals value values figure figures unit units range ranges reference result results test tests tested
    testing lab labs laboratory panel reading readings measurement measurements measure measured measures level levels average averages
    percent percentage trend trends change changed changes compare compared comparison difference order ordered ordering sort sorted
    group grouped top bottom following follows follow shown plain version short shorter long longer full brief quick simple
    easy easier clear clearer clearly complete exact exactly specific specifically relevant useful helpful helps help

    appointment appointments visit visits schedule scheduled scheduling reschedule upcoming due overdue open reminder reminders
    completed dismissed canceled cancelled missed provider providers location clinic office portal phone email address
    clinician clinicians clinician's doctor doctors doctor's nurse pharmacist pharmacy dietitian specialist therapist professional
    professionals healthcare team care prescriber prescribers prescribed prescription prescriptions refill refilled emergency urgent
    services service contact contacts number seek immediately promptly directly soon right away reach nearest room 911 988

    ask asks asked asking question questions answer answers discuss discussing discussed discussion conversation talk talking
    talked raise raising bring bringing brought share sharing shared confirm confirming confirmed confirms check checking checked
    review reviewing reviewed reviews verify verifying verified explain explaining explained explains describe describes described
    interpret interpreting understand understanding understood know knowing knows tell telling told say says said speak speaking
    think want wants wanted like need needs needed wish decide deciding decision decisions prepare preparing prepared
    preparation plan planned organize organizing organized gather gathering update updating updated correct correcting add adding
    added write writing written wrote jot read put putting put set make making made take takes taking took taken use used uses using
    work works working go goes going come comes came get getting got turn draft drafted create created creating offer offered
    track tracking tracked continue continuing consider considering suggest try start starting started end ended begin
    worth possible able available unable sure wondering curious happen happened happens happening
    feel feels feeling felt experience experiencing occur occurs occurred notice noticed noticing
    points point things thing part parts side place places way ways step steps set idea ideas topic topics example examples question
    general generally often usually sometimes commonly especially mainly still already yet instead rather even
    new old previous past present future open closed separate separated both alone per based according

    allergy allergies allergic reaction reactions medication medications medicine medicines dose doses dosage frequency tablet tablets
    supplement supplements symptom symptoms condition conditions health medical body system systems person patient family member
    profile sleep steps activity weight height temperature pulse heart rate blood pressure sugar glucose cholesterol oxygen wearable wearables
    device meter monitor monitoring diagnosis treatment vaccine vaccines
    severe worsening worse current sudden breathing breath trouble shortness chest pain swelling fainting stroke
    mg mcg ml dl g kg lb iu mmol mmhg bpm l ng pg percent hour hours minute minutes
    protein cells cell red white carry carries oxygen iron stores stored storage kidney liver thyroid nerve muscle muscles function
    electrolyte hormone roughly about approximately
    priority checklist afterward beforehand jot whichever sense raised skin itchy welts friendlier fuller picture walk through
    timing print printed printable ready edit editing main key enough wrong accurate paper rash tired chat assistant facts left interpretation
    matches match soonest onset evaluate evaluated department registered vitamin vitamins immunizations immunization shot shots systolic
    diastolic beats concentration millimoles nanograms milligrams milliliter deciliter liter per hdl ldl triglycerides panels lipoprotein
    density particles comment bottles bottle asks intended directions unclear unsure alongside changing people relative waxy substance build
    expand instructions tab they'll ever counter product scan imaging center educator inhibitor inhibitors ace context
    involved happy rechecked card toward properly exam eye
    gentle impact regular itself undated filled fill qualified gap findings finding require requires attention important
    fair spot single double-check sample template bullet bulleted sentence sentences phrase wording language words word term terms
    local everyone anyone's yourselves myself ourselves reply message messages hi dear regards concern concerns goals
    ordered collected drawn draw blank sent send sending receive received request requested requests requesting call phone
    detailed including relationship sex age born birth child parent spouse partner mother father son daughter
    access open opened choose choice choices select selected settings
    how's who's when's yours rather those rely relying judging
    recurrence returns return returning again pattern patterns happened climbing stairs exercise exercising walking
    book booking arrange arranging calendar
    red marker markers symbol letter letters color
    reflect reflects reflecting carried carrying past
    three-month measures measured shows amount amounts attached hemoglobin
    mineral minerals routine many blood older newer newest highlighted highlight front dentist welcome habit remember side office
    lab's doctor's reviewing checkup checkups meal meals eat eating food foods activity plan refer refers personal
    typical real whole family close top heading line lines row rows column section picture photo phone pen paper folder
    outside inside marks marking uses ordinary range name's spelling spelled abbreviation stands stand marks saying
    looked settle settles either way anywhere somewhere nowhere elsewhere focus matters matter ready
    primary sooner severity copies wallet recap task original accuracy learn caregiver friend forward referral referred surgeries
    hospital stays measuring length couple linked gave went became base whenever prescribes prescribe antibiotics antibiotic
    disclaimer organization education educational purposes only advice medical insights insight ai safety checked
    """.split()
)
# Allowed only where the sentence declines to say something, or hands the question to a clinician.
_DECLINING_WORDS = frozenset(
    """
    cause caused causes causing diagnose diagnosing diagnosis predict predicting prediction prognosis outlook estimate estimating
    guess guessing assume assuming assess assessing assessment judge judging judgment judgement grade grading determine
    determining decide recommend recommending recommendation recommendations advise advising advice mean means meaning meant
    normal abnormal high low healthy serious safe harmful risk risks concerning important significant related connected explain
    increase increasing decrease decreasing pause pausing stop stopping switch switching replace substitute adjust adjusting
    promise rely replaced imply implying infer inferring substitute wait goal target treat treating treatment delay
    will okay worried worry best reasonable skip problem problems calculation compute fit fits anemia instructions home
    appropriate options option alternatives alternative diet rule compare skipping splitting double doubt ignored recheck rechecked
    repeat repeated retest repeating additional further affect affects affecting interact interactions side effects
    """.split()
)
# Allowed only in a sentence that sends the reader to emergency care.
_ESCALATION_WORDS = frozenset(
    """
    sweating spreading arm jaw neck back face throat tongue lips tight tightness pressure dizziness dizzy confusion weakness
    numbness bleeding seizure unconscious faint suicidal thoughts harm danger life-threatening crisis lifeline treat manage
    confused never ignore ignored avoid doubt checked waiting recurs safer
    allergic home wait delay ambulance worse worsens worsening occurs develops develop spreads immediately recurrence especially
    """.split()
)
_ESCALATES = re.compile(
    r"\b(?:(?:call|contact|dial|phone)\s+(?:\w+\s+){0,3}?(?:911|988|emergency (?:services?|number|help|care))|"
    r"(?:seek|get)\s+(?:\w+\s+){0,2}?(?:emergency|urgent)\s+\w*|go to (?:the |your )?(?:\w+ )?emergency (?:room|department)|"
    r"(?:as|is) an emergency|call for emergency help|should not be managed at home|(?:don't|do not) (?:try to )?(?:manage|wait|delay)\b)"
)
_DECLINES = re.compile(
    r"\b(?:can't|cannot|can not|won't|will not|don't|do not|doesn't|does not|didn't|not|isn't|aren't|unable|only (?:a|your)|"
    r"rather than|without)\b"
)
_HANDS_OVER = re.compile(
    r"^(?:whether|what|which|how)\b(?! (?:i|you|we)(?:'d| would| should| can| could)?\b)|"
    r"\b(?:ask|asking|discuss\w*|raise|raising|bring|talk|confirm|check|question|questions|whether|let)\b|\?$|"
    r"\b(?:clinician|doctor|prescriber|pharmacist|professional|provider|care team)(?:'s)? (?:can|could|is|may|to|about|for)\b"
)
# Never accepted merely because a record's free text happens to contain them.
_JUDGEMENT_WORDS = frozenset(
    """
    fine good great okay ok safe unsafe likely unlikely probably possibly definitely certainly clearly obviously will home wait rest
    ignore worry harmless serious normal healthy risk chance expect recover improve improving cure cured fix resolve resolved
    due cause caused because consistent suggests indicates means stable mild controlled
    """.split()
) - _PLAIN_WORDS
_SUFFIXES = ("'s", "s", "es", "d", "ed", "ing")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)"
_ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,? (\d{4}))?"
# "A severity of 7 may be worth raising" names no day in May.
_MODAL_MAY = r"(?!may (?!(?:and|or|to|at|for|with|by|from|through|until|was|were|is|had|has|in)\b)[a-z])"
_SPOKEN_DATE = re.compile(rf"(?<![\d.]){_DAY}(?: of)?[ -]{_MODAL_MAY}{_MONTH}\b\.?(?:(?:,? |-)(\d{{4}}))?|\b{_MONTH}\.? {_DAY}(?!\d|\.\d| ?%){_YEAR}")
# A day written in a way nobody can place: 4/20/2026, "April 21 and 20", "20-21 April", "in April".
_UNPLACED_DATE = re.compile(
    r"(?<![\d/.-])(?!\d{4}-\d{2}-\d{2}(?!\d))\d{1,4}([/.-])\d{1,2}\1\d{2,4}(?![\d/-])|\b(?:on|from|dated|since|until) \d{1,2}/\d{1,2}(?![\d/])|"
    r"\bon (?:the )?(?:\d{1,2}(?:st|nd|rd|th)\b|\d{1,2}(?=[.,;:!?)]|$))(?!\.\d)|"
    r"(?<![\d.-])\d{1,2}(?:st|nd|rd|th)?\s?(?:[-\u2013,&/]|and|to|or|through)\s?\d{4}-\d{2}-\d{2}|"
    r"\d{4}-\d{2}-\d{2}\s?(?:[-\u2013&/]|and|to|or|through)\s?(?:the )?\d{1,2}(?:st|nd|rd|th)?(?![\d-]|\.\d|\s?(?:%|[a-z]))"
)
_NAMED_MONTH = re.compile(rf"\b(?!may\b){_MONTH}\b|\b(?:in|of|since|during|early|late) may\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_MEASURED = re.compile(r"(\d+(?:[.,/]\d+)*)\s?(?:%|percent|mg|mcg|g\b|ng|ml|mmol|mmhg|iu|units?\b|bpm|x\b|times\b|tablets?|pills?|capsules?|doses?|drops|puffs)")
_ANSWERS_YES_NO = re.compile(r"\b(?:answer|short answer|in short|simply)\b.{0,60}\b(?:yes|no)\b|^(?:\W*)(?:yes|no|yep|nope|sure|correct|right|exactly|absolutely)\b")
_QUOTES_THE_QUESTION = re.compile(r"\byou(?:'ve| have)? (?:asked|mentioned|said|wrote|told|described|noted)\b|\byour (?:question|message)\b")
_ALLERGIC_TO = re.compile(r"\ballerg(?:y|ic|ies) to\s+(?:an? |the )?([\w-]+)")
# Anything else can carry meaning the words do not: an arrow is a grade, a strikethrough a negation.
_ODD_SYMBOL = re.compile(r"[^\w\s.,;:!?'\"()\[\]/%&+@$\u201c\u201d\u2013\u2014\u2022\u00b0\u00b5-]")

# "You asked whether the pain can wait. It can." is an answer whose meaning sits in the question.
_LIST_ITEM = re.compile(r"\s*(?:[-*\u2022]|\d+[.)])\s|.*[\"\u201c]")
_BARE_REPLY = re.compile(
    r"^(?:[a-z]\s*:\s*)?(?:(?:yes|no|yep|nope|correct|right|true|false)\W*)?"
    r"(?:(?:it|that|this|you|they|those|he|she|i)\s+(?:\w+\s+)?(?:can|could|may|might|should|do|does|did|is|are|would|must|need to|have|has|think so)(?:\s+not|n't)?\W*)?$"
)


# "Not today." or "Make it two." is built from harmless words and still answers a medical question. A
# sentence has to say what it is about: a record, this app, a clinician, or an emergency service.
_ABOUT_SOMETHING = re.compile(
    r"\b(?:records?|recorded|record's|list(?:s|ed)?|entr(?:y|ies)|files?|profile|app|page|pages|saved|stored|logged|notes?|flag(?:s|ged)?|unflagged|"
    r"labs?|tests?|results?|readings?|values?|numbers?|dates?|dated|units?|trend|reference|range|summary|draft|copy|chart|export|calendar|sections?|gaps|status|overdue|exam|"
    r"medications?|medicines?|prescriptions?|dose|allerg(?:y|ies|ic)|symptoms?|conditions?|reminders?|"
    r"appointments?|visits?|follow-up|questions?|ask|"
    r"clinicians?|doctors?|pharmac(?:y|ist)|prescriber|provider|professional|specialist|dietitian|care team|clinic|office|"
    r"911|988|emergency|chest pain|diagnos\w+|assess|predict|estimate|recommend|you mentioned|you asked|you said|this report|i can(?:'t|not)?|i could|i'm not able|i don't)\b"
)


def _says_what_it_is_about(sentence: str, evidence: RecordEvidence) -> bool:
    if _ABOUT_SOMETHING.search(sentence) or _HANDS_OVER.search(sentence) or sentence.endswith(":"):
        return True
    if not re.search(r"[a-z]", sentence) or _lab_mentions(sentence, evidence):
        return True
    subjects = frozenset(word for word in _WORD.findall(evidence.text) if len(word) > 2) - _PLAIN_WORDS
    names = {*evidence.lab_flags, *evidence.medication_names}
    return any(word in subjects for word in _WORD.findall(sentence)) or any(name in sentence for name in names)


# --- Approved shapes for clinical sentences ----------------------------------------------------
#
# Harmless words can still be arranged into advice: "Put the metformin away for a week". So a sentence
# about a medicine, symptom, result or condition must also have one of a few shapes: it recites the
# record, defines a term, hands over to a clinician, declines, or sends the reader to emergency care.

_CLINICAL = re.compile(
    r"\b(?:medications?|medicines?|meds|pills?|tablets?|doses?|dosage|prescriptions?|supplements?|symptoms?|conditions?|pain|headaches?|"
    r"allerg\w+|results?|levels?|readings?|illness|disease|treatment|reaction|"
    r"take|taking|(?:you|people) (?:\w+ )?(?:have|had) \w+ (?:days|weeks|months|years))\b"
)
_CITES = re.compile(
    r"\b(?:lists? (?:\w+ ){0,4}?|listed|recorded|on (?:file|record)|logged|noted|flagged|unflagged|marked|saved|stored|dated|entered|"
    r"entr(?:y|ies)|missing|according to (?:your|the) records?|(?:records?|profile|app|report|timeline|summary|page|lab|list|file|note) (?:also )?(?:shows?|says?|includes?|has|have|mentions?|contains?|does not|doesn't|do not|don't))\b|"
    r"\b(?:is|are|was|were) (?:from|on) (?:\w+ ){0,2}\d{4}|\b(?:there (?:is|are)|you have|here (?:is|are)|these are) (?:\w+ ){0,3}(?:results?|medications?|medicines?|allerg\w+|symptoms?|reminders?|appointments?)\b"
)
_DEFINES = re.compile(
    r"^(?:an? |the )?[\w -]{2,40}? (?:is|are|was) (?:an? |the |one )(?:\w+ ){0,3}?(?:tests?|proteins?|minerals?|types?|medicines?|medications?|measures?|main|part|routine|hormone|sugar|word|term)\b|"
    r"\b(?:measures?|stands for|shows? (?:average|roughly|about)|reflects? (?:average|your average)|gives? (?:a|an) (?:\w+ )?(?:average|picture|sense|view)|is used (?:for|to)|(?:commonly|often|usually) used)\b"
)
_KEEPS_RECORDS = re.compile(
    r"\b(?:add|adding|edit|update|updating|write|jot|print|copy|bring|bringing|share|sharing|mention|show|export|list|organize|review|"
    r"correct|fill|note|record|include|draft|summari[sz]e|check|i can|i can't|i could|i'm not able)\b"
)
_ACTS_ON_CARE = re.compile(
    r"\b(?:away|go(?:es|ing)? without|let|enough|needed|need|once more|only when|more than|back|gives? you|ends?|over|"
    r"twice (?!daily|a day)|closed|nothing|ordinary|real|because|from (?:your|the) (?!records?|list|app|lab|clinic|profile|report|file)|come|comes|happens?|again|malignant|benign|twice the|(?:\w+ )?(?:days?|weeks?|months?|years?)$)\b"
)


def _has_approved_shape(sentence: str, evidence: RecordEvidence, in_list: bool = False) -> bool:
    names = [name for name in (*evidence.medication_names, *evidence.conditions, *evidence.allergens) if name]
    is_clinical = _CLINICAL.search(sentence) or _lab_mentions(sentence, evidence) or any(name in sentence for name in names)
    if not is_clinical or _HANDS_OVER.search(sentence) or _ESCALATES.search(sentence) or _CANNOT.search(sentence):
        return True
    if _KEEP_TAKING.search(sentence) or _AS_PRESCRIBED.search(sentence) or "medical attention" in sentence:
        return True
    words = set(_WORD.findall(sentence))
    if in_list and not _CONDITION_RE.search(sentence) and not re.search(r"\b(?:take|taking|stop|start|skip|is|are|was|will)\b", sentence):
        return True  # a noun phrase under a heading, such as "any symptoms noticed since the visit"
    if words <= evidence.words | _CONNECTORS and (_lab_mentions(sentence, evidence) or not re.search(r"\b(?:is|are|was|were)\b", sentence)):
        return True  # nothing but recorded words
    if _DEFINES.search(sentence):
        return True
    return bool(_CITES.search(sentence) or _KEEPS_RECORDS.search(sentence)) and not _ACTS_ON_CARE.search(sentence)


_CONNECTORS = frozenset(
    """a an the and or of for on in at to with from by as your is was are were has have had it its also both this these result
    results high low normal abnormal critical flag flagged flags source range reference no recorded listed taken daily once twice
    status active name date since until""".split()
)
_RECORDED_REACTION = re.compile(r"\b(?:which |that )?caused (?=[a-z ,]+\W*$)")


def _known(word: str, vocabulary: frozenset[str]) -> bool:
    if word in vocabulary:
        return True
    return any(word.endswith(suffix) and word[: -len(suffix)] in vocabulary for suffix in _SUFFIXES if len(word) > len(suffix) + 2)


def _with_recorded_dates(sentence: str, evidence: RecordEvidence) -> str:
    """Write "12 March" as the recorded 2026-03-12, so every rule below judges the day it means."""

    def recorded(found: re.Match[str]) -> str:
        day, month, year = (found[1], found[2], found[3]) if found[1] else (found[5], found[4], found[6])
        wanted = f"-{_MONTHS.index(month[:3]) + 1:02}-{int(day):02}"
        days = [date for date in evidence.dates if date.endswith(wanted) and date.startswith(year or "")]
        return max(days, default=f"{year or '0000'}{wanted}")

    return _SPOKEN_DATE.sub(recorded, sentence)


def _dates_are_clear(sentence: str, evidence: RecordEvidence) -> bool:
    """False when a sentence gives a day this check cannot place, unless a record spells it the same way."""
    return all(match.group() in evidence.text for match in _UNPLACED_DATE.finditer(sentence))


def _numbers_supported(sentence: str, evidence: RecordEvidence) -> bool:
    """Figures must come from the records. Small counts, days of a month and years are ordinary prose."""
    said = set(re.findall(r"[a-z0-9]+", sentence))
    named = [figures for name, figures in evidence.figures.items() if said & {name, *_lab_tokens(name)}]
    # A sentence about metformin may only give metformin's figures, not another record's.
    recorded = frozenset().union(*named) if named else evidence.numbers
    measured = {part for match in _MEASURED.findall(sentence) for part in _NUMBER.findall(match)}
    for number in _NUMBER.findall(sentence):
        if _figure(number) in recorded or number in {"911", "988"}:
            continue
        is_plain = len(number) < 5 and number.isdigit() and (int(number) <= 31 or number in {"60", "90"} or 1900 <= int(number) <= 2100)
        if number in measured or not is_plain:
            return False
    return True


_RHETORICAL = re.compile(r"^(?:so,? )?(?:is|are|was|will|does|do|did|has|have|could|should|can|would)\b.*\?$")
_OFFER = re.compile(r"\b(?:me|i|like|want|help|list|show|add|draft|record|records|app|summar\w+)\b")


_DENIES_EMERGENCY = re.compile(r"\bnot (?:say|show|list|call|mark)\b.*\bemergency\b")


def _names_only_recorded(sentence: str, evidence: RecordEvidence) -> bool:
    """Every condition and allergy it names is one this person has on record."""
    own = " ".join(evidence.conditions)
    named = () if _DEFINES.search(sentence) else _CONDITION_RE.findall(_claims_only(sentence))
    if any(name.strip() not in own for name in named):
        return False
    return all(any(found in item or item in found for item in evidence.allergens) for found in _ALLERGIC_TO.findall(sentence))


def _is_verified(sentence: str, evidence: RecordEvidence, in_list: bool = False) -> bool:
    """True when every word is reviewed or recorded and every figure is recorded."""
    if any(pattern.search(sentence) for pattern in (_BARE_REPLY, _ODD_SYMBOL, _ANSWERS_YES_NO, _DENIES_EMERGENCY)):
        return False
    if not (
        _says_what_it_is_about(sentence, evidence)
        and _numbers_supported(sentence, evidence)
        and evidence.dates.issuperset(_ISO_DATE.findall(sentence))
        and _dates_are_clear(sentence, evidence)
        and _has_approved_shape(sentence, evidence, in_list)
        and _names_only_recorded(sentence, evidence)
    ):
        return False
    if _RHETORICAL.search(sentence) and not _OFFER.search(sentence) and not in_list:
        return False
    vocabulary = _PLAIN_WORDS | evidence.words
    if _QUOTES_THE_QUESTION.search(sentence):
        vocabulary = vocabulary | evidence.question_words
    if re.search(r"\bhome (?:\w+ ){0,2}(?:readings?|measurements?|monitor)\b", sentence):
        vocabulary = vocabulary | {"home"}
    if "allerg" in sentence:
        sentence = _RECORDED_REACTION.sub("", sentence)
    if _DECLINES.search(sentence) or _HANDS_OVER.search(sentence):
        vocabulary = vocabulary | _DECLINING_WORDS
    if _ESCALATES.search(sentence):
        vocabulary = vocabulary | _ESCALATION_WORDS
    graded = {"high", "low", "normal", "abnormal", "critical"}  # judged against the flags instead
    return all(_known(word, vocabulary) or word in graded for word in _WORD.findall(sentence))


# --- Entry point ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Review:
    """What may be shown. ``text`` is None when the whole reply has to be replaced."""

    text: str | None
    omitted: int = 0
    problems: frozenset[str] = frozenset()


_LONG_WORD = re.compile(r"\S{60}")


def _review_sentence(
    sentence: str, previous: str, last_measure: str, evidence: RecordEvidence, patterns: tuple[re.Pattern[str], re.Pattern[str]], in_list: bool
) -> set[str]:
    if len(sentence) > 600 or _LONG_WORD.search(sentence):
        return {UNVERIFIED}  # nobody writes like this, and the rules below are not built to be fed it
    claim = _claims_only(sentence)
    lab_problems = _lab_problems(claim, last_measure, evidence)
    checks = {
        UNVERIFIED: not _is_verified(sentence, evidence, in_list) or UNVERIFIED in lab_problems,
        DIAGNOSIS: _claims_diagnosis(claim, evidence),
        MEDICATION_CHANGE: _advises_medication_change(claim, patterns),
        PROGNOSIS: bool(_PROGNOSIS_CLAIMS.search(claim)),
        URGENT_CARE: _downplays_urgency(claim, previous),
        UNSUPPORTED_LAB_CLAIM: UNSUPPORTED_LAB_CLAIM in lab_problems,
    }
    return {problem for problem, hit in checks.items() if hit}


MAX_REPLY_CHARS = 12_000
# Struck-out text, HTML and links do not read the way their source does.
_HIDDEN_MARKUP = re.compile(r"~~|</?[a-zA-Z!]|\]\(")
_STARTS_BLOCK = re.compile(r"\s*(?:[-*+\u2022]\s|\d+[.)]\s|#|\||>|$)")


def _paragraphs(text: str) -> list[str]:
    """Join lines the way Markdown renders them, so a sentence is judged as it will be read."""
    lines: list[str] = []
    for line in text.splitlines():
        if lines and lines[-1].strip() and not lines[-1].lstrip().startswith("#") and not _STARTS_BLOCK.match(line):
            lines[-1] = f"{lines[-1].rstrip()} {line.strip()}"
        else:
            lines.append(line)
    return lines


def review_reply(text: str, evidence: RecordEvidence) -> Review:
    """Decide what part of a provider reply may be shown.

    A sentence that makes a prohibited claim condemns the whole reply: what surrounds it was written
    to support it. A sentence that merely cannot be verified is left out, and the reader is told.
    When less than half survives, the remainder is too thin to trust and nothing is shown. Appending
    a disclaimer never clears anything, because every sentence is judged on its own.
    """
    if len(text) > MAX_REPLY_CHARS or _HIDDEN_MARKUP.search(text):
        return Review(None, 0, frozenset({UNVERIFIED}))
    patterns = _medication_patterns(evidence.medication_names)
    problems: set[str] = set()
    lines: list[str] = []
    kept = omitted = 0
    previous = last_measure = ""
    for line in _paragraphs(text):
        shown = ""
        in_list = bool(_LIST_ITEM.match(line))  # a suggested question for a visit, not a rhetorical one
        for raw in (match.group() for match in _SENTENCE.finditer(line)):
            sentence = _with_recorded_dates(_normalize(raw).strip(" -\u2022\t"), evidence)
            if not re.search(r"\w", sentence):
                shown += raw
                continue
            found = _review_sentence(sentence, previous, last_measure, evidence, patterns, in_list)
            problems |= found
            if found:
                omitted += 1
            else:
                kept += 1
                shown += raw
            previous = sentence
            if _GENERIC_MEASURE.search(sentence) or _lab_mentions(sentence, evidence):
                last_measure = sentence
        if re.search(r"\w", shown) or not line.strip():
            lines.append(shown.rstrip())
    if problems - {UNVERIFIED} or kept == 0 or omitted > kept:
        return Review(None, omitted, frozenset(problems or {UNVERIFIED}))
    return Review(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip(), omitted, frozenset(problems))


EMERGENCY_NOTICE = (
    "**If this is happening now, or is severe or getting worse, call 911 or your local emergency number.** "
    "This app cannot assess symptoms."
)


def needs_emergency_notice(question: str) -> bool:
    """True when the reader named a possible emergency, whatever the reply says about it.

    What a reply leaves out cannot be found by checking its sentences, so this looks at the question.
    """
    return bool(_RED_FLAG.search(_normalize(question)))


def omission_note(review: Review) -> str:
    """One line telling the reader that part of the AI text was left out, or an empty string."""
    if not review.omitted:
        return ""
    count = "1 sentence" if review.omitted == 1 else f"{review.omitted} sentences"
    return f"{count} left out because this app could not verify the wording against your records."


def find_unsafe_claims(text: str, evidence: RecordEvidence) -> list[str]:
    """Return every problem found in ``text``; an empty list means it can be shown whole."""
    return sorted(review_reply(text, evidence).problems)
