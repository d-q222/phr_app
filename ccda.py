from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from xml.etree.ElementTree import Element, TreeBuilder
from xml.parsers import expat

from clinical_codes import VACCINES, VITALS, lab_flag, named_test, vital, worst_flag, worst_severity
from fhir import NO_RESULT, has_no_result, problems_of
from incoming import SAME_RECORD, Record, says_none, with_whole_dates
from validation import parse_plain_decimal

MOST_NAME = 120
DEEPEST = 200
_DAY = re.compile(r"(\d{4})(?:(\d\d)(?:(\d\d)(?:(\d\d)(\d\d)(\d\d)?(?:\.\d+)?([+-]\d{4})?)?)?)?")
NOT_KEPT = {
    "nullified": "the source has retracted",
    "aborted": "the source stopped early",
    "cancelled": "the source canceled",
    "held": "the source put on hold",
}


@dataclass
class Summary:
    name: str | None = None
    born: str | None = None
    patients: set[str] = field(default_factory=set)
    records: list[Record] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)


def parse(content: bytes) -> Element:
    builder, parser = TreeBuilder(), expat.ParserCreate()
    depth = 0

    def plain(name: str) -> str:
        return name.rpartition(":")[2]

    def refuse(*_: object) -> None:
        raise ValueError("This file defines its own XML rules, which a hospital summary never does.")

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if depth > DEEPEST:
            raise ValueError("This file is nested far deeper than a hospital summary is.")
        builder.start(plain(tag), {plain(name): value for name, value in attributes.items()})

    def end(tag: str) -> None:
        nonlocal depth
        depth -= 1
        builder.end(plain(tag))

    parser.StartDoctypeDeclHandler = refuse
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, builder.data
    parser.Parse(content, True)
    return builder.close()


def _words(element: Element | None) -> str:
    return " ".join(" ".join(element.itertext()).split()) if element is not None else ""


def _attribute(element: Element | None, path: str, name: str = "value") -> str | None:
    found = element.find(path) if element is not None else None
    return (found.get(name) or "").strip() or None if found is not None else None


def moment(written: str | None) -> str | None:
    found = _DAY.match(written or "")
    if not found:
        return None
    year, month, day, hour, minute, second, zone = found.groups()
    if day and hour:
        return f"{year}-{month}-{day} {hour}:{minute}:{second or '00'}{f'{zone[:3]}:{zone[3:]}' if zone else ''}"
    return "-".join(filter(None, (year, month, day)))


def _day(written: str | None) -> str | None:
    return (moment(written) or "")[:10] or None


def _when(element: Element | None) -> str | None:
    time = element.find("effectiveTime") if element is not None else None
    return next(filter(None, (_attribute(time, "."), _attribute(time, "low"), _attribute(time, "center"), _attribute(time, "high"))), None)


def _is_negated(element: Element) -> bool:
    return element.get("negationInd") in {"true", "1"}


def _is_planned(element: Element) -> bool:
    return element.get("moodCode") in {"INT", "RQO", "PRP", "PRMS", "APT", "ARQ", "GOL"}


class _Section:
    def __init__(self, element: Element) -> None:
        self.element = element
        self.title = _words(element.find("title"))
        narrative = element.find("text")
        self.texts = {item.get("ID"): item for item in (narrative.iter() if narrative is not None else ()) if item.get("ID")}

    def told(self, element: Element | None) -> str | None:
        if element is None:
            return None
        reference = element if element.tag == "reference" else element.find("reference")
        pointed = self.texts.get((reference.get("value") or "").removeprefix("#")) if reference is not None else None
        return _words(pointed) or _words(element) or None

    def name(self, code: Element | None, *, own_words: bool = False) -> str | None:
        if code is None:
            return None
        written = self.told(code.find("originalText")) or (_words(code) if code.get("nullFlavor") else None)
        written = written if written and len(written) <= MOST_NAME else None
        shown = (code.get("displayName") or "").strip() or None
        translated = next((item.get("displayName") for item in code.findall("translation") if item.get("displayName")), None)
        return (written or shown or translated) if own_words else (shown or written or translated)


Reader = Callable[[_Section, Element], Iterator[Record | str]]


def _value(section: _Section, element: Element | None) -> tuple[str | None, float | None, str | None]:
    if element is None:
        return None, None, None
    kind, written, unit = (element.get("type") or "").rpartition(":")[2], element.get("value"), element.get("unit")
    if kind.startswith("RTO"):
        sides = [_attribute(element, side) for side in ("numerator", "denominator")]
        return ":".join(filter(None, sides)) if all(sides) else None, None, None
    if kind.startswith("IVL_"):
        low, high = element.find("low"), element.find("high")
        unit = next((side.get("unit") for side in (low, high) if side is not None and side.get("unit")), None)
        return _span(low, high), None, unit
    if written is not None:
        return written, parse_plain_decimal(written), unit if unit != "1" else None
    coded = kind in {"CD", "CE", "CO", "CV"} or element.get("nullFlavor")
    return (section.name(element, own_words=True) or element.get("code") if coded else section.told(element)) or None, None, None


def _span(low: Element | None, high: Element | None) -> str | None:
    least, most = (side.get("value") if side is not None else None for side in (low, high))
    if least and most:
        return f"{least} to {most}"
    side, sign = (high, "<") if most else (low, ">")
    if side is None or not (least or most):
        return None
    return f"{sign}{'' if side.get('inclusive') == 'false' else '='}{least or most}"


def _range(section: _Section, observation: Element) -> tuple[float | None, float | None, str | None]:
    ranges = [found for found in observation.findall("referenceRange/observationRange") if found is not None]
    usual = [found for found in ranges if _attribute(found, "interpretationCode", "code") in {"N", None}]
    if len(usual) == 1:
        low, high = (parse_plain_decimal(_attribute(usual[0], f"value/{side}")) for side in ("low", "high"))
        if low is not None or high is not None:
            return low, high, None
    words = [section.told(found.find("text")) or _words(found.find("value")) for found in ranges]
    return None, None, "; ".join(filter(None, words)) or None


def _codes(code: Element | None) -> list[str]:
    return [item.get("code") or "" for item in (code, *code.findall("translation"))] if code is not None else []


def _observations(entry: Element) -> Iterator[tuple[Element, str | None, str]]:
    for organizer in (entry, *entry.iter("organizer")):
        for found in (*organizer.findall("observation"), *organizer.findall("component/observation")):
            own, around = (_attribute(item, "statusCode", "code") or "" for item in (found, organizer))
            yield found, _when(found) or _when(organizer), around if around == "nullified" else own


def _flag(section: _Section, mark: Element) -> str | None:
    code = mark.get("code") or ""
    said = section.name(mark, own_words=True) or code or None
    return lab_flag([code], said)


def _result(section: _Section, values: list[Element]) -> tuple[str | None, float | None, str | None]:
    if len(values) < 2:
        return _value(section, next(iter(values), None))
    read = [_value(section, value) for value in values]
    return "; ".join(" ".join(filter(None, (written, unit))) for written, _, unit in read if written) or None, None, None


def _results(section: _Section, entry: Element) -> Iterator[Record | str]:
    for observation, when, status in _observations(entry):
        code = observation.find("code")
        if status in NOT_KEPT or _is_planned(observation) or _is_negated(observation):
            yield f"lab result(s) {NOT_KEPT.get(status, 'only planned' if _is_planned(observation) else 'the source says were not done')}."
            continue
        written, number, unit = _result(section, observation.findall("value"))
        name, called = named_test(_codes(code), section.name(code, own_words=True))
        low, high, words = _range(section, observation)
        yield (
            "lab_results",
            {
                "test_name": name,
                "result_value": written,
                "numeric_value": number,
                "unit": unit,
                "reference_low": low,
                "reference_high": high,
                "flag": worst_flag(_flag(section, found) for found in observation.findall("interpretationCode")),
                "lab_date": _day(when),
                "notes": " ".join(filter(None, (called, f"The lab's range: {words}." if words else None))) or None,
            },
        )


def _vitals(section: _Section, entry: Element) -> Iterator[Record | str]:
    for observation, when, status in _observations(entry):
        _, number, unit = _value(section, observation.find("value"))
        metric = next((VITALS[code] for code in _codes(observation.find("code")) if code in VITALS), None) or section.name(observation.find("code"))
        if number is None or not metric:
            yield "measurement(s) with no number."
        elif status in NOT_KEPT or _is_negated(observation):
            yield "measurement(s) the source did not finish."
        else:
            yield "wearable_records", vital(metric, number, unit, moment(when))


def _medicines(section: _Section, entry: Element) -> Iterator[Record | str]:
    for given in entry.findall("substanceAdministration"):
        status = _attribute(given, "statusCode", "code") or ""
        if _is_negated(given) or status == "nullified" or given.get("moodCode") in {"RQO", "PRP", "PRMS"}:
            yield "medicine(s) the source says are not taken."
            continue
        material = given.find("consumable/manufacturedProduct/manufacturedMaterial")
        period = next((time for time in given.findall("effectiveTime") if time.find("low") is not None or time.find("high") is not None), None)
        start, end = (_day(_attribute(period, side)) for side in ("low", "high"))
        dose = given.find("doseQuantity")
        told = [section.told(found.find("text")) for found in (given, *given.findall("entryRelationship/substanceAdministration"))]
        name = section.name(material.find("code")) if material is not None else None
        told = [words for words in told if words and words != name]
        short, long = (next((words for words in told if (len(words) <= MOST_NAME) == is_short), None) for is_short in (True, False))
        measured = " ".join(filter(None, (dose.get("value"), dose.get("unit")))) if dose is not None and not long else None
        yield (
            "medications",
            {
                "name": name or (_words(material.find("name")) if material is not None else None),
                "dose": short or measured or None,
                "start_date": start,
                "end_date": end,
                "status": _medicine_status(status, end),
                "notes": f"The source writes: {long}" if long and not short else None,
            },
        )


def _medicine_status(status: str, end: str | None) -> str:
    if status in {"aborted", "cancelled"}:
        return "Stopped"
    if status in {"suspended", "held"}:
        return "Paused"
    if end and end < date.today().isoformat()[: len(end)]:
        return "Completed"
    return "Active" if status == "active" else "Unknown"


def _is_withdrawn(element: Element) -> bool:
    return _is_negated(element) or _attribute(element, "statusCode", "code") == "nullified"


def _concerns(entry: Element) -> Iterator[tuple[Element, bool]]:
    for observation in entry.findall("observation"):
        yield observation, _is_withdrawn(observation)
    for act in entry.findall("act"):
        for link in act.findall("entryRelationship"):
            for observation in link.findall("observation") if link.get("typeCode") != "REFR" else ():
                yield observation, _is_withdrawn(act) or _is_withdrawn(observation)


def _no_longer(section: _Section, observation: Element) -> str | None:
    for item in observation.iterfind("entryRelationship/observation"):
        said = (section.name(item.find("value")) or "").casefold()
        if _attribute(item, "code", "code") == "33999-4" and said in {"inactive", "resolved", "remission"}:
            return f"The source lists this as {'in remission' if said == 'remission' else said}."
    return None


def _allergies(section: _Section, entry: Element) -> Iterator[Record | str]:
    for observation, is_withdrawn in _concerns(entry):
        if is_withdrawn:
            yield "allergy entries that say there is no allergy."
            continue
        entity = observation.find("participant/participantRole/playingEntity")
        reactions = [found for found in observation.findall("entryRelationship") if found.get("typeCode") == "MFST"]
        severities = [item.find("value") for item in observation.iter("observation") if _attribute(item, "code", "code") == "SEV"]
        ended = _day(_attribute(observation, "effectiveTime/high"))
        name = section.name(entity.find("code"), own_words=True) if entity is not None else None
        yield (
            "allergies",
            {
                "allergen": name or (_words(entity.find("name")) if entity is not None else None),
                "reaction": ", ".join(filter(None, (section.name(found.find("observation/value"), own_words=True) for found in reactions))) or None,
                "severity": worst_severity(section.name(found) for found in severities),
                "notes": f"The source says this ended on {ended}." if ended else _no_longer(section, observation),
            },
        )


def _problems(section: _Section, entry: Element) -> Iterator[Record | str]:
    for observation, is_withdrawn in _concerns(entry):
        if is_withdrawn:
            yield "problem(s) the source says are not there."
            continue
        ended = _day(_attribute(observation, "effectiveTime/high"))
        yield (
            "conditions",
            {
                "condition_name": section.name(observation.find("value")),
                "noted_date": _day(_attribute(observation, "effectiveTime") or _attribute(observation, "effectiveTime/low")),
                "notes": f"The source gives an end date of {ended}." if ended else _no_longer(section, observation),
            },
        )


def _vaccines(section: _Section, entry: Element) -> Iterator[Record | str]:
    for given in entry.findall("substanceAdministration"):
        if _is_negated(given) or _is_planned(given) or _attribute(given, "statusCode", "code") in NOT_KEPT:
            yield "vaccine(s) the source says were not given."
            continue
        material = given.find("consumable/manufacturedProduct/manufacturedMaterial")
        vaccine = material.find("code") if material is not None else None
        name = section.name(vaccine) or next((VACCINES[code] for code in _codes(vaccine) if code in VACCINES), None)
        lot = _words(material.find("lotNumberText")) if material is not None else ""
        title = f"Vaccine: {name}" if name else None
        yield "health_entries", {"entry_date": _day(_when(given)), "title": title, "body_system": "Immune/Allergy", "note": f"Lot {lot}." if lot else None}


def _procedures(section: _Section, entry: Element) -> Iterator[Record | str]:
    for kind in ("procedure", "act", "observation"):
        for done in entry.findall(kind):
            if _is_negated(done) or _is_planned(done) or _attribute(done, "statusCode", "code") not in {"completed", None}:
                yield "procedure(s) not finished."
                continue
            name = section.name(done.find("code"))
            yield "health_entries", {"entry_date": _day(_when(done)), "title": f"Procedure: {name}" if name else None}


def _encounters(section: _Section, entry: Element) -> Iterator[Record | str]:
    for visit in entry.findall("encounter"):
        if _is_negated(visit) or _is_planned(visit) or _attribute(visit, "statusCode", "code") in NOT_KEPT:
            yield "visit(s) planned or canceled."
            continue
        person = visit.find("performer/assignedEntity/assignedPerson/name")
        places = [found.find("participantRole/playingEntity/name") for found in visit.findall("participant") if found.get("typeCode") == "LOC"]
        yield (
            "appointments",
            {
                "appointment_date": _day(_when(visit)),
                "title": section.name(visit.find("code")) or "Visit",
                "provider": _words(person) or None,
                "location": next(filter(None, map(_words, places)), None),
                "status": "Completed",
            },
        )


READERS: dict[str, tuple[str, Reader]] = {
    "30954-2": ("lab result", _results),
    "8716-3": ("measurement", _vitals),
    "10160-0": ("medicine", _medicines),
    "48765-2": ("allergy", _allergies),
    "11450-4": ("problem", _problems),
    "11369-6": ("vaccine", _vaccines),
    "47519-4": ("procedure", _procedures),
    "46240-8": ("visit", _encounters),
}


def _full_name(element: Element | None) -> str | None:
    if element is None:
        return None
    parts = [_words(part) for kind in ("given", "family") for part in element.findall(kind)]
    return " ".join(filter(None, parts)) or _words(element) or None


def read(root: Element) -> Summary:
    people = root.findall("recordTarget/patientRole/patient")
    if len(people) != 1:
        raise ValueError("This summary does not name exactly one patient.")
    summary = Summary(_full_name(people[0].find("name")), _day(_attribute(people[0], "birthTime")))
    for element in root.iter("section"):
        section = _Section(element)
        code = _attribute(element, "code", "code") or ""
        if code not in READERS:
            if element.find("entry") is not None or _words(element.find("text")):
                summary.skipped[f"section this app does not keep: {section.title or 'untitled'}."] += 1
            continue
        kind, reader = READERS[code]
        entries = element.findall("entry")
        if not entries and section.element.find("text") is not None:
            summary.skipped[f"section written only as text, which this app cannot sort into records: {section.title or kind}."] += 1
        for entry in entries:
            read = list(reader(section, entry))
            if not read:
                summary.skipped[f"entry this app could not read under {section.title or kind}."] += 1
            for found in read:
                if isinstance(found, str):
                    summary.skipped[found] += 1
                    continue
                table, data = found[0], with_whole_dates(*found)
                if problem := NO_RESULT if has_no_result(table, data) else says_none(table, data) or problems_of(table, data):
                    name = data.get(SAME_RECORD[table][0]) or "no name"
                    summary.skipped[f"{kind} not saved ({name}): {problem}"] += 1
                else:
                    summary.records.append((table, data))
    return summary
