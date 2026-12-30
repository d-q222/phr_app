"""The eight kinds of health record: what each holds, and the routes that list, add, edit and delete them.

``RECORD_TYPES`` is the only description of a record page. The web client reads it from the API and
draws every page from it, so a new field is added here and in ``backend/models.py`` and nowhere else.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, BeforeValidator

import models
import services
import validation
from backend.access import DbPath, OpenPerson


def _plain(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("must be text or a number")  # or true would be stored as 1
    return value


Value = Annotated[str | int | float | None, BeforeValidator(_plain)]
Record = dict[str, Value]
Table = Literal[
    "health_entries", "medications", "allergies", "lab_results", "appointments", "reminders", "wearable_records", "conditions"
]
RecordId = Annotated[int, Path(ge=1, le=2**31 - 1)]


class Field(BaseModel):
    name: str
    label: str
    kind: Literal["text", "textarea", "date", "timestamp", "number", "choice"] = "text"
    options: list[str] = []
    required: bool = False
    starts_today: bool = False


class RecordType(BaseModel):
    table: Table
    title: str
    singular: str
    order_by: str
    newest_first: bool
    fields: list[Field]


def _text(name: str, label: str, *, required: bool = False) -> Field:
    return Field(name=name, label=label, required=required)


def _day(name: str, label: str, *, required: bool = False, starts_today: bool = True) -> Field:
    return Field(name=name, label=label, kind="date", required=required, starts_today=starts_today)


def _number(name: str, label: str, *, required: bool = False) -> Field:
    return Field(name=name, label=label, kind="number", required=required)


def _choice(name: str, label: str, options: list[str]) -> Field:
    """A leading blank option means the record may leave it unsaid."""
    return Field(name=name, label=label, kind="choice", options=options)


def _notes(name: str = "notes", label: str = "Notes") -> Field:
    return Field(name=name, label=label, kind="textarea")


# Labels match the ones in validation.py, which is how a message finds its field.
RECORD_TYPES = [
    RecordType(
        table="health_entries",
        title="Health timeline",
        singular="entry",
        order_by="entry_date",
        newest_first=True,
        fields=[
            _day("entry_date", "Entry date", required=True),
            _text("title", "Title", required=True),
            _choice("body_system", "Body system", models.BODY_SYSTEMS),
            _text("body_part", "Body part"),
            _number("severity", "Severity"),
            _notes("note", "Note"),
        ],
    ),
    RecordType(
        table="medications",
        title="Medications",
        singular="medication",
        order_by="name",
        newest_first=False,
        fields=[
            _text("name", "Medication name", required=True),
            _text("dose", "Dose"),
            _text("frequency", "Frequency"),
            _day("start_date", "Start date"),
            _day("end_date", "End date", starts_today=False),
            _choice("status", "Medication status", models.MEDICATION_STATUSES),
            _text("reason", "Reason"),
            _notes(),
        ],
    ),
    RecordType(
        table="allergies",
        title="Allergies",
        singular="allergy",
        order_by="allergen",
        newest_first=False,
        fields=[_text("allergen", "Allergen", required=True), _text("reaction", "Reaction"), _text("severity", "Severity"), _notes()],
    ),
    RecordType(
        table="lab_results",
        title="Labs",
        singular="lab result",
        order_by="lab_date",
        newest_first=True,
        fields=[
            _day("lab_date", "Lab date", required=True),
            _text("test_name", "Test name", required=True),
            _text("result_value", "Result value"),
            _number("numeric_value", "Numeric value"),
            _text("unit", "Unit"),
            _number("reference_low", "Reference low"),
            _number("reference_high", "Reference high"),
            # Blank first: a result nobody flagged must not be stored as "Normal".
            _choice("flag", "Lab flag", ["", *models.LAB_FLAGS]),
            _notes(),
        ],
    ),
    RecordType(
        table="appointments",
        title="Appointments",
        singular="appointment",
        order_by="appointment_date",
        newest_first=True,
        fields=[
            _day("appointment_date", "Appointment date", required=True),
            _text("title", "Title", required=True),
            _text("provider", "Provider"),
            _text("location", "Location"),
            _choice("status", "Appointment status", ["", *models.APPOINTMENT_STATUSES]),
            _notes(),
        ],
    ),
    RecordType(
        table="reminders",
        title="Reminders",
        singular="reminder",
        order_by="due_date",
        newest_first=True,
        fields=[
            _day("due_date", "Due date", required=True),
            _text("title", "Title", required=True),
            _text("reminder_type", "Reminder type", required=True),
            _choice("status", "Reminder status", models.REMINDER_STATUSES),
            _notes(),
        ],
    ),
    RecordType(
        table="wearable_records",
        title="Wearables",
        singular="reading",
        order_by="timestamp",
        newest_first=True,
        fields=[
            Field(name="timestamp", label="Timestamp", kind="timestamp", required=True, starts_today=True),
            _choice("metric_type", "Metric type", models.WEARABLE_METRIC_TYPES),
            _number("value", "Value", required=True),
            _text("unit", "Unit"),
            _text("source", "Source"),
        ],
    ),
    RecordType(
        table="conditions",
        title="Tracked conditions",
        singular="condition",
        order_by="condition_name",
        newest_first=False,
        fields=[
            _text("condition_name", "Condition name", required=True),
            _choice("source", "Source", ["", *models.CONDITION_SOURCES]),
            # Never filled in with today: that would invent a date nobody gave.
            _day("noted_date", "Noted date", starts_today=False),
            _notes(),
        ],
    ),
]
_TYPES: dict[str, RecordType] = {kind.table: kind for kind in RECORD_TYPES}
_VALIDATORS: dict[str, Callable[[dict], list[str]]] = {
    "health_entries": validation.validate_health_entry,
    "medications": validation.validate_medication,
    "allergies": validation.validate_allergy,
    "lab_results": validation.validate_lab,
    "appointments": validation.validate_appointment,
    "reminders": validation.validate_reminder,
    "wearable_records": validation.validate_wearable,
    "conditions": validation.validate_condition,
}
PERSON_LABELS = {"name": "Name", "date_of_birth": "Date of birth"}


class Problem(BaseModel):
    """One reason a form was refused. ``field`` is null when the message is about the whole form."""

    field: str | None
    message: str


def refuse(messages: list[str], labels: dict[str, str]) -> None:
    """Answer 422 with each validation message next to the field it is about."""
    if not messages:
        return
    problems = [
        Problem(field=next((name for name, label in labels.items() if message.startswith(label)), None), message=message)
        for message in messages
    ]
    raise HTTPException(422, [problem.model_dump() for problem in problems])


def new_problems(validate: Callable[[dict], list[str]], existing: dict, changes: dict, labels: dict[str, str]) -> list[str]:
    """What is wrong with an edit.

    A value the source wrote oddly ("sometime last year") must not block an edit to the notes beside
    it, so only problems this edit causes or touches count.
    """
    already_there = set(validate(existing))
    touched = tuple(labels[name] for name in changes if name in labels)
    return [message for message in validate(existing | changes) if message not in already_there or message.startswith(touched)]


def _labels(table: str) -> dict[str, str]:
    return {field.name: field.label for field in _TYPES[table].fields}


def _refuse_record(table: str, messages: list[str]) -> None:
    refuse(messages, _labels(table))


def _only_known(table: str, data: Record) -> None:
    unknown = sorted(set(data) - {field.name for field in _TYPES[table].fields})
    if unknown:
        raise HTTPException(422, [{"field": None, "message": f"Unknown field: {unknown[0]}"}])


def _own_record(table: Table, record_id: RecordId, person: OpenPerson, db_path: DbPath) -> Record:
    """One record, or 404 whether it is missing or someone else's."""
    record = next(iter(services.list_items(table, person["id"], {"id": record_id}, db_path=db_path)), None)
    if record is None:
        raise HTTPException(404, "Not found")
    return record


router = APIRouter(prefix="/api")
PATH = "/people/{person_id}/records/{table}"


@router.get("/record-types")
def list_record_types() -> list[RecordType]:
    return RECORD_TYPES


@router.get(PATH)
def list_records(table: Table, person: OpenPerson, db_path: DbPath) -> list[Record]:
    kind = _TYPES[table]
    return services.list_items(table, person["id"], None, kind.order_by, descending=kind.newest_first, db_path=db_path)


@router.post(PATH, status_code=201)
def add_record(table: Table, body: Record, person: OpenPerson, db_path: DbPath) -> Record:
    _only_known(table, body)
    _refuse_record(table, _VALIDATORS[table](body))
    record_id = services.create_item(table, person["id"], validation.clean_payload(table, body), db_path=db_path)
    return _own_record(table, record_id, person, db_path)


@router.patch(PATH + "/{record_id}")
def edit_record(table: Table, record_id: RecordId, body: Record, person: OpenPerson, db_path: DbPath) -> Record:
    """Change the fields sent and no others."""
    _only_known(table, body)
    existing = _own_record(table, record_id, person, db_path)
    _refuse_record(table, new_problems(_VALIDATORS[table], existing, body, _labels(table)))
    if table in validation.STATUS_WHEN_BLANK and "status" in body and validation.is_blank(body["status"]):
        # A new record may leave it out. Here it would turn a stopped medication into an active one.
        _refuse_record(table, [f"{_labels(table)['status']} is required."])
    data = validation.clean_payload(table, body, derive_numeric_value=False)
    if data.get("result_value", existing.get("result_value")) != existing.get("result_value") and "numeric_value" not in data:
        data["numeric_value"] = validation.number_after_edit(data["result_value"], existing.get("numeric_value"))
    services.update_item(table, person_id=person["id"], record_id=record_id, data=data, db_path=db_path)
    return _own_record(table, record_id, person, db_path)


@router.delete(PATH + "/{record_id}", status_code=204)
def delete_record(table: Table, record_id: RecordId, person: OpenPerson, db_path: DbPath) -> None:
    services.delete_item(table, person_id=person["id"], record_id=record_id, db_path=db_path)
