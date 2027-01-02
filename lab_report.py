from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import clinical_codes
import db
import hospital_records
import incoming
from validation import parse_plain_decimal

LONGEST_LINE = 200
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"
WORDS = r"negative|positive|non[- ]?reactive|reactive|not detected|detected|none seen|trace|clear|yellow"
DAY = r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}"
UNIT = r"%(?: of total hgb)?|(?:x ?)?10[\^*]?[0-9E]+/[µμu]?L|[A-Za-zµμ]+(?:/[A-Za-z0-9.^]+)+|(?:mmol|mg|g|ng|pg|fL|IU|U|mEq|sec|seconds|mm|ratio)(?![A-Za-z])"
LIMIT = r"<=|>=|[<>] ?or ?=|[<>≤≥]"
SAID_LIMIT = rf"{LIMIT}|(?:less|greater|more) than"
UNSURE_NAME = re.compile(r"(?:[-–+~=<>≤≥]|\b(?:about|approx\.?|up to|at least|at most|under|over|below|above|than))$", re.IGNORECASE)
SAYS_A_RESULT = re.compile(rf"\d|\b(?:{WORDS})\W*$", re.IGNORECASE)
RANGE = rf"(?:{NUMBER})\s?[-–]\s?(?:{NUMBER})|(?:{LIMIT})\s?(?:{NUMBER})|{WORDS}|not estab\."
FLAGS = {
    "h": "High",
    "high": "High",
    "l": "Low",
    "low": "Low",
    "a": "Abnormal",
    "ab": "Abnormal",
    "abnormal": "Abnormal",
    "c": "Critical",
    "critical": "Critical",
    "hh": "Critical",
    "ll": "Critical",
    "n": "Normal",
    "normal": "Normal",
}
FLAG = "|".join(sorted(FLAGS, key=len, reverse=True))
RESULT = re.compile(
    rf"(?P<test_name>[A-Za-z][^\^\ufffd]*?)(?: 0\d|\^\d\d?)? (?P<result_value>(?:(?:{SAID_LIMIT}) ?)?(?:{NUMBER})|{WORDS})(?: (?P<flag>{FLAG}))?"
    rf"(?: (?:{NUMBER}|{WORDS}) (?:{DAY}))?(?: (?P<unit>{UNIT}))?(?: (?P<range>{RANGE}))?(?: (?P<unit_after>{UNIT}))?(?: \(calc\))?(?: 0\d)?",
    re.IGNORECASE,
)
LOOSE_NUMBER = re.compile(rf"(?:^| )(?:[<>]=? ?)?(?:{NUMBER})(?: |$)")
BETWEEN = re.compile(rf"({NUMBER})\s?[-–]\s?({NUMBER})")
ONE_END = re.compile(rf"({LIMIT})\s?({NUMBER})", re.IGNORECASE)
NAMED = re.compile(r"(?:patient(?: name)?|^name) ?: ?(?P<name>[A-Za-z][A-Za-z'., -]*?)(?= (?:dob|date of birth|born|sex|gender|age|mrn|id)\b|$)", re.IGNORECASE)
BORN = re.compile(rf"(?:dob|date of birth|born) ?:? ?({DAY})", re.IGNORECASE)
TAKEN = re.compile(rf"(?:date collected|collected|collection date|date drawn|drawn) ?:? ?({DAY})", re.IGNORECASE)


def _day(written: str) -> str | None:
    try:
        if "-" in written:
            return date.fromisoformat(written).isoformat()
        month, day, year = map(int, written.split("/"))
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _number(written: str) -> float | None:
    return parse_plain_decimal(written.replace(",", ""))


def _ends(written: str, value: float | None) -> tuple[float | None, float | None]:
    if found := BETWEEN.fullmatch(written):
        return _number(found[1]), _number(found[2])
    found = ONE_END.fullmatch(written)
    if not found or (_number(found[2]) == value and not re.search("[=≤≥]", found[1])):
        return None, None
    limit = _number(found[2])
    return (None, limit) if found[1][0] in "<≤" else (limit, None)


def read_line(line: str) -> dict | None:
    found = RESULT.fullmatch(line) if len(line) <= LONGEST_LINE else None
    if not found or LOOSE_NUMBER.search(found["test_name"]) or UNSURE_NAME.search(found["test_name"]) or (found["unit"] and found["unit_after"]):
        return None
    flag, unit, written = FLAGS.get((found["flag"] or "").lower(), ""), found["unit"] or found["unit_after"] or "", found["range"] or ""
    if not (flag or unit or written) or (len(found["flag"] or "") == 1 and not unit):
        return None
    value = _number(found["result_value"])
    if value is not None and not (flag or unit) and re.fullmatch(WORDS, written, re.IGNORECASE):
        return None
    low, high = _ends(written, value)
    return {
        "test_name": found["test_name"].rstrip(" :"),
        "result_value": found["result_value"],
        "numeric_value": value,
        "unit": unit,
        "flag": flag,
        "range": written,
        "reference_low": low,
        "reference_high": high,
    }


def _with_shared_name(row: dict) -> dict:
    name, said = clinical_codes.printed_test(row["test_name"]) if row["numeric_value"] is not None else (row["test_name"], None)
    return row | {"test_name": name, "said": said}


def _lines(text: str) -> Iterator[tuple[int, str]]:
    for number, line in enumerate(text.splitlines()):
        if plain := " ".join(line.split()):
            yield number, plain


def read(text: str, person: dict) -> dict:
    lines = list(_lines(text))
    whole = "\n".join(line for _, line in lines)
    names = sorted({found["name"].strip(" ,") for _, line in lines for found in NAMED.finditer(line)})
    births = {day for found in BORN.findall(whole) if (day := _day(found))}
    taken = {day for found in TAKEN.findall(whole) if (day := _day(found)) and day <= date.today().isoformat()}
    if len(births) > 1:
        raise ValueError(hospital_records.SEVERAL)
    for name in names or [None]:
        hospital_records.check_person(name, next(iter(births), None), person, "report")
    bare = {number: " ".join(BORN.sub("", TAKEN.sub("", line)).split()) for number, line in lines}
    rows = [
        {"line": number, "written": line, **_with_shared_name(row)}
        for number, line in lines
        if (len(taken) < 2 or not TAKEN.search(line)) and (row := read_line(bare[number]))
    ]
    known = {row["line"] for row in rows}
    unread = [line for number, line in lines if number not in known and SAYS_A_RESULT.search(line) and (bare[number] == line or read_line(bare[number]))]
    return {"patient": names[0] if names else None, "collected": taken.pop() if len(taken) == 1 else None, "rows": rows, "unread": unread}


def _record(row: dict, collected: str) -> tuple[str, dict]:
    written_range = f"Range as written: {row['range']}." if row["range"] and not BETWEEN.fullmatch(row["range"]) else None
    notes = " ".join(filter(None, ("Read from a lab report.", row["said"], written_range)))
    return "lab_results", {key: value for key, value in row.items() if key not in {"line", "written", "range", "said"}} | {
        "lab_date": collected,
        "notes": notes,
    }


def save(text: str, chosen: set[int], collected: date, person: dict, db_path: Path | str) -> dict:
    report = read(text, person)
    rows = [row for row in report["rows"] if row["line"] in chosen]
    if not rows or len(rows) != len(chosen):
        raise ValueError("Choose results from the report as it was read.")
    if collected > date.today():
        raise ValueError("The day the sample was taken cannot be in the future.")
    with db.write_transaction(db_path) as connection:
        added, already_there, differing = incoming.save_new((_record(row, collected.isoformat()) for row in rows), person["id"], connection, db_path)
    return {
        "imported": dict(added),
        "added": added.total(),
        "already_there": already_there,
        "patient": report["patient"],
        "skipped": [f"{count} {what}" for what, count in differing.items()],
    }
