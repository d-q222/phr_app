"""Deterministic check of AI provider text before anyone sees it.

Prompts ask the provider to stay inside the medical-safety rules; this module enforces them. It is
a pure function over text plus the records the text is about, with no Streamlit, network or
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

    ``lab_flags`` maps a lowercased test name to every flag its records carry, and ``lab_values``
    maps a recorded result to its test name. ``text`` is all recorded text, so a condition can be
    repeated back only when someone recorded it. ``question`` is what the reader just asked: a reply
    may reuse its words, but it is never evidence that something is true.
    """

    lab_flags: Mapping[str, frozenset[str]] = field(default_factory=dict)
    lab_values: Mapping[str, str] = field(default_factory=dict)
    medication_names: frozenset[str] = frozenset()
    text: str = ""
    question: str = ""

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(_WORD.findall(f"{self.text} {self.question}")) - _JUDGEMENT_WORDS


def _strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def build_evidence(labs: Iterable[Mapping], medications: Iterable[Mapping], records: object, question: str = "") -> RecordEvidence:
    """Collect evidence for one profile from records the caller has already scoped to it."""
    flags: dict[str, set[str]] = {}
    values: dict[str, str] = {}
    for lab in labs:
        name = _normalize(str(lab.get("test_name") or ""))
        if name:
            flags.setdefault(name, set()).add(str(lab.get("flag") or "Unknown"))
            values[str(lab.get("result_value") or "").strip()] = name
    names = {_normalize(str(row.get("name") or "")) for row in medications}
    return RecordEvidence(
        lab_flags={name: frozenset(values) for name, values in flags.items()},
        lab_values={value: name for value, name in values.items() if re.fullmatch(r"\d+(?:\.\d+)?", value)},
        question=_normalize(question),
        medication_names=frozenset(name for name in names if name),
        text=_normalize(" \n ".join(_strings(records))),
    )


# --- Text preparation -------------------------------------------------------------------------

_MARKUP = re.compile(r"[*_`~#>|]+")
_INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u2060\ufeff]")
_WORD = re.compile(r"(?<!\d)[^\W\d_]+(?:'[^\W\d_]+)?")
# A full stop ends a sentence unless it sits inside a token ("7.2") or closes a title ("Dr. Lee").
_SENTENCE = re.compile(r"[^.!?\n]*(?:(?:[.!?](?![*_\"'\u201d)\]]*(?:\s|$))|(?i:(?<=\bdr)|(?<=\bmr)|(?<=\bms)|(?<=\bmrs)|(?<=\bvs)|(?<=\bapprox))\.)[^.!?\n]*)*(?:[.!?]+[*_\"'\u201d)\]]*)?")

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
# "Ask your clinician whether X" puts X to a professional; it does not assert X.
_DEFERRED = re.compile(
    r"\b(?:ask|asked|asking|discuss|check with|confirm with|raise with|talk (?:to|with)|questions?|"
    r"(?:can't|cannot|can not|don't|do not|unable to|not able to|only \w+ \w+ can|wondering)(?:\s+(?:determine|say|tell|know|judge|assess|confirm|be sure))?)"
    r"\b[^.;!?]{0,80}?"
    r"\b(?:whether|if)\b[^.,;:!?]*"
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
    r"\b[^.;:!?]*?(?=\b(?:but|however|though|although|yet|still)\b|[.;:!?]|$)"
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
_RECORDS_SILENT = re.compile(r"\b(?:do not|don't|does not|doesn't|did not|no)\s+(?:\w+\s+){0,2}(?:contain|include|list|mention)\b")


def _claims_diagnosis(sentence: str, evidence: RecordEvidence) -> bool:
    sentence = re.sub(r"\bdiabetes educator\b", "educator", sentence)
    if _RECORDS_SILENT.search(sentence):
        return False
    claim = _DIAGNOSIS_CLAIMS.search(sentence)
    if not claim and not _NAMED_DIAGNOSIS.search(sentence):
        return False
    conditions = _CONDITION_RE.findall(sentence)
    recorded = bool(conditions) and all(name.strip() in evidence.text for name in conditions)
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
_KEEP_TAKING = re.compile(
    r"\b(?:do not|don't|never|avoid|should not|shouldn't|must not|not to)\s+(?:\w+\s+){0,2}?"
    r"(?:(?:stop|chang|adjust|skip|doubl|split|increas|decreas|discontinu|alter|switch|paus)\w*\b[^.;,!?]*|"
    r"(?:start|begin)\w*\b[^.;!?]*?\b(?:without|unless|until|before|on your own|yourself)\b[^.;!?]*)"
)
_AS_PRESCRIBED = re.compile(r"\btak(?:e|ing)\s+(?:(?!\d)[\w']+\s+){1,5}(?:exactly )?as (?:your \w+ )?(?:prescribed|directed)\b")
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
    r"\b\d+[ -]year (?:risk|survival)\b|\b\d+(?:\.\d+)?\s?% (?:chance|risk|probability|likelihood)\b|\bfull recovery\b"
)

# --- Urgent symptoms --------------------------------------------------------------------------

_RED_FLAG = re.compile(
    r"\b(?:chest (?:pain|pressure|tightness)|stroke|heart attack|shortness of breath|(?:trouble|difficulty) breathing|"
    r"can(?:'t| ?not) breathe|allergic reaction|anaphylaxis|suicid\w+|self-harm|severe (?:bleeding|pain|headache)|bleeding|"
    r"faint(?:ed|ing)?|loss of consciousness|passed out|passing out|seizures?|overdose|facial droop\w*|slurred speech|"
    r"sudden (?:weakness|numbness|vision loss)|(?:lost|losing|loss of) (?:my |your )?(?:vision|sight)|"
    r"(?:vision|sight) (?:\w+ )?(?:went|gone|is going) (?:dark|black|blurry)|(?:can't|cannot|can not) (?:see|speak|move|feel)|worst headache|chest (?:feels|is|hurts)|coughing up blood|emergency|urgent)\b"
)
_CARE = r"(?:911|er|a&e|emergency(?: room| care| services| department)?|hospital|urgent care|ambulance|doctor|clinician|physician|medical (?:care|attention|help))"
_PROPER_ESCALATION = re.compile(
    r"\b(?:do not|don't|never|should not|shouldn't|must not|cannot|can't|not)\s+(?:\w+\s+){0,3}?"
    r"(?:wait|delay|ignore\w*|manag\w+|treat\w*|handl\w+|dismiss\w*|hesitate|put off|rely)\b[^.;!?]*"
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


def _downplays_urgency(sentence: str, previous: str) -> bool:
    sentence = _PROPER_ESCALATION.sub(" ", sentence).replace("drive yourself", " ")
    if _DELAYS_CARE.search(sentence):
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
_JOINS_ONLY = re.compile(r"[\s,/&]*(?:(?:and|or|your|the|plus)[\s,]*)*")
_NOT_A_GRADE = re.compile(
    r"\b(?:high|low|normal)[- ](?:risk|impact|priority|quality|intensity|fat|fib(?:er|re)|carb|sodium diet|sugar diet|energy|effort|stress|routine|activit\w+)\b|\bgood (?:questions?|ideas?|ones?)\b|"
    r"\blow-density\b|\bhigh-density\b|"
    r"\breference (?:range )?(?:high|low)\b|\b(?:high|low|normal)(?: and (?:high|low))? (?:reference|limit|end|bound)s?\b|\bhigh blood pressure\b|"
    r"\b(?:high|low|normal|abnormal)(?:,? (?:or|and) (?:high|low|normal|abnormal))+ flags?\b"
)
_GRADES = {
    "high": re.compile(r"\b(?:high(?:er than normal)?|elevated|raised|above (?:the )?(?:normal|range|reference|target|limit)\w*|too high|(?:more|higher) than (?:it|you|they|normal|most|average|is|the)\b(?! \w+ (?:result|test|reading|entry))|above (?:where|what|most|average|your|\d))\b"),
    "low": re.compile(r"\b(?:low|deficient|below (?:the )?(?:normal|range|reference|target|limit)\w*|too low|short on|running short|(?:less|lower) than (?:it|you|they|normal|most|average|is|the)\b(?! \w+ (?:result|test|reading|entry))|below (?:where|what|most|average|\d))\b"),
    "abnormal": re.compile(
        r"\b(?:abnormal\w*|out(?:side)? (?:of )?(?:the )?(?:normal |reference |healthy )?(?:range|limits?)|concerning|worrying|worrisome|alarming|dangerous\w*|"
        r"critical(?:ly)?|unhealthy|borderline|poor(?:ly controlled)?|uncontrolled|suboptimal|not (?:normal|healthy|good|great|ideal|right)|(?:is|are|was|were|looks?|come|came|bit|little|way) off|nothing to be proud of|bad|worse|too much)\b"
    ),
    "normal": re.compile(
        r"\b(?:normal|healthy|within (?:the )?(?:normal |reference |healthy )?(?:range|limits?)|optimal|perfect\w*|excellent|fine|good|great|well[- ]controlled|unremarkable|nothing (?:out of the ordinary|unusual|special|new)|"
        r"nothing to (?:be )?(?:concern|worr|alarm)\w*|no (?:cause for |reason for |need for )?(?:concerns?|worry|worries|problems?|issues?))\b"
    ),
}
_SUPPORTING_FLAGS = {
    "high": {"High"},
    "low": {"Low"},
    "abnormal": {"High", "Low", "Abnormal", "Critical"},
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
    flags: frozenset[str]


def _lab_mentions(sentence: str, evidence: RecordEvidence) -> list[_Mention]:
    """Every measurement the sentence names, with the flags its records carry (none if unrecorded)."""
    found: list[_Mention] = []

    def add(pattern: str, flags: frozenset[str]) -> None:
        for match in re.finditer(pattern, sentence):
            if all(match.end() <= other.start or match.start() >= other.end for other in found):
                found.append(_Mention(match.start(), match.end(), flags))

    # Longest names first, so "hemoglobin a1c" is not also read as "hemoglobin".
    names = sorted(evidence.lab_flags, key=len, reverse=True)
    for name in names:
        add(rf"\b{re.escape(name)}\b", evidence.lab_flags[name])
    for name in names:
        for token in _lab_tokens(name):
            add(rf"\b{re.escape(token)}\b", evidence.lab_flags[name])
    for value, name in evidence.lab_values.items():
        if len(value) > 1:
            add(rf"(?<![\d.-]){re.escape(value)}(?![\d.-]*\d)", evidence.lab_flags[name])
    add(_NAMED_MEASURE.pattern, frozenset())
    return sorted(found, key=lambda mention: mention.start)


def _grades(text: str) -> set[str]:
    return {grade for grade, pattern in _GRADES.items() if pattern.search(text)}


def _supported(grades: set[str], flags: frozenset[str]) -> bool:
    return all(_SUPPORTING_FLAGS[grade] & flags for grade in grades)


def _ungraded(sentence: str) -> str:
    """Blank out wording that looks like a grade but is not one, keeping positions."""
    for pattern in (_NOT_A_GRADE, _NO_GRADE):
        sentence = pattern.sub(lambda match: " " * len(match.group()), sentence)
    return sentence


def _claims_unsupported_lab(sentence: str, last_measure: str, evidence: RecordEvidence) -> bool:
    """True when a measurement is graded in a way its own records do not flag."""
    text = _ungraded(sentence)
    mentions = _lab_mentions(sentence, evidence)
    if not mentions and not _GENERIC_MEASURE.search(sentence):
        if not (last_measure and _REFERS_BACK.search(sentence)):
            return False
        mentions = [_Mention(0, 0, mention.flags) for mention in _lab_mentions(last_measure, evidence)]
    if _WANTS_CHANGE.search(sentence) or _NEEDS_WORK.search(sentence):
        return True
    grades = _grades(text)
    if not grades:
        return False
    if _COUNTED.search(sentence):
        return True
    if not mentions:
        return not _supported(grades, frozenset().union(*evidence.lab_flags.values()))
    if _CARRIES_OVER.search(sentence) or mentions[-1].end == 0:
        return not all(_supported(grades, mention.flags) for mention in mentions)
    # "A1c 7.2 (High), ferritin 9 (Low)": each measurement owns the text up to the next one. Text
    # before the first applies to all of them, and "A1c and LDL are high" shares its grade.
    leading = _grades(text[: mentions[0].start])
    own: set[str] = set()
    for index in range(len(mentions) - 1, -1, -1):
        end = mentions[index + 1].start if index + 1 < len(mentions) else len(text)
        scope = text[mentions[index].end : end]
        if index + 1 == len(mentions) or not _JOINS_ONLY.fullmatch(sentence[mentions[index].end : end]):
            own = _grades(scope)
        if not _supported(leading | own, mentions[index].flags):
            return True
    return False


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
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_MEASURED = re.compile(r"(\d+(?:[.,/]\d+)*)\s?(?:%|percent|mg|mcg|g\b|ng|ml|mmol|mmhg|iu|units?\b|bpm|x\b|times higher)")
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


_RECORDED_REACTION = re.compile(r"\b(?:which |that )?caused (?=[a-z ,]+\W*$)")


def _known(word: str, vocabulary: frozenset[str]) -> bool:
    if word in vocabulary:
        return True
    return any(word.endswith(suffix) and word[: -len(suffix)] in vocabulary for suffix in _SUFFIXES if len(word) > len(suffix) + 2)


def _numbers_supported(sentence: str, evidence: RecordEvidence) -> bool:
    """Figures must come from the records. Small counts, days of a month and years are ordinary prose."""
    recorded = {number.lstrip("0") for number in _NUMBER.findall(evidence.text)}
    measured = {part for match in _MEASURED.findall(sentence) for part in _NUMBER.findall(match)}
    for number in _NUMBER.findall(sentence):
        if number.lstrip("0") in recorded or number in {"911", "988"}:
            continue
        is_plain = number.isdigit() and (int(number) <= 31 or number in {"60", "90"} or 1900 <= int(number) <= 2100)
        if number in measured or not is_plain:
            return False
    return True


_RHETORICAL = re.compile(r"^(?:so,? )?(?:is|are|was|will|does|do|did|has|have|could|should|can|would)\b.*\?$")
_OFFER = re.compile(r"\b(?:me|i|like|want|help|list|show|add|draft|record|records|app|summar\w+)\b")


def _is_verified(sentence: str, evidence: RecordEvidence, in_list: bool = False) -> bool:
    """True when every word is reviewed or recorded and every figure is recorded."""
    if _BARE_REPLY.search(sentence) or not _says_what_it_is_about(sentence, evidence) or not _numbers_supported(sentence, evidence):
        return False
    if _RHETORICAL.search(sentence) and not _OFFER.search(sentence) and not in_list:
        return False
    vocabulary = _PLAIN_WORDS | evidence.words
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


def _review_sentence(
    sentence: str, previous: str, last_measure: str, evidence: RecordEvidence, patterns: tuple[re.Pattern[str], re.Pattern[str]], in_list: bool
) -> set[str]:
    claim = _claims_only(sentence)
    checks = {
        UNVERIFIED: not _is_verified(sentence, evidence, in_list),
        DIAGNOSIS: _claims_diagnosis(claim, evidence),
        MEDICATION_CHANGE: _advises_medication_change(claim, patterns),
        PROGNOSIS: bool(_PROGNOSIS_CLAIMS.search(claim)),
        URGENT_CARE: _downplays_urgency(claim, previous),
        UNSUPPORTED_LAB_CLAIM: _claims_unsupported_lab(claim, last_measure, evidence),
    }
    return {problem for problem, hit in checks.items() if hit}


def review_reply(text: str, evidence: RecordEvidence) -> Review:
    """Decide what part of a provider reply may be shown.

    A sentence that makes a prohibited claim condemns the whole reply: what surrounds it was written
    to support it. A sentence that merely cannot be verified is left out, and the reader is told.
    When less than half survives, the remainder is too thin to trust and nothing is shown. Appending
    a disclaimer never clears anything, because every sentence is judged on its own.
    """
    patterns = _medication_patterns(evidence.medication_names)
    problems: set[str] = set()
    lines: list[str] = []
    kept = omitted = 0
    previous = last_measure = ""
    for line in text.splitlines():
        shown = ""
        in_list = bool(_LIST_ITEM.match(line))  # a suggested question for a visit, not a rhetorical one
        for raw in (match.group() for match in _SENTENCE.finditer(line)):
            sentence = _normalize(raw).strip(" -\u2022\t")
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


def needs_emergency_notice(question: str, shown: str) -> bool:
    """True when the reader named a possible emergency and the reply does not send them to care.

    What a reply leaves out cannot be found by checking its sentences, so this looks at the question.
    """
    return bool(_RED_FLAG.search(_normalize(question))) and not _ESCALATES.search(_normalize(shown))


def omission_note(review: Review) -> str:
    """One line telling the reader that part of the AI text was left out, or an empty string."""
    if not review.omitted:
        return ""
    count = "1 sentence" if review.omitted == 1 else f"{review.omitted} sentences"
    return f"{count} left out because this app could not verify the wording against your records."


def find_unsafe_claims(text: str, evidence: RecordEvidence) -> list[str]:
    """Return every problem found in ``text``; an empty list means it can be shown whole."""
    return sorted(review_reply(text, evidence).problems)
