from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from pydantic import Field as Limit

import ai_chat
import ai_config
import concerns
import doctor_summary
import healthy_living
import insights
import services
import validation
from ai_safety import Record as CheckedRecord
from backend.access import DbPath, OpenPerson
from backend.records import Record, refuse
from backend.visits import Group
from body_map_config import BODY_PARTS, BodyPartId, BodySystemId
from body_map_services import NormalizedBodyRecord, get_records_for_body_part, records_by_body_part
from body_map_summary import summarize_body_part_health
from condition_config import get_condition_primary_metric, get_condition_record_mapping
from condition_services import get_records_for_condition
from health_library import PARTS, SYSTEMS

router = APIRouter(prefix="/api")
ONE = "/people/{person_id}"
DATE_LABELS = {"start": "Start date", "end": "End date"}


class DateRange(BaseModel):
    start: date | None = None
    end: date | None = None

    def as_text(self) -> tuple[str | None, str | None]:
        start, end = (day.isoformat() if day else None for day in (self.start, self.end))
        refuse(validation.valid_date_order(start, end), DATE_LABELS)
        return start, end


@router.get(ONE + "/provider-summary", response_class=PlainTextResponse)
def provider_summary(
    person: OpenPerson,
    db_path: DbPath,
    dates: Annotated[DateRange, Depends()],
    labs: bool = True,
    timeline: bool = True,
    wearables: bool = True,
) -> str:
    return doctor_summary.write(person["id"], *dates.as_text(), labs, timeline, wearables, db_path=db_path)


@router.get(ONE + "/emergency-snapshot", response_class=PlainTextResponse)
def emergency_snapshot(person: OpenPerson, db_path: DbPath) -> str:
    return services.generate_emergency_snapshot(person["id"], db_path=db_path)


class ReadingSummary(BaseModel):
    metric_type: str
    latest: float
    unit: str | None
    latest_timestamp: str
    average: float
    minimum: float
    maximum: float
    count: int
    left_out: int


@router.get(ONE + "/reading-summary")
def reading_summary(person: OpenPerson, db_path: DbPath) -> list[ReadingSummary]:
    return [ReadingSummary.model_validate(row) for row in services.wearable_summary(person["id"], db_path=db_path)]


class ConditionRecords(BaseModel):
    name: str
    source: str | None
    mapped: bool
    headline_table: str | None = None
    headline_record: str | None = None
    records: dict[str, list[Record]]


@router.get(ONE + "/condition-records")
def condition_records(person: OpenPerson, db_path: DbPath) -> list[ConditionRecords]:
    sources: dict[str, str | None] = {}
    for row in services.tracked_conditions(person["id"], db_path=db_path):
        name = str(row.get("condition_name") or "").strip()
        sources[name] = sources.get(name) or row.get("source") or None
    found = []
    for name, source in sources.items():
        if not name:
            continue
        table, record = get_condition_primary_metric(name) or (None, None)
        found.append(
            ConditionRecords(
                name=name,
                source=source,
                mapped=bool(get_condition_record_mapping(name)),
                headline_table=table,
                headline_record=record,
                records=get_records_for_condition(person["id"], name, db_path=db_path),
            )
        )
    return found


class BodyPart(BaseModel):
    id: BodyPartId
    name: str
    about: str
    learn: str
    systems: list[BodySystemId]
    related_systems: list[BodySystemId]
    records: int
    latest_date: str | None
    flagged: Literal["now", "earlier"] | None


class BodySystem(BaseModel):
    id: BodySystemId
    name: str


class BodyMap(BaseModel):
    systems: list[BodySystem]
    parts: list[BodyPart]


class BodyRecord(BaseModel):
    source_table: str
    record_id: int
    name: str
    date: str | None
    value: str | int | float | None
    numeric_value: str | int | float | None
    unit: str | None
    flag: str | None
    reference_range: str | None
    note: str | None
    relevance: str
    flagged: Literal["current", "historical"] | None


class BodyArea(BaseModel):
    status: str
    reason: str
    latest_date: str | None
    records: list[BodyRecord]


@router.get(ONE + "/body-map")
def body_map(person: OpenPerson, db_path: DbPath) -> BodyMap:
    found = []
    for name, records in records_by_body_part(person["id"], db_path=db_path).items():
        part, summary = BODY_PARTS[name], summarize_body_part_health(records)
        is_flagged_now = summary.current_flagged_records or summary.status_label == "Needs review"
        found.append(
            BodyPart(
                id=part.id,
                name=part.display_name,
                about=PARTS[part.id].about,
                learn=PARTS[part.id].learn,
                systems=list(part.primary_systems),
                related_systems=list(part.related_systems),
                records=len(records),
                latest_date=summary.latest_relevant_date,
                flagged="now" if is_flagged_now else "earlier" if summary.historical_flagged_records else None,
            )
        )
    return BodyMap(systems=[BodySystem(id=key, name=name) for key, name in SYSTEMS.items()], parts=found)


@router.get(ONE + "/body-map/{part}")
def body_area(part: BodyPartId, person: OpenPerson, db_path: DbPath) -> BodyArea:
    records = get_records_for_body_part(person["id"], part, db_path=db_path)
    summary = summarize_body_part_health(records)

    def key(record: NormalizedBodyRecord) -> tuple[str, int]:
        return record.source_table, record.record_id

    current = {key(record) for record in summary.current_flagged_records}
    historical = {key(record) for record in summary.historical_flagged_records}

    def out(record: NormalizedBodyRecord) -> BodyRecord:
        is_wearable = record.source_table == "wearable_records"
        return BodyRecord(
            source_table=record.source_table,
            record_id=record.record_id,
            name=record.display_name,
            date=record.date,
            value=record.value,
            numeric_value=record.value if is_wearable else record.raw_record.get("numeric_value"),
            unit=record.unit,
            flag=record.status_flag,
            reference_range=record.reference_range,
            note=record.summary_text,
            relevance=record.relevance_type,
            flagged="current" if key(record) in current else "historical" if key(record) in historical else None,
        )

    return BodyArea(
        status=summary.status_label,
        reason=summary.status_reason,
        latest_date=summary.latest_relevant_date,
        records=[out(record) for record in records],
    )


class Point(BaseModel):
    date: str
    value: float
    text: str
    flag: str | None


class Measure(BaseModel):
    id: str
    kind: Literal["lab", "reading"]
    name: str
    unit: str
    latest: str
    date: str
    flag: str | None
    low: float | None
    high: float | None
    place: Literal["below", "inside", "above"] | None
    direction: Literal["up", "down", "steady"] | None
    said: str
    about: str | None
    learn: str | None
    parts: list[BodyPartId]
    points: list[Point]


@router.get(ONE + "/measures")
def measures(person: OpenPerson, db_path: DbPath) -> list[Measure]:
    return [Measure.model_validate(item) for item in concerns.measures(person["id"], db_path)]


class RecordRef(BaseModel):
    table: str
    id: int


class Concern(BaseModel):
    id: str
    urgency: Literal["now", "soon", "visit"]
    title: str
    seen: str
    why: str
    ask: str
    asked: bool
    parts: list[BodyPartId]
    learn: str
    records: list[RecordRef]


class HabitReading(BaseModel):
    name: str
    latest: str
    date: str
    said: str


class HabitLink(BaseModel):
    title: str
    url: str


class Habit(BaseModel):
    id: str
    title: str
    amount: str
    text: str
    ages: str
    links: list[HabitLink]
    ideas: list[str]
    readings: list[HabitReading]


class HealthyLiving(BaseModel):
    knows_age: bool
    habits: list[Habit]


@router.get(ONE + "/healthy-living")
def list_healthy_living(person: OpenPerson, db_path: DbPath) -> HealthyLiving:
    return HealthyLiving.model_validate(healthy_living.healthy_living(person["id"], db_path))


@router.get(ONE + "/concerns")
def list_concerns(person: OpenPerson, db_path: DbPath) -> list[Concern]:
    return [Concern.model_validate(item) for item in concerns.concerns(person["id"], db_path)]


class InsightRequest(DateRange):
    focus: Annotated[list[insights.Focus], Limit(min_length=1, max_length=len(insights.REPORTS))] = ["Everything"]
    use_ai: bool = False


class Source(BaseModel):
    table: str
    id: int
    label: str


class AiAnswer(BaseModel):
    text: str
    written_by: Literal["model", "app"]
    left_out: int
    sources: list[Source]
    problem: str | None = None


class InsightReport(BaseModel):
    groups: list[Group] = []
    warning: str | None = None
    disclaimer: str = insights.DISCLAIMER
    ai: AiAnswer | None = None


KIND_OF = {
    "medications": "medication",
    "allergies": "allergy",
    "labs": "lab",
    "health_entries": "entry",
    "appointments": "appointment",
    "reminders": "reminder",
    "wearables": "reading",
}


def _ai_answer(answer: ai_chat.Answer) -> AiAnswer:
    return AiAnswer(**asdict(answer))


def _recorded(request: Request, person: dict, question: str, records: list[CheckedRecord]) -> AiAnswer:
    reply = request.app.state.settings.recorded_ai[person["id"]][question]
    return _ai_answer(ai_chat.check_reply(ai_chat.gate_for(person, question, records), reply))


@router.post(ONE + "/insights")
def make_insights(body: InsightRequest, request: Request, person: OpenPerson, db_path: DbPath) -> InsightReport:
    start, end = body.as_text()
    if not body.use_ai:
        return InsightReport.model_validate(insights.report(person["id"], body.focus, (start, end), db_path=db_path))
    kinds = {KIND_OF[name] for focus in body.focus for name in insights.REPORTS[focus][1]}
    records = [
        record
        for record in ai_chat.records_of(person["id"], db_path)
        if record.kind in kinds and (not record.day or (start or "") <= record.day <= (end or "9999"))
    ]
    if request.app.state.settings.demo:
        answer = _recorded(request, person, "report", ai_chat.records_of(person["id"], db_path))
    else:
        answer = _ai_answer(ai_chat.report(person, ", ".join(dict.fromkeys(body.focus)), records))
    return InsightReport(ai=answer)


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, Limit(max_length=20_000)]


class ChatRequest(BaseModel):
    question: Annotated[str, Limit(min_length=1, max_length=4_000)]
    history: Annotated[list[Turn], Limit(max_length=200)] = []


@router.post(ONE + "/chat")
def chat(body: ChatRequest, request: Request, person: OpenPerson, db_path: DbPath) -> AiAnswer:
    records = ai_chat.records_of(person["id"], db_path)
    if request.app.state.settings.demo:
        if body.question not in ai_chat.EXAMPLE_QUESTIONS:
            raise HTTPException(403, "The public demo answers only the example questions")
        return _recorded(request, person, body.question, records)
    return _ai_answer(ai_chat.ask(person, body.question, records, [turn.model_dump() for turn in body.history]))


class AiSettings(BaseModel):
    replay: bool
    model: str | None
    problem: str | None
    privacy_notice: str
    example_questions: list[str]


@router.get("/ai")
def ai_settings(request: Request) -> AiSettings:
    model = problem = None
    demo = request.app.state.settings.demo
    if not demo:
        try:
            model = ai_config.choose_model()
        except ai_config.AIUnavailable as error:
            problem = str(error)
    return AiSettings(replay=demo, model=model, problem=problem, privacy_notice=ai_chat.PRIVACY_NOTICE, example_questions=ai_chat.EXAMPLE_QUESTIONS)
