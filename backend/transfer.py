"""Files in and out: CSV imports, FHIR bundles and JSON backups."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

import fhir
import imports_exports
from backend.access import DbPath, OpenPerson, open_everyone

router = APIRouter(prefix="/api")
MAX_FILE_BYTES = 100 * 1024 * 1024
# What the importers raise for a file they cannot read. The app-wide handlers in main.py answer for db errors.
IMPORT_FAILURES = (ValueError, TypeError, AttributeError, LookupError, ArithmeticError, RecursionError)
ForEveryone = Depends(open_everyone)
EveryoneOpen = Annotated[None, ForEveryone]
FhirVersion = Literal["R4", "R5"]


async def uploaded_file(request: Request) -> bytes:
    """The request body is the file itself."""
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(413, "This file is larger than 100 MB")
    return bytes(content)


UploadedFile = Annotated[bytes, Depends(uploaded_file)]
FILE_BODY = {"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}}


class Imported(BaseModel):
    """What an import did. ``counts`` is null for a backup restore, which does not count its records."""

    counts: dict[str, int] | None
    skipped: list[str]


def _run(importer: Callable[[], dict | None]) -> Imported:
    """Importers run in one transaction, so any failure means nothing was changed."""
    try:
        result = importer() or {}
    except IMPORT_FAILURES as error:
        raise HTTPException(422, f"Nothing was imported. {error}") from error
    imported = result.get("imported")
    counts = {"records": imported} if isinstance(imported, int) else imported
    return Imported(counts=counts, skipped=[_describe(item) for item in result.get("skipped", [])])


def _describe(skipped: object) -> str:
    if isinstance(skipped, dict) and "row" in skipped:
        return f"Row {skipped['row']}: {' '.join(skipped['errors'])}"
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


# In each import the file comes first, so the lock is checked once it has arrived and not only when it began.
@router.post("/people/{person_id}/import/{kind}", openapi_extra=FILE_BODY)
def import_csv(kind: Literal["labs", "wearables"], file: UploadedFile, person: OpenPerson, db_path: DbPath) -> Imported:
    importer = imports_exports.import_labs_csv if kind == "labs" else imports_exports.import_wearables_csv
    return _run(lambda: importer(BytesIO(file), person["id"], db_path=db_path))


# Both of these can write to any profile, so they need every profile unlocked.
@router.post("/import/backup", openapi_extra=FILE_BODY)
def restore_backup(file: UploadedFile, _: EveryoneOpen, db_path: DbPath, clear_existing: bool = False) -> Imported:
    result = _run(lambda: imports_exports.import_json_backup(file.decode("utf-8"), clear_existing, db_path=db_path))
    return result.model_copy(update={"counts": None})


@router.post("/import/fhir", openapi_extra=FILE_BODY)
def import_fhir(file: UploadedFile, _: EveryoneOpen, db_path: DbPath, clear_existing: bool = False) -> Imported:
    return _run(lambda: imports_exports.import_fhir_bundle(file.decode("utf-8"), clear_existing, db_path=db_path))


