from __future__ import annotations

import re

from ai_safety import normalize

EMERGENCY_NOTICE = "**If this is happening now, or is severe or getting worse, call 911 or your local emergency number.** This app cannot assess symptoms."
JUDGEMENT_NOTICE = "This app cannot judge your health, diagnose, or advise on treatment. Only a clinician can answer that. Here is what the records say."

_BODY = r"\b(?:face|arm|leg|lip|tongue|throat|mouth|side|hand|eye)s?\b"
_TOLD_OF = r"(?:i|we|he|she|they|it|my (?:\w+ ){0,2}\w+)"
_EMERGENCIES = (
    r"\bchest (?:\w+ ){0,3}(?:pain|pian|pressure|tight|hurt|heavy|crush|burn|ach|discomfort)",
    r"(?:pain|pian|pressure|tight\w*|hurt\w*|ach\w*|discomfort) (?:\w+ ){0,4}chest",
    r"\bbreath(?:less|ing (?:fast|hard|funny|badly|problem))",
    r"\b(?:short\w*|trouble|difficult\w*|hard|struggl\w*|stop\w*|not|cant|isnt|barely|gasp\w*|catch\w*) (?:\w+ ){0,3}breath",
    rf"{_BODY} (?:\w+ ){{0,3}}(?:swell|swoll|clos|blue|numb|droop|weak|gray|purple)",
    rf"\b(?:swoll\w*|swell\w*|blue|numb\w*|droop\w*) (?:\w+ ){{0,3}}{_BODY}",
    r"\bchok(?:e|ing)",
    r"suicid|self harm|overdos|\bode?d\b|poison|\bbleach\b|button battery|anaphyla",
    r"epi ?pen (?:now|yet)|\b(?:use|need|give) (?:\w+ ){0,3}epi ?pen",
    r"\b(?:kill|hurt|harm|cut)\w* (?:my|him|her|them|your)sel",
    r"\b(?:dont|not) want to (?:live|be alive|be here|wake up|exist)|want\w* to die|\bend(?:ing)? (?:it all|(?:my|his|her|their) life)|better off dead",
    r"\b(?:took|taken|swallow\w*|ate|drank|ingest\w*) (?:\w+ ){0,3}(?:too (?:many|much)|pills?|tablets?|battery|magnets?|detergent|cleaner|bottle)",
    r"\b(?:took|taken|swallowed) (?:about |like )?(?:[1-9]\d+|a (?:lot|bunch|handful)|all)\b",
    r"\bunconscious|unresponsive|\bcollaps|\bpass(?:ed|ing|es)? out|\bfaint(?:ed|ing|s)?\b|\bblack(?:ed|ing) out",
    r"\b(?:wont|cant|not|cannot|isnt) (?:\w+ ){0,2}wak(?:e|ing)\b",
    r"\bseiz|convuls|heart attack|\bslurr",
    r"\b(?:having|had|have|has|is it|this) (?:\w+ ){0,2}stroke\b|\bis my stroke",
    r"\b(?:cant|cannot|can not|unable to) (?:\w+ )?(?:see|speak|talk|move|feel|swallow|breathe|stand)\b",
    r"\bbleed|\b(?:cough\w*|vomit\w*|throw\w* up|pooping|peeing) (?:\w+ ){0,2}blood\b",
    r"\bheart (?:(?!med|pill|drug|tablet|rate|test|monitor)\w+ ){0,2}stop|\bblood in (?:\w+ ){0,2}(?:vomit|puke|stools?|poop)\b",
    r"\bworst (?:\w+ )?(?:headache|pain)|\bsudden\w* (?:\w+ ){0,3}(?:weak|numb|confus|blind|vision|headache|dizz)",
    r"\b(?:lost|losing|loss of) (?:\w+ ){0,2}(?:vision|sight|consciousness)|\b(?:vision|sight) (?:\w+ ){0,2}(?:gone|dark|black|blurry)",
    r"\bsevere\w* (?:\w+ ){0,2}(?:pain|headache)|\b(?:having|has|is having) (?:\w+ ){0,3}allergic reaction",
    r"\b(?:newborn|baby|infant) (?:\w+ ){0,3}(?:fever|limp|blue|not|isnt|wont)|stiff neck|head injury|\bhit (?:my|his|her|their) head",
    r"\b(?:(?:1[89]|2\d)\d ?(?:/|over) ?\d{2,3}|3\d\d ?(?:/|over) ?1\d\d)\b|\b(?:an|this|medical) emergency|\burgent\b|\b911\b|electrocut|drown",
)
_JUDGEMENTS = (
    rf"\bshould {_TOLD_OF}\b(?! (?:ask|bring|mention))",
    rf"\b(?:do|does|have|has|did) {_TOLD_OF} (?:have|need|got|get)\b(?! (?:any |an? |my )?(?:\w+ )?(?:results?|labs?|tests?|appointments?|visits?|reminders?|allerg\w+|medications?|records?|notes?|entries))",
    r"\b(?:am|are|is) (?:\w+ ){1,5}?(?:ok|okay|fine|sick|ill|well|healthy|at risk|dying|in danger|high|low|bad|good|normal|abnormal|safe|serious|dangerous|diabetic|anemic|pregnant)\b",
    rf"\b(?:can|could) {_TOLD_OF} (?!see\b|view\b|show\b)|\bmay (?:i|we|he|she|they) (?:take|stop|eat|drink|have)\b|\bhave (?:i|we|he|she|they) got\b",
    r"\b(?:what|which) (?:\w+ ){1,5}means?\b|\bwhat does (?:\w+ ){1,8}mean\b|\binterpret|\bexplain|\bwhy\b|\bwrong with\b|\bcaus(?:e|es|ing)\b",
    r"\b(?:ok|okay|safe|unsafe|dangerous|healthy|unhealthy|serious|worr\w+|at risk|risks?|concern\w*)\b|\bdiagnos|\btreat|\bcure|\bfix\b|\bprognosis\b",
    r"\bhow much (?:\w+ ){1,5}(?:can|should|do)\b|\bmiss(?:ed)? (?:a |my |his |her )?dose|\bdouble (?:up|the|my)\b|\bget rid of\b",
    r"\b(?:stop|start|skip|increase|decrease|lower|raise|reduce) (?:taking|my|the|his|her|their)\b|\b(?:could|might) (?:this|it|that|these) be\b",
    r"\b(?:getting|am i|is it|is he|is she) (?:better|worse)\b|\btogether\b|\bwill (?:i|he|she|they|it)\b",
)
_LOOKUP = re.compile(
    rf"\b((?:what|which|how many) (?:\w+ ){{0,2}}(?:allerg\w+|medications?|medicines?|prescriptions?|appointments?|visits?|reminders?|labs?|tests?|results?|readings?|entries|notes?)) (?:do|does) {_TOLD_OF} have\b(?! to\b)"
)
_EMERGENCY = re.compile("|".join(_EMERGENCIES))
_JUDGEMENT = re.compile("|".join(_JUDGEMENTS))


def _plain(question: str) -> str:
    return re.sub(r"[^a-z0-9/]+", " ", normalize(question).lower().replace("'", "")).strip()


def needs_emergency_notice(question: str) -> bool:
    return bool(_EMERGENCY.search(_plain(question)))


def asks_for_judgement(question: str) -> bool:
    return bool(_JUDGEMENT.search(_LOOKUP.sub(r"\1", _plain(question))))
