from __future__ import annotations

import re
import zipfile
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from math import isclose
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from xml.parsers import expat

from sqlalchemy import Connection

import db
import fhir
import services

SOURCE = "Apple Health"
CHUNK_BYTES = 1024 * 1024
MOST_BYTES = 4 * 1024**3
MOST_ENTRIES = 50_000
MOST_RECORD_BYTES = 20 * 1024 * 1024
ALWAYS_ALLOWED_BYTES = 100 * 1024 * 1024
MOST_SQUEEZED = 200
SAME_NIGHT = timedelta(hours=3)
LONGEST_SLEEP = timedelta(hours=24)

STEPS, ACTIVE = "Steps", "Active Minutes"
SLEEP, WEIGHT = "Sleep", "Weight"
RESTING, VARIABILITY, OXYGEN = "Resting Heart Rate", "Heart Rate Variability", "Oxygen Saturation"
SYSTOLIC, DIASTOLIC = "Blood Pressure Systolic", "Blood Pressure Diastolic"
METRICS = {
    "HKQuantityTypeIdentifierStepCount": STEPS,
    "HKQuantityTypeIdentifierAppleExerciseTime": ACTIVE,
    "HKQuantityTypeIdentifierRestingHeartRate": RESTING,
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": VARIABILITY,
    "HKQuantityTypeIdentifierOxygenSaturation": OXYGEN,
    "HKQuantityTypeIdentifierBodyMass": WEIGHT,
    "HKQuantityTypeIdentifierBloodPressureSystolic": SYSTOLIC,
    "HKQuantityTypeIdentifierBloodPressureDiastolic": DIASTOLIC,
    "HKCategoryTypeIdentifierSleepAnalysis": SLEEP,
}
UNITS = {
    STEPS: ("count", "steps"),
    ACTIVE: ("min", "min"),
    RESTING: ("count/min", "bpm"),
    VARIABILITY: ("ms", "ms"),
    OXYGEN: ("%", "%"),
}
ASLEEP = "HKCategoryValueSleepAnalysisAsleep"
NOT_ASLEEP = {"HKCategoryValueSleepAnalysisInBed", "HKCategoryValueSleepAnalysisAwake"}

SAME_RECORD = {
    "allergies": ("allergen",),
    "medications": ("name", "start_date", "dose"),
    "lab_results": ("test_name", "lab_date", "result_value", "unit"),
    "health_entries": ("title", "entry_date", "note"),
    "appointments": ("title", "appointment_date"),
    "reminders": ("title", "due_date"),
    "wearable_records": ("metric_type", "timestamp", "source"),
    "conditions": ("condition_name", "noted_date"),
}
NOT_A_RECORD = (ValueError, TypeError, AttributeError, LookupError, RecursionError)
NOT_A_FILE = (zipfile.BadZipFile, zlib.error, expat.ExpatError, EOFError, RuntimeError)

_MOMENT = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}", re.ASCII)
_ROOT = re.compile(rb"<HealthData[\s>]")
Row = tuple[str, str, float, str]


def _moment(written: str) -> datetime:
    if not _MOMENT.fullmatch(written):
        raise ValueError("not a date Apple Health writes")
    return datetime.fromisoformat(written[:19] + written[20:])


class _Export:
    def __init__(self) -> None:
        self.fhir_versions: dict[str, str] = {}
        self.unreadable: Counter[str] = Counter()
        self.totals: dict[tuple[str, date], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.averages: dict[tuple[str, date], list[float]] = defaultdict(lambda: [0.0, 0.0])
        self.weights: dict[date, tuple[datetime, float, str]] = {}
        self.pressures: dict[datetime, dict[str, dict[str, tuple[float, str]]]] = defaultdict(lambda: defaultdict(dict))
        self.sleep: list[tuple[datetime, datetime]] = []

    def element(self, tag: str, found: dict[str, str]) -> None:
        if tag == "Record" and (metric := METRICS.get(found.get("type", ""))):
            try:
                self._record(metric, found)
            except (KeyError, ValueError):
                self.unreadable[metric] += 1
        elif tag == "ClinicalRecord":
            self.fhir_versions[PurePosixPath(found.get("resourceFilePath", "")).name] = found.get("fhirVersion", "")

    def _record(self, metric: str, found: dict[str, str]) -> None:
        start = _moment(found["startDate"])
        if metric == SLEEP:
            self._slept(start, _moment(found["endDate"]), found["value"])
            return
        value, unit = services.as_number(found["value"]), found["unit"].strip()
        written, shown = UNITS.get(metric, (unit, unit))
        if value is None or value < 0 or not unit or unit != written:
            raise ValueError("not a value this app can read")
        day = start.date()
        if metric in {STEPS, ACTIVE}:
            self.totals[metric, day][found["sourceName"]] += value
        elif metric == WEIGHT:
            if day not in self.weights or start >= self.weights[day][0]:
                self.weights[day] = (start, value, shown)
        elif metric in {SYSTOLIC, DIASTOLIC}:
            self.pressures[start][found["sourceName"]][metric] = (value, shown)
        else:
            value = value * 100 if metric == OXYGEN and value <= 1 else value
            if metric == OXYGEN and value > 100:
                raise ValueError("not a percentage")
            average = self.averages[metric, day]
            average[0] += value
            average[1] += 1

    def _slept(self, start: datetime, end: datetime, stage: str) -> None:
        if stage in NOT_ASLEEP:
            return
        if not stage.startswith(ASLEEP) or not timedelta(0) <= end - start <= LONGEST_SLEEP:
            raise ValueError("not a sleep this app can read")
        self.sleep.append((start, end))

    def _nights(self) -> dict[date, timedelta]:
        nights: list[tuple[datetime, timedelta]] = []
        for start, end in sorted(self.sleep):
            if nights and start - nights[-1][0] <= SAME_NIGHT:
                until, asleep = nights[-1]
                nights[-1] = (max(until, end), asleep + max(end - max(start, until), timedelta(0)))
            else:
                nights.append((end, end - start))
        by_day: dict[date, timedelta] = defaultdict(timedelta)
        for until, asleep in nights:
            by_day[until.date()] += asleep
        return by_day

    def rows(self) -> Iterator[Row]:
        for (metric, day), sources in self.totals.items():
            yield metric, day.isoformat(), max(sources.values()), UNITS[metric][1]
        for (metric, day), (total, count) in self.averages.items():
            yield metric, day.isoformat(), total / count, UNITS[metric][1]
        for day, asleep in self._nights().items():
            if asleep:
                yield SLEEP, day.isoformat(), asleep / timedelta(hours=1), "hours"
        for day, (_, value, unit) in self.weights.items():
            yield WEIGHT, day.isoformat(), value, unit
        for moment, sources in self.pressures.items():
            for metric, (value, unit) in max(sources.values(), key=len).items():
                yield metric, moment.isoformat(), value, unit


def _parse(stream: BinaryIO, export: _Export) -> bool:
    head = stream.read(CHUNK_BYTES)
    root = _ROOT.search(head)
    if b"<!ENTITY" in head[: root.start() if root else None].upper():
        raise ValueError("This file defines XML entities, which an Apple Health export never does.")
    if root is None:
        return False
    parser = expat.ParserCreate("UTF-8")
    parser.StartElementHandler = export.element
    chunk = head[root.start() :]
    while chunk:
        parser.Parse(chunk, False)
        chunk = stream.read(CHUNK_BYTES)
    parser.Parse(b"", True)
    return True


def _refuse_unsafe(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    for entry in entries:
        parts = entry.orig_filename.replace("\\", "/").split("/")
        if ".." in parts or not parts[0] or ":" in parts[0]:
            raise ValueError("This zip holds a file path that points outside it.")
    unpacked, packed = sum(entry.file_size for entry in entries), sum(entry.compress_size for entry in entries)
    if len(entries) > MOST_ENTRIES or unpacked > MOST_BYTES or unpacked > max(ALWAYS_ALLOWED_BYTES, packed * MOST_SQUEEZED):
        raise ValueError("This zip unpacks to far more than an Apple Health export should.")


def _parse_archive(archive: zipfile.ZipFile, export: _Export) -> bool:
    for entry in archive.infolist():
        if entry.filename.lower().endswith(".xml") and entry.filename.count("/") <= 1:
            with archive.open(entry) as stream:
                if _parse(stream, export):
                    return True
    return False


def _clinical_records(archive: zipfile.ZipFile, versions: dict[str, str], skipped: Counter[str]) -> Iterator[tuple[str, dict]]:
    for entry in archive.infolist():
        path = PurePosixPath(entry.filename)
        if "clinical-records" not in path.parts or path.suffix.lower() != ".json":
            continue
        version = versions.get(path.name) or "4"
        if not version.startswith("4"):
            skipped[f"health record file(s) written in FHIR {version}. Only FHIR R4 is read."] += 1
        elif entry.file_size > MOST_RECORD_BYTES:
            skipped["health record file(s) too large to read."] += 1
        else:
            content = archive.read(entry)
            try:
                records, refused = fhir.records_of_one_patient(content.decode("utf-8-sig"))
            except fhir.SeveralPatients:
                skipped["health record file(s) naming more than one patient."] += 1
            except NOT_A_RECORD:
                skipped["health record file(s) that could not be read."] += 1
            else:
                yield from records
                skipped.update(f"{item['resourceType']}: {item['reason']}" for item in refused)


def _read(file: BinaryIO) -> tuple[_Export, list[tuple[str, dict]], Counter[str]]:
    export, records, skipped = _Export(), [], Counter()
    is_zip = file.read(2) == b"PK"
    file.seek(0)
    try:
        if is_zip:
            with zipfile.ZipFile(file) as archive:
                _refuse_unsafe(archive)
                is_export = _parse_archive(archive, export)
                records = list(_clinical_records(archive, export.fhir_versions, skipped))
        else:
            is_export = _parse(file, export)
    except NOT_A_FILE as error:
        raise ValueError("This file is damaged or incomplete. Export it from the iPhone again.") from error
    if not is_export:
        raise ValueError("This is not an Apple Health export. Choose the export.zip the iPhone makes, or the export.xml inside it.")
    skipped.update({f"{metric} reading(s) that could not be read.": count for metric, count in export.unreadable.items()})
    return export, records, skipped


def _place(metric: str, timestamp: object) -> tuple[str, str]:
    written = str(timestamp)
    return metric, written if metric in {SYSTOLIC, DIASTOLIC} else written[:10]


def _identity(table: str, record: dict) -> tuple:
    return table, *(str(record.get(column) or "").strip().casefold() for column in SAME_RECORD[table])


def import_export(file: BinaryIO, person_id: int, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    export, records, skipped = _read(file)
    rows = [(metric, timestamp, round(value, 2), unit) for metric, timestamp, value, unit in export.rows()]
    imported = Counter({name: 0 for name, *_ in [*rows, *records]})
    counted: Counter[str] = Counter()

    with db.write_transaction(db_path) as connection:
        db.hold_person(person_id, connection)
        kept = services.list_items("wearable_records", person_id, {"source": SOURCE}, db_path=db_path)
        readings = {_place(row["metric_type"], row["timestamp"]): row for row in kept}
        tables = {table for table, _ in records}
        known = {_identity(table, row): row for table in tables for row in services.list_items(table, person_id, db_path=db_path)}

        for metric, timestamp, value, unit in rows:
            outcome = _save_reading(readings.get(_place(metric, timestamp)), (metric, timestamp, value, unit), person_id, connection)
            counted[outcome] += 1
            imported[metric] += outcome != "already_there"
        for table, data in records:
            found = known.setdefault(_identity(table, data), data)
            if found is data:
                services.create_item(table, person_id, data, connection=connection)
                imported[table] += 1
                counted["added"] += 1
                continue
            counted["already_there"] += 1
            if any(value not in (None, "") and found.get(column) != value for column, value in data.items()):
                skipped[f"of the {table.replace('_', ' ')} already here with other details. Nothing was changed."] += 1

    days = sorted(timestamp[:10] for _, timestamp, *_ in rows)
    return {
        "imported": dict(imported),
        "added": counted["added"],
        "updated": counted["updated"],
        "already_there": counted["already_there"],
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "skipped": [f"{count} {reason}" for reason, count in skipped.items()],
    }


def _save_reading(found: dict | None, row: Row, person_id: int, connection: Connection) -> str:
    metric, timestamp, value, unit = row
    if found is None:
        data = {"metric_type": metric, "value": value, "unit": unit, "timestamp": timestamp, "source": SOURCE}
        services.create_item("wearable_records", person_id, data, connection=connection)
        return "added"
    before = services.as_number(found["value"])
    is_partial = metric in {STEPS, ACTIVE} and before is not None and before > value
    if before is not None and (is_partial or isclose(before, value)) and found["unit"] == unit:
        return "already_there"
    db.update_record("wearable_records", found["id"], {"value": value, "unit": unit}, person_id=person_id, connection=connection)
    return "updated"
