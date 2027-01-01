from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean, median, quantiles

import services
import visit_services as visits
from body_map_config import get_default_record_mapping
from health_library import MEDLINE, topic_for
from insights import URGENT_WARNING
from models import is_source_flagged
from validation import number_after_edit
from visit_services import PRESSURE, Database, Rows, count_of, day_text, number_text, text_of

URGENCIES = ("now", "soon", "visit")
ADULT = 18
STEADY = 0.03
STEADY_ROOM = 0.1
STEADY_WITHIN = {"Temperature": 0.3, "Oxygen Saturation": 1}
ADDS_UP = {"Steps", "Active Minutes"}
TO_KILOGRAMS = {"kg": 1, "kgs": 1, "kilograms": 1, "lb": 0.45359237, "lbs": 0.45359237, "pounds": 0.45359237}
PRESSURE_UNITS = {"", "mmhg", "mm[hg]"}
NEAR_EDGE = 0.15
MOST_POINTS = 60
TALKING = f"{MEDLINE}talkingwithyourdoctor.html"
HIGH_PRESSURE, VERY_HIGH_PRESSURE = (130, 80), (180, 120)
WORRYING = {
    "Steps": -1,
    "Active Minutes": -1,
    "Sleep": -1,
    "Oxygen Saturation": -1,
    "Heart Rate Variability": -1,
    "Peak Flow": -1,
    "Heart Rate": 1,
    "Resting Heart Rate": 1,
    "Glucose": 1,
}
RED_FLAGS = re.compile(
    r"\b(?:chest pains?|stroke symptoms?|severe shortness of breath|(?:trouble|difficulty) breathing|(?:can't|cannot|can not) breathe"
    r"|severe allergic reactions?|anaphyla\w+|suicidal(?: \w+)?|severe bleeding|faint(?:ing|ed|s)|passed out|loss of consciousness|lost consciousness)\b",
    re.IGNORECASE,
)
DENIED = re.compile(
    r"(?:\b(?:not|never|\w+n't)\s+(?:(?:any|had|having|have|been)\s+)*"
    r"|\b(?:no|never had|without|den(?:y|ies|ied)|negative for)\s+(?:(?:any|signs? of|new|recent|other|history of)\s+)*"
    r"(?:(?:[\w'-]+\s+){0,2}[\w'-]+(?:,?\s+n?or\s+|,\s+))*(?:(?<=or )|(?<!, )))$",
    re.IGNORECASE,
)
WORSE_THAN_EVER = re.compile(r"\s+(?:like|this|that|so|as|until|before today)\b", re.IGNORECASE)
CLASSES = {
    "penicillin": re.compile(r"\w+cillin|augmentin"),
    "sulfa": re.compile(r"sulfa(?!te)\w*|sulfonamide|bactrim|septra"),
    "nsaid": re.compile(r"ibuprofen|naproxen|aspirin|diclofenac|ketorolac|meloxicam|advil|motrin|aleve"),
}
NOT_A_NAME = {
    "sulfate",
    "sodium",
    "potassium",
    "calcium",
    "magnesium",
    "chloride",
    "hydrochloride",
    "acetate",
    "phosphate",
    "citrate",
    "tartrate",
    "succinate",
    "maleate",
    "fumarate",
    "besylate",
    "mesylate",
    "carbonate",
    "gluconate",
    "vitamin",
    "tablet",
    "capsule",
    "cream",
    "ointment",
    "injection",
    "solution",
    "suspension",
    "spray",
    "inhaler",
    "patch",
    "extended",
    "release",
    "delayed",
    "strength",
    "allergy",
    "medicine",
    "medication",
    "antibiotic",
    "daily",
    "drug",
}


Paired = dict[tuple[str, str], list[tuple[str, str, float]]]


def _days_ago(day: date) -> int:
    return (date.today() - day).days


def _parts(name: str) -> list[str]:
    mapping = get_default_record_mapping(name)
    return [part.id for part in mapping.body_parts] if mapping else ["general_body"]


@dataclass(frozen=True)
class Concern:
    kind: str
    urgency: str
    title: str
    seen: str
    why: str
    ask: str
    about: str
    table: str
    rows: Rows
    learn: str | None = None

    def out(self, asked: set[str]) -> dict:
        topic = topic_for(self.about)
        return {
            "id": f"{self.kind}:{self.table}:{self.rows[0]['id']}",
            "urgency": self.urgency,
            "title": self.title,
            "seen": self.seen,
            "why": self.why,
            "ask": self.ask,
            "asked": self.ask in asked,
            "parts": _parts(self.about),
            "learn": self.learn or (topic.learn if topic else TALKING),
            "records": [{"table": self.table, "id": row["id"]} for row in self.rows],
        }


def _range_text(low: float | None, high: float | None) -> str:
    if not low and high is not None:
        return f"up to {number_text(high)}"
    if high is None:
        return f"{number_text(low or 0)} or more"
    return f"{number_text(low or 0)} to {number_text(high)}"


def _place(value: float | None, low: float | None, high: float | None) -> str | None:
    if value is None or (low is None and high is None):
        return None
    if low is not None and value < low:
        return "below"
    return "above" if high is not None and value > high else "inside"


def _direction(first: float, last: float, within: float | None = None) -> str:
    if abs(last - first) <= (STEADY * abs(first) if within is None else min(within, STEADY * abs(first))):
        return "steady"
    return "up" if last > first else "down"


def _moved(points: Rows, within: float | None = None) -> tuple[str | None, str]:
    if len(points) < 2 or points[0]["date"][:10] == points[-1]["date"][:10]:
        return None, ""
    direction = _direction(points[0]["value"], points[-1]["value"], within)
    day = services.day_of(points[0]["date"])
    since = f"{points[0]['text']} on {day_text(day)}" if day else points[0]["text"]
    return direction, {"steady": f"About the same as {since}.", "up": f"Higher than {since}.", "down": f"Lower than {since}."}[direction]


def _sentence(*parts: str) -> str:
    return " ".join(filter(None, parts))


def _lab_measure(rows: list[tuple[date, dict]]) -> dict:
    latest = rows[-1][1]
    unit = text_of(latest.get("unit"))
    points = []
    for _, row in rows:
        written = text_of(row.get("result_value"))
        value = number_after_edit(written, services.as_number(row.get("numeric_value"))) if written else services.as_number(row.get("numeric_value"))
        if value is not None and text_of(row.get("unit")) == unit:
            points.append({"date": row["lab_date"], "value": float(value), "text": written or number_text(value), "flag": text_of(row.get("flag")) or None})
    newest = points[-1]["value"] if points and points[-1]["date"] == latest["lab_date"] else None
    low, high = (services.as_number(latest.get(f"reference_{side}")) for side in ("low", "high"))
    place, flag = _place(newest, low, high), text_of(latest.get("flag"))
    if place:
        compared = f"{place.capitalize()} the lab's range, {_range_text(low, high)}."
    elif flag == "Normal":
        compared = "The lab marked it Normal."
    elif low is None and high is None:
        compared = "The lab gave no range to compare this with."
    else:
        compared = f"The lab's range is {_range_text(low, high)}."
    if is_source_flagged(flag):
        compared += f" The lab flagged it {flag}."
    direction, moved = _moved(points, None if low is None or high is None else STEADY_ROOM * (high - low)) if newest is not None else (None, "")
    return {
        "id": f"lab_results:{latest['id']}",
        "kind": "lab",
        "name": latest["test_name"],
        "unit": unit,
        "latest": visits.result_text(latest),
        "date": latest["lab_date"],
        "flag": flag or None,
        "low": low,
        "high": high,
        "place": place,
        "direction": direction,
        "said": _sentence(compared, moved),
        "points": points[-MOST_POINTS:],
    }


def _usual(points: Rows) -> tuple[Rows, tuple[float, float, float] | None]:
    newest = services.day_of(points[-1]["date"]) or date.today()
    week = [point for point in points if (services.day_of(point["date"]) or date.min) > newest - timedelta(days=7)]
    recent = week if len(week) >= 3 else [point for point in points[-3:] if (services.day_of(point["date"]) or date.min) > newest - timedelta(days=30)]
    start = (services.day_of(recent[0]["date"]) or newest) - timedelta(days=90)
    earlier = [point["value"] for point in points[: -len(recent)] if (services.day_of(point["date"]) or date.min) >= start]
    if len(earlier) < 6:
        return recent, None
    cuts = quantiles(earlier, n=20, method="inclusive")
    return recent, (cuts[0], median(earlier), cuts[-1])


def _points(rows: list[tuple[str, str, float]]) -> Rows:
    return [{"date": moment, "value": value, "text": text, "flag": None} for moment, text, value in rows]


def _reading_measure(metric: str, unit: str, rows: list[tuple[str, str, float]]) -> dict:
    points = _points(rows)
    direction, moved = _moved(points, STEADY_WITHIN.get(metric))
    is_paired = all("/" in point["text"] for point in points)
    if is_paired:
        lower = [{**point, "value": float(str(point["text"]).split("/")[1])} for point in points]
        if _moved(lower)[0] != direction:
            direction, moved = None, f"It was {points[0]['text']} on {visits.day_text(services.day_of(points[0]['date']) or date.today())}."
    usual = None if is_paired else _usual(points)[1]
    spread = f"Most of the earlier ones were between {number_text(round(usual[0], 1))} and {number_text(round(usual[2], 1))}." if usual else ""
    return {
        "id": f"wearable_records:{metric}:{unit}",
        "kind": "reading",
        "name": metric,
        "unit": unit,
        "latest": f"{points[-1]['text']} {unit}".strip(),
        "date": points[-1]["date"],
        "flag": None,
        "low": None,
        "high": None,
        "place": None,
        "direction": direction,
        "said": _sentence(moved, spread) or ("This is the only reading so far." if len(points) == 1 else "All the readings are from one day."),
        "points": points[-MOST_POINTS:],
    }


def measures(person_id: int, db_path: Database = None) -> Rows:
    tests = defaultdict(list)
    for day, row in visits.dated_rows(services.list_items("lab_results", person_id, db_path=db_path), "lab_date"):
        tests[text_of(row["test_name"]).casefold()].append((day, row))
    readings = visits.paired_readings(services.list_items("wearable_records", person_id, db_path=db_path))
    found = [_lab_measure(rows) for rows in tests.values()]
    found += [_reading_measure(metric, unit, rows) for (metric, unit), rows in readings.items()]
    for item in found:
        topic = topic_for(item["name"])
        item |= {"about": topic.about if topic else None, "learn": topic.learn if topic else None, "parts": _parts(item["name"])}
    return sorted(found, key=lambda item: (not is_source_flagged(item["flag"]), item["kind"], item["name"].casefold()))


def _edge_note(item: dict) -> str:
    low, high, values = item["low"], item["high"], [point["value"] for point in item["points"][-3:]]
    if item["place"] != "inside" or high is None or len(values) < 3:
        return ""
    room = NEAR_EDGE * (high - (low or 0))
    if values[0] < values[1] < values[2] and high - values[2] < room:
        return "top"
    return "bottom" if low and values[0] > values[1] > values[2] and values[2] - low < room else ""


def _lab_concerns(items: Rows, labs: dict[int, dict], voice: tuple[str, str, str]) -> list[Concern]:
    mine, me, _ = voice
    found = []
    for item in (item for item in items if item["kind"] == "lab"):
        row = labs[int(item["id"].split(":")[1])]
        day = services.day_of(row["lab_date"])
        if day is None:
            continue
        name, flag, age = row["test_name"], text_of(row.get("flag")), _days_ago(day)
        seen = _sentence(f"{item['latest']} on {day_text(day)}.", item["said"], f"No newer {name} result is recorded." if age > 180 else "")
        why = item["about"] or "The lab marked this result, and your doctor can say what it means."
        question = f"{mine[0].upper()}{mine[1:]} {name} was {item['latest']} on {day_text(day)}"
        if is_source_flagged(flag):
            urgency = "soon" if flag == "Critical" and age <= 14 else "visit"
            found.append(
                Concern(
                    "flagged",
                    urgency,
                    f"{name} was flagged {flag}",
                    seen,
                    why,
                    visits.ask_about_result(row, day, mine, me),
                    about=name,
                    table="lab_results",
                    rows=[row],
                )
            )
        elif item["place"] in {"above", "below"} and flag in {"", "Unknown"}:
            ask = f"{question}, {item['place']} the lab's range. What does that mean for {me}?"
            found.append(Concern("outside", "visit", f"{name} is {item['place']} the lab's range", seen, why, ask, about=name, table="lab_results", rows=[row]))
        elif edge := _edge_note(item):
            title = f"{name} is moving toward the {edge} of the lab's range"
            ask = f"{question}. It is inside the lab's range but has moved the same way three times. Is that worth watching?"
            found.append(Concern("edge", "visit", title, seen, why, ask, about=name, table="lab_results", rows=[row]))
    return found


def _undated_concerns(labs: Rows, voice: tuple[str, str, str]) -> list[Concern]:
    return [
        Concern(
            "undated",
            "visit",
            f"{row['test_name']} was flagged {row['flag']}",
            f"{visits.result_text(row)}. No date is recorded, so it may be old.",
            "The lab marked this result, and your doctor can say what it means.",
            f"{voice[0][0].upper()}{voice[0][1:]} {row['test_name']} was {visits.result_text(row)}, and the lab flagged it {row['flag']}. Does that still matter?",
            about=row["test_name"],
            table="lab_results",
            rows=[row],
        )
        for row in services.newest_of_each_test(labs)
        if services.day_of(row.get("lab_date")) is None and is_source_flagged(row.get("flag"))
    ]


def _critical_concerns(person_id: int, db_path: Database) -> list[Concern]:
    found = []
    for lab, newest, ask in visits.critical_before(person_id, date.today() - timedelta(days=90), db_path):
        day = services.day_of(lab["lab_date"])
        if day is None:
            continue
        number = number_after_edit(newest.get("result_value"), services.as_number(newest.get("numeric_value")))
        place = _place(number, services.as_number(newest.get("reference_low")), services.as_number(newest.get("reference_high")))
        flag = text_of(newest.get("flag"))
        is_better = place == "inside" or flag == "Normal"
        found.append(
            Concern(
                "critical",
                "visit" if is_better else "soon",
                f"{lab['test_name']} was Critical on {day_text(day)}",
                _sentence(
                    f"It was {visits.result_text(lab)}.",
                    f"The newest result, {visits.result_text(newest)}, {f'was marked {flag}' if flag else 'has no flag'}."
                    if visits.has_result(newest)
                    else "The newest one has no result written down.",
                    f"It is {place} the lab's range." if place else "",
                ),
                "A result this far out is worth going over once more, even after a better one.",
                ask,
                about=lab["test_name"],
                table="lab_results",
                rows=[lab, newest],
            )
        )
    return found


def _reading_concerns(items: Rows, rows: Rows, paired: Paired, voice: tuple[str, str, str]) -> list[Concern]:
    mine, _, _ = voice
    found = []
    for item in items:
        sign = WORRYING.get(item["name"])
        day = services.day_of(item["date"])
        if item["kind"] != "reading" or not sign or day is None or _days_ago(day) > 30:
            continue
        points = _points(paired[item["name"], item["unit"]])
        if item["name"] in ADDS_UP:
            points = [point for point in points if services.day_of(point["date"]) != day]
        if not points:
            continue
        recent, usual = _usual(points)
        if usual is None:
            continue
        low, middle, high = usual
        average = mean(point["value"] for point in recent)
        least = 3 if item["name"] == "Oxygen Saturation" else abs(middle) * 0.1
        is_outside = average < low if sign < 0 else average > high
        if not is_outside or abs(average - middle) < least:
            continue
        name, side, unit = item["name"], "lower" if sign < 0 else "higher", item["unit"]
        now, before = (f"{number_text(round(value, 1))} {unit}".strip() for value in (average, middle))
        source = next(row for row in rows if row["metric_type"] == name and text_of(row["timestamp"]) == item["date"])
        found.append(
            Concern(
                "unusual",
                "visit",
                f"{name} has been {side} than usual",
                f"The last {len(recent)} readings average {now}. Before that, {before} was typical.",
                f"{item['about'] or ''} This compares the readings only with earlier ones of the same kind.".strip(),
                f"{mine[0].upper()}{mine[1:]} {name.lower()} has averaged {now} lately, and {before} was typical before. Could something be behind that?",
                about=name,
                table="wearable_records",
                rows=[source],
            )
        )
    return found


def _pressures(paired: Paired) -> Rows:
    found = [
        {"name": name, "text": text, "date": moment, "day": day, "upper": float(text.split("/")[0]) if "/" in text else value if name == visits.SYSTOLIC else 0}
        | {"lower": float(text.split("/")[1]) if "/" in text else value if name == visits.DIASTOLIC else 0}
        for (name, unit), readings in paired.items()
        if name in {PRESSURE, visits.SYSTOLIC, visits.DIASTOLIC} and re.sub(r"\s", "", unit).casefold() in PRESSURE_UNITS
        for moment, text, value in readings
        if (day := services.day_of(moment)) and -1 <= _days_ago(day) <= 30 and (name != PRESSURE or "/" in text)
    ]
    return sorted(found, key=lambda reading: services.moment_of(reading["date"]) or (reading["day"], 0))


def _pressure_text(reading: dict) -> str:
    return f"{reading['text']} mmHg" if "/" in reading["text"] else f"{reading['name']} {reading['text']} mmHg"


def _pressure_concerns(paired: Paired, rows: Rows, voice: tuple[str, str, str], *, is_adult: bool) -> list[Concern]:
    readings = _pressures(paired)
    if not readings:
        return []
    owner = voice[0][0].upper() + voice[0][1:]
    newest = readings[-1]

    def raised(urgency: str, title: str, seen: str, why: str, ask: str, at: dict) -> list[Concern]:
        metrics = {visits.SYSTOLIC, visits.DIASTOLIC}
        source = next(row for row in rows if row["metric_type"] in metrics and text_of(row["timestamp"]) == at["date"])
        return [Concern("pressure", urgency, title, seen, why, ask, about=PRESSURE, table="wearable_records", rows=[source])]

    very_high = [item for item in readings if item["upper"] > VERY_HIGH_PRESSURE[0] or item["lower"] > VERY_HIGH_PRESSURE[1]]
    if very_high:
        worst = very_high[-1]
        text, age = f"{_pressure_text(worst)} on {day_text(worst['day'])}", _days_ago(worst["day"])
        why = (
            "Wait five minutes and measure again. If it is still this high, contact a doctor right away. "
            "If there is also chest pain, trouble breathing, weakness, numbness, or trouble seeing or speaking, call emergency services now."
        )
        since = "" if worst is newest else f"The newest reading is {_pressure_text(newest)}."
        ask = f"{owner} home blood pressure was {text}. What should happen if it is that high again?"
        return raised("now" if age <= 2 else "soon", "A very high blood pressure reading", _sentence(f"{text}.", since), why, ask, worst)

    points = [{"date": item["date"], "value": item["upper"], "lower": item["lower"]} for item in readings if "/" in item["text"]]
    recent = _usual(points)[0] if points else []
    average = [round(mean(point[side] for point in recent)) for side in ("value", "lower")] if recent else [0, 0]
    if not is_adult or len(recent) < 3 or (average[0] < HIGH_PRESSURE[0] and average[1] < HIGH_PRESSURE[1]):
        return []
    text = f"{average[0]}/{average[1]} mmHg"
    return raised(
        "visit",
        "Home blood pressure has been on the high side",
        f"The last {len(recent)} readings average {text}. For adults, 130/80 or more is called high.",
        f"{topic.about if (topic := topic_for(PRESSURE)) else ''} Only a doctor can say whether someone has high blood pressure.",
        f"{owner} last {len(recent)} home blood pressure readings average {text}. Is that where it should be?",
        recent[-1],
    )


def _weight_concerns(paired: Paired, rows: Rows, voice: tuple[str, str, str]) -> list[Concern]:
    weighed: Rows = [
        {"date": moment, "day": day, "value": value * TO_KILOGRAMS[unit.casefold()], "text": f"{text} {unit}", "unit": unit}
        for (name, unit), readings in paired.items()
        if name == "Weight" and unit.casefold() in TO_KILOGRAMS
        for moment, text, value in readings
        if (day := services.day_of(moment))
    ]
    if not weighed:
        return []
    weighed.sort(key=lambda item: services.moment_of(item["date"]) or (item["day"], 0))
    last = weighed[-1]
    day = last["day"]
    top = max((item for item in weighed if item["day"] >= day - timedelta(days=365)), key=lambda item: item["value"])
    if _days_ago(day) > 60 or round(last["value"], 6) >= round(top["value"] * 0.95, 6):
        return []
    start = services.day_of(top["date"]) or day
    source = next(row for row in rows if row["metric_type"] == "Weight" and text_of(row["timestamp"]) == last["date"])
    lost = f"{number_text(round((top['value'] - last['value']) / TO_KILOGRAMS[last['unit'].casefold()], 1))} {last['unit']}"
    return [
        Concern(
            "weight",
            "visit",
            "Weight is down by more than 5%",
            f"{last['text']} on {day_text(day)}, from {top['text']} on {day_text(start)}.",
            "If this was planned, there is nothing to raise. If it was not, doctors want to hear about a loss this size.",
            f"{voice[0][0].upper()}{voice[0][1:]} weight has gone down by {lost} since {day_text(start)}. Should we look into why?",
            about="Weight",
            table="wearable_records",
            rows=[source],
            learn=f"{MEDLINE}ency/article/003107.htm",
        )
    ]


def _has_red_flag(text: str) -> bool:
    for clause in re.split(r"[.;!?\n]|\bbut\b|\bhowever\b", text, flags=re.IGNORECASE):
        for found in RED_FLAGS.finditer(clause):
            if not DENIED.search(clause[: found.start()]) or WORSE_THAN_EVER.match(clause[found.end() :]):
                return True
    return False


def _note_concerns(entries: Rows, voice: tuple[str, str, str]) -> list[Concern]:
    wrote = voice[2]
    recent = [(day, row) for day, row in reversed(visits.dated_rows(entries, "entry_date")) if 0 <= _days_ago(day) <= 90]
    repeated = Counter(text_of(row["title"]).casefold() for _, row in recent if row.get("severity"))
    found, told = [], set()
    for day, row in recent:
        title, severity = visits.short(row["title"]), services.as_number(row.get("severity")) or 0
        seen = f"Written down on {day_text(day)}" + (f", severity {number_text(severity)} of 10." if severity else ".")
        ask = f'{wrote} wrote down "{title}" on {day_text(day)}. Is there anything to follow up?'
        times = repeated[text_of(row["title"]).casefold()]
        if _has_red_flag(f"{text_of(row['title'])}. {text_of(row.get('note'))}") and _days_ago(day) <= 30:
            kind, why, urgency = "urgent", URGENT_WARNING, "now" if _days_ago(day) <= 1 else "soon"
        elif severity >= visits.SEVERE:
            kind, why, urgency = "severe", "It was written down as severe, so it is worth telling a doctor about even if it has passed.", "visit"
        elif times >= 3 and title.casefold() not in told:
            kind, why, urgency = "repeated", "Something that keeps coming back is worth mentioning.", "visit"
            seen = f"Written down {count_of(times, 'time')} in the last 90 days, most recently on {day_text(day)}."
            ask = f'{wrote} wrote down "{title}" {times} times in the last 90 days. What could be behind it?'
        else:
            continue
        told.add(title.casefold())
        if severity >= visits.SEVERE and kind != "repeated":
            ask = visits.ask_about_note(row, day, wrote)
        found.append(Concern(kind, urgency, title, seen, why, ask, about=title, table="health_entries", rows=[row]))
    return found


def _names_in(text: object) -> set[str]:
    words = {re.sub(r"(?<=[a-z]{4})s$", "", word) for word in re.findall(r"[a-z]+", text_of(text).casefold()) if len(word) >= 5}
    return {name for name, members in CLASSES.items() if any(name == word or members.fullmatch(word) for word in words)} | (words - NOT_A_NAME)


def _is_same_medicine(medicine: object, allergen: object) -> bool:
    one, other = text_of(medicine).casefold(), text_of(allergen).casefold()
    shared = _names_in(one) & _names_in(other)
    is_about_class = any(name in other for name in CLASSES)
    return bool(shared - CLASSES.keys() or (shared and is_about_class) or re.search(rf"\b{re.escape(other)}\b", one))


def _medicine_concerns(medicines: Rows, allergies: Rows, voice: tuple[str, str, str]) -> list[Concern]:
    found = [
        Concern(
            "allergy",
            "soon",
            f"{row['name']} and the {allergy['allergen']} allergy",
            f"{row['name']} is listed as taken now, and {allergy['allergen']} is listed as an allergy.",
            "Both records may be right. A pharmacist or doctor can check before the next dose.",
            f"{row['name']} and an allergy to {allergy['allergen']} are both on record. Is this medicine safe for {voice[1]}?",
            about=row["name"],
            table="medications",
            rows=[row],
        )
        for row in medicines
        for allergy in allergies
        if _is_same_medicine(row["name"], allergy["allergen"])
    ]
    same = defaultdict(list)
    for row in medicines:
        same[text_of(row["name"]).casefold()].append(row)
    for rows in same.values():
        if len(rows) > 1:
            name = rows[0]["name"]
            doses = " and ".join(text_of(row.get("dose")) or "no dose given" for row in rows)
            found.append(
                Concern(
                    "twice",
                    "visit",
                    f"{name} is listed {count_of(len(rows), 'time')}",
                    f"Listed as taken now with {doses}.",
                    "One of these may be out of date. It is worth checking which dose is right.",
                    f"{name} is on the list more than once, with {doses}. Which one is right?",
                    about=name,
                    table="medications",
                    rows=rows,
                )
            )
    return found


def _is_adult(person: dict) -> bool:
    born, today = services.day_of(person.get("date_of_birth")), date.today()
    return born is not None and today.year - born.year - ((today.month, today.day) < (born.month, born.day)) >= ADULT


def concerns(person_id: int, db_path: Database = None, items: Rows | None = None) -> Rows:
    person = services.get_person(person_id, db_path=db_path) or {}
    voice = visits.voice_of(person)
    items = measures(person_id, db_path) if items is None else items
    labs, readings, entries, allergies = (
        services.list_items(table, person_id, db_path=db_path) for table in ("lab_results", "wearable_records", "health_entries", "allergies")
    )
    paired = visits.paired_readings(readings)
    found = [
        *_lab_concerns(items, {int(row["id"]): row for row in labs}, voice),
        *_undated_concerns(labs, voice),
        *_critical_concerns(person_id, db_path),
        *_reading_concerns(items, readings, paired, voice),
        *_pressure_concerns(paired, readings, voice, is_adult=_is_adult(person)),
        *_note_concerns(entries, voice),
        *_medicine_concerns(services.active_medications(person_id, db_path=db_path), allergies, voice),
    ]
    if _is_adult(person):
        found += _weight_concerns(paired, readings, voice)
    asked = visits.asked(person_id, db_path)
    return [item.out(asked) for item in sorted(found, key=lambda item: URGENCIES.index(item.urgency))]
