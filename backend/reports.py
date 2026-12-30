"""Read-only views over one profile's records: dashboard, summaries, conditions, body map and insights."""

from __future__ import annotations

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
    consent: bool = False


class InsightReport(BaseModel):
    report: str
    warning: str | None = None
    provider_details: str | None = None


NEEDS_CONSENT = "Confirm that selected records may be shared with the AI provider first"


@router.post(ONE + "/insights")
def make_insights(body: InsightRequest, request: Request, person: OpenPerson, db_path: DbPath) -> InsightReport:
    if body.use_ai and not body.consent:
        raise HTTPException(422, NEEDS_CONSENT)
    if body.use_ai and request.app.state.settings.demo:
        report = request.app.state.settings.recorded_ai[person["id"]]["report"]
        return InsightReport(report=f"{report}\n\n{insights.DISCLAIMER}")
    start, end = body.as_text()
    context = insights.collect_health_context(
        person["id"],
        (start, end) if start or end else None,
        **{f"include_{name}": wanted for name, wanted in body.include.model_dump().items()},
        db_path=db_path,
    )
    if not body.use_ai:
        return InsightReport(report=insights.generate_rule_based_insights(context, body.focus_area))
    result = insights.generate_ai_insight_result(context, body.focus_area)
    return InsightReport(**{name: result.get(name) for name in InsightReport.model_fields})


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, Limit(max_length=20_000)]


class ChatRequest(BaseModel):
    question: Annotated[str, Limit(min_length=1, max_length=4_000)]
    history: Annotated[list[Turn], Limit(max_length=200)] = []
    consent: bool = False


class ChatReply(BaseModel):
    answer: str


@router.post(ONE + "/chat")
def chat(body: ChatRequest, request: Request, person: OpenPerson, db_path: DbPath) -> ChatReply:
    if not body.consent:
        raise HTTPException(422, NEEDS_CONSENT)
    if request.app.state.settings.demo:
        if body.question not in ai_chat.EXAMPLE_QUESTIONS:
            raise HTTPException(403, "The public demo answers only the example questions")
        return ChatReply(answer=request.app.state.settings.recorded_ai[person["id"]][body.question])
    try:
        answer = ai_chat.answer_question(person["id"], body.question, [t.model_dump() for t in body.history], db_path=db_path)
    except ai_chat.AIChatError as error:
        raise HTTPException(502, error.message + (f" ({error.detail})" if error.detail else "")) from error
    return ChatReply(answer=answer)


class AiSettings(BaseModel):
    provider: str
    key_configured: bool
    replay: bool
    model: str
    chat_models: list[str]
    max_tokens: int
    context_bytes: int
    can_store_key: bool
    privacy_notice: str
    example_questions: list[str]


@router.get("/ai")
def ai_settings(request: Request) -> AiSettings:
    demo = request.app.state.settings.demo
    return AiSettings(
        provider=ai_config.AI_PROVIDER,
        key_configured=not demo and ai_config.zhipu_key_configured(),
        replay=demo,
        model=ai_config.ZHIPU_MODEL,
        chat_models=ai_chat.chat_model_candidates(),
        max_tokens=ai_config.ZHIPU_MAX_TOKENS,
        context_bytes=ai_config.ZHIPU_CONTEXT_BYTE_LIMIT,
        can_store_key=ai_config.can_store_key(),
        privacy_notice=ai_chat.PRIVACY_NOTICE,
        example_questions=list(ai_chat.EXAMPLE_QUESTIONS),
    )


class ApiKey(BaseModel):
    api_key: Annotated[str, Limit(min_length=1, max_length=500)]


class Outcome(BaseModel):
    ok: bool
    message: str
    detail: str | None = None


@router.put("/ai/key")
def store_ai_key(body: ApiKey) -> Outcome:
    ok, message = ai_config.store_zhipu_api_key(body.api_key)
    return Outcome(ok=ok, message=message)


@router.post("/ai/test")
def test_ai_key() -> Outcome:
    ok, message, detail = insights.validate_zhipu_connection()
    return Outcome(ok=ok, message=message, detail=detail)
