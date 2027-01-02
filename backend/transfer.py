from __future__ import annotations

from collections.abc import Callable
from datetime import date
from io import BytesIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

import apple_health
import fhir
import hospital_records
import imports_exports
import lab_report
import pdf_text
from backend.access import DbPath, OpenPerson, open_everyone

router = APIRouter(prefix="/api")
MAX_FILE_BYTES = 100 * 1024 * 1024
MOST_REPORT_LETTERS = 200_000
IMPORT_FAILURES = (ValueError, TypeError, AttributeError, LookupError, ArithmeticError, RecursionError)
ForEveryone = Depends(open_everyone)
EveryoneOpen = Annotated[None, ForEveryone]
FhirVersion = Literal["R4", "R5"]


async def uploaded_file(request: Request) -> bytes:
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(413, "This file is larger than 100 MB")
    return bytes(content)


UploadedFile = Annotated[bytes, Depends(uploaded_file)]
FILE_BODY = {"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}}


class Imported(BaseModel):
    counts: dict[str, int] | None
    skipped: list[str]


class AppleHealthImported(Imported):
    added: int
    updated: int
    already_there: int
    first_day: str | None
    last_day: str | None


class HealthRecordImported(Imported):
    added: int
    already_there: int
    patient: str | None


def _run(importer: Callable[[], dict | None]) -> Imported:
    return Imported(**_result(importer))


def _result(importer: Callable[[], dict | None]) -> dict:
    try:
        result = importer() or {}
    except IMPORT_FAILURES as error:
        raise HTTPException(422, f"Nothing was imported. {error}") from error
    imported = result.get("imported")
    counts = {"records": imported} if isinstance(imported, int) else imported
    return result | {"counts": counts, "skipped": [_describe(item) for item in result.get("skipped", [])]}


def _describe(skipped: object) -> str:
    if isinstance(skipped, dict) and "row" in skipped:
        return f"Row {skipped['row']}: {' '.join(skipped['errors'])}"
    if isinstance(skipped, dict):
        name = skipped["id"] if isinstance(skipped.get("id"), str) else ""
        return f"{skipped['resourceType']} {name}".strip() + f": {skipped['reason']}"
    return str(skipped)


def _file(content: str, name: str, media_type: str) -> Response:
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/people/{person_id}/export/backup")
def export_person_backup(person: OpenPerson, db_path: DbPath) -> Response:
    return _file(imports_exports.export_json_backup(db_path, person["id"]), "phr_backup.json", "application/json")


@router.get("/people/{person_id}/export/fhir")
def export_person_fhir(person: OpenPerson, db_path: DbPath, version: FhirVersion = "R4") -> Response:
    bundle = imports_exports.export_fhir_bundle(version, person["id"], db_path=db_path)
    return _file(bundle, f"phr_fhir_{version.lower()}_bundle.json", fhir.FHIR_MIME_TYPE)


@router.get("/export/backup", dependencies=[ForEveryone])
def export_backup(db_path: DbPath) -> Response:
    return _file(imports_exports.export_json_backup(db_path), "phr_backup.json", "application/json")


@router.get("/export/fhir", dependencies=[ForEveryone])
def export_fhir(db_path: DbPath, version: FhirVersion = "R4") -> Response:
    bundle = imports_exports.export_fhir_bundle(version, db_path=db_path)
    return _file(bundle, f"phr_fhir_{version.lower()}_bundle.json", fhir.FHIR_MIME_TYPE)


@router.get("/samples/{kind}")
def sample_csv(kind: Literal["labs", "wearables"]) -> Response:
    content = imports_exports.sample_labs_csv() if kind == "labs" else imports_exports.sample_wearables_csv()
    return _file(content, f"sample_{kind}.csv", "text/csv")


@router.post("/people/{person_id}/import/apple-health", openapi_extra=FILE_BODY)
def import_apple_health(file: UploadedFile, person: OpenPerson, db_path: DbPath) -> AppleHealthImported:
    return AppleHealthImported(**_result(lambda: apple_health.import_export(BytesIO(file), person["id"], db_path=db_path)))


@router.post("/people/{person_id}/import/health-record", openapi_extra=FILE_BODY)
def import_health_record(file: UploadedFile, person: OpenPerson, db_path: DbPath) -> HealthRecordImported:
    return HealthRecordImported(**_result(lambda: hospital_records.import_file(file, person["id"], db_path=db_path)))


class LabReportText(BaseModel):
    text: str = Field(max_length=MOST_REPORT_LETTERS)


class LabReportChoice(LabReportText):
    collected: date
    lines: set[int]


class LabReportRow(BaseModel):
    line: int
    written: str
    test_name: str
    result_value: str
    unit: str
    flag: str
    range: str


class LabReport(BaseModel):
    patient: str | None
    collected: date | None
    rows: list[LabReportRow]
    unread: list[str]


def _refusing[T](work: Callable[[], T]) -> T:
    try:
        return work()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


class PdfText(BaseModel):
    text: str
    pages_not_read: list[int]


@router.post("/people/{person_id}/read/pdf", openapi_extra=FILE_BODY)
def read_pdf(file: UploadedFile, _: OpenPerson) -> PdfText:
    opened = PdfText.model_validate(_refusing(lambda: pdf_text.read(file)))
    if len(opened.text) > MOST_REPORT_LETTERS:
        raise HTTPException(422, pdf_text.TOO_LONG)
    return opened


@router.post("/people/{person_id}/read/lab-report")
def read_lab_report(report: LabReportText, person: OpenPerson) -> LabReport:
    return LabReport.model_validate(_refusing(lambda: lab_report.read(report.text, person)))


@router.post("/people/{person_id}/import/lab-report")
def import_lab_report(choice: LabReportChoice, person: OpenPerson, db_path: DbPath) -> HealthRecordImported:
    return HealthRecordImported(**_result(lambda: lab_report.save(choice.text, choice.lines, choice.collected, person, db_path)))


@router.post("/people/{person_id}/import/{kind}", openapi_extra=FILE_BODY)
def import_csv(kind: Literal["labs", "wearables"], file: UploadedFile, person: OpenPerson, db_path: DbPath) -> Imported:
    importer = imports_exports.import_labs_csv if kind == "labs" else imports_exports.import_wearables_csv
    return _run(lambda: importer(BytesIO(file), person["id"], db_path=db_path))


@router.post("/import/backup", openapi_extra=FILE_BODY)
def restore_backup(file: UploadedFile, _: EveryoneOpen, db_path: DbPath, clear_existing: bool = False) -> Imported:
    result = _run(lambda: imports_exports.import_json_backup(file.decode("utf-8"), clear_existing, db_path=db_path))
    return result.model_copy(update={"counts": None})


@router.post("/import/fhir", openapi_extra=FILE_BODY)
def import_fhir(file: UploadedFile, _: EveryoneOpen, db_path: DbPath, clear_existing: bool = False) -> Imported:
    return _run(lambda: imports_exports.import_fhir_bundle(file.decode("utf-8"), clear_existing, db_path=db_path))
