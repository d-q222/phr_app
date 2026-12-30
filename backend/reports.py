"""Read-only views over one profile's records: dashboard, summaries, conditions, body map and insights."""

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
import insights
import services
import validation
from ai_safety import Record as CheckedRecord
from backend.access import DbPath, OpenPerson
from backend.records import Record, refuse
from body_map_config import BODY_PARTS, BODY_SYSTEMS, BodyPartId
from body_map_services import NormalizedBodyRecord, get_records_for_body_part
from body_map_summary import summarize_body_part_health
from condition_config import get_condition_primary_metric, get_condition_record_mapping
from condition_services import get_records_for_condition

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


class Dashboard(BaseModel):
    allergies: list[Record]
    active_medications: list[Record]
    latest_labs: list[Record]
    recent_entries: list[Record]
    upcoming_appointments: list[Record]
    overdue_reminders: list[Record]
    due_soon_reminders: list[Record]
    undated_reminders: list[Record]
    wearable_summary: list[Record]
    conditions: list[Record]


@router.get(ONE + "/dashboard")
def dashboard(person: OpenPerson, db_path: DbPath) -> Dashboard:
    data = services.dashboard_data(person["id"], db_path=db_path)
    data["due_soon_reminders"] = services.due_soon_reminders(person["id"], db_path=db_path)
    data["undated_reminders"] = services.undated_reminders(person["id"], db_path=db_path)
    return Dashboard(**{name: data[name] for name in Dashboard.model_fields})


@router.get(ONE + "/provider-summary", response_class=PlainTextResponse)
def provider_summary(  # noqa: PLR0913
    person: OpenPerson,
    db_path: DbPath,
    dates: Annotated[DateRange, Depends()],
    labs: bool = True,
    timeline: bool = True,
    wearables: bool = True,
) -> str:
    return services.generate_provider_summary(person["id"], *dates.as_text(), labs, timeline, wearables, db_path=db_path)


@router.get(ONE + "/emergency-snapshot", response_class=PlainTextResponse)
def emergency_snapshot(person: OpenPerson, db_path: DbPath) -> str:
    return services.generate_emergency_snapshot(person["id"], db_path=db_path)


class ConditionRecords(BaseModel):
    """A tracked condition and the records commonly kept for it. ``mapped`` is false when this app
    knows no such records, which is different from knowing them and finding none."""

    name: str
    mapped: bool
    headline_table: str | None = None
    headline_record: str | None = None
    records: dict[str, list[Record]]


@router.get(ONE + "/condition-records")
def condition_records(person: OpenPerson, db_path: DbPath) -> list[ConditionRecords]:
    names = [str(row.get("condition_name") or "").strip() for row in services.tracked_conditions(person["id"], db_path=db_path)]
    found = []
    for name in dict.fromkeys(filter(None, names)):
        table, record = get_condition_primary_metric(name) or (None, None)
        found.append(
            ConditionRecords(
                name=name,
                mapped=bool(get_condition_record_mapping(name)),
                headline_table=table,
                headline_record=record,
                records=get_records_for_condition(person["id"], name, db_path=db_path),
            )
        )
    return found


class BodyPart(BaseModel):
    id: str
    name: str
    systems: list[str]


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
    # A flag stays visible after a newer result replaces it, and says which of the two it is.
    flagged: Literal["current", "historical"] | None


class BodyArea(BaseModel):
    status: str
    reason: str
    latest_date: str | None
    records: list[BodyRecord]


@router.get("/body-parts")
def body_parts() -> list[BodyPart]:
    return [
        BodyPart(id=part.id, name=part.display_name, systems=[BODY_SYSTEMS[item].display_name for item in part.primary_systems])
        for part in BODY_PARTS.values()
    ]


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


FocusArea = Literal[
    "General overview",
    "Medication adherence",
    "Lab trends",
    "Activity and sleep",
    "Weight trend",
    "Symptoms by body system",
    "Doctor visit preparation",
    "Follow-up reminders",
]


class Included(BaseModel):
    medications: bool = True
    allergies: bool = True
    labs: bool = True
    health_entries: bool = True
    appointments: bool = True
    reminders: bool = True
    wearables: bool = True


class InsightRequest(DateRange):
    focus_area: FocusArea = "General overview"
    include: Included = Included()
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
    report: str
    ai: AiAnswer | None = None


KIND_OF = {"medications": "medication", "allergies": "allergy", "labs": "lab", "health_entries": "entry", "appointments": "appointment", "reminders": "reminder", "wearables": "reading"}


def _ai_answer(answer: ai_chat.Answer) -> AiAnswer:
    return AiAnswer(**asdict(answer))


def _recorded(request: Request, person: dict, question: str, records: list[CheckedRecord]) -> AiAnswer:
    reply = request.app.state.settings.recorded_ai[person["id"]][question]
    return _ai_answer(ai_chat.check_reply(ai_chat.gate_for(person, question, records), reply))


@router.post(ONE + "/insights")
def make_insights(body: InsightRequest, request: Request, person: OpenPerson, db_path: DbPath) -> InsightReport:
    start, end = body.as_text()
    included = body.include.model_dump()
    if not body.use_ai:
        context = insights.collect_health_context(
            person["id"],
            (start, end) if start or end else None,
            **{f"include_{name}": wanted for name, wanted in included.items()},
            db_path=db_path,
        )
        return InsightReport(report=insights.generate_rule_based_insights(context, body.focus_area))
    kinds = {KIND_OF[name] for name, wanted in included.items() if wanted}
    records = [
        record
        for record in ai_chat.records_of(person["id"], db_path)
        if record.kind in kinds and (not record.day or (start or "") <= record.day <= (end or "9999"))
    ]
    if request.app.state.settings.demo:
        answer = _recorded(request, person, "report", ai_chat.records_of(person["id"], db_path))
    else:
        answer = _ai_answer(ai_chat.report(person, body.focus_area, records))
    return InsightReport(report=f"{answer.text}\n\n{insights.DISCLAIMER}", ai=answer)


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
