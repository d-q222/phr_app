from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints

import services
import visit_services
from backend.access import DbPath, OpenPerson
from backend.records import Record, RecordId

router = APIRouter(prefix="/api/people/{person_id}")
VISIT = "/visits/{visit_id}"
SheetId = Literal["medicines", "results", "readings", "notes", "visits"]


class Line(BaseModel):
    name: str
    detail: str
    date: str | None
    flag: str | None
    note: str | None


class Group(BaseModel):
    heading: str
    lines: list[Line]


class Sheet(BaseModel):
    id: SheetId
    title: str
    summary: str
    packed: bool
    groups: list[Group]


class Question(BaseModel):
    id: int
    text: str


class Folder(BaseModel):
    visit: Record
    days_away: int
    since: str
    since_last_visit: bool
    sheets: list[Sheet]
    questions: list[Question]
    suggestions: list[str]


class LeftQuestions(BaseModel):
    visit: Record | None
    questions: list[Question]


class FlaggedTest(BaseModel):
    test: str
    current: bool
    flagged: Record
    latest: Record


class Change(BaseModel):
    name: str
    unit: str
    first: str
    first_date: str
    latest: str
    latest_date: str
    difference: float | None
    count: int
    flag: str | None


class DayItem(BaseModel):
    kind: Literal["note", "result", "reading", "visit", "medicine"]
    text: str
    flag: str | None


class RecordedDay(BaseModel):
    date: str
    items: list[DayItem]


class Home(BaseModel):
    has_records: bool
    medicines_now: int
    allergies: int
    folder: Folder | None
    later_visits: list[Record]
    left_questions: list[LeftQuestions]
    to_do: list[Record]
    flags: list[FlaggedTest]
    changes: list[Change]
    days: list[RecordedDay]


class Packed(BaseModel):
    packed: bool


class NewQuestion(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def _own_visit(visit_id: RecordId, person: OpenPerson, db_path: DbPath) -> dict:
    visit = next(iter(services.list_items("appointments", person["id"], {"id": visit_id}, db_path=db_path)), None)
    if visit is None:
        raise HTTPException(404, "Not found")
    return visit


Visit = Annotated[dict, Depends(_own_visit)]


@router.get("/home")
def home(person: OpenPerson, db_path: DbPath) -> Home:
    return Home(**visit_services.home(person["id"], db_path))


@router.get(VISIT)
def visit_folder(visit: Visit, person: OpenPerson, db_path: DbPath) -> Folder:
    return Folder(**visit_services.folder(person["id"], visit, db_path))


@router.put(VISIT + "/sheets/{sheet}")
def pack_sheet(sheet: SheetId, body: Packed, visit: Visit, person: OpenPerson, db_path: DbPath) -> Folder:
    visit_services.pack(person["id"], visit, sheet, packed=body.packed, db_path=db_path)
    return Folder(**visit_services.folder(person["id"], visit, db_path))


@router.post(VISIT + "/questions", status_code=201)
def add_question(body: NewQuestion, visit: Visit, person: OpenPerson, db_path: DbPath) -> Folder:
    visit_services.add_question(person["id"], visit, body.text, db_path)
    return Folder(**visit_services.folder(person["id"], visit, db_path))
