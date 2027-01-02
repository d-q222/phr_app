from __future__ import annotations

import json
from collections.abc import Iterator
from io import StringIO
from pathlib import Path

import db
import fhir
import services
from validation import (
    is_blank,
    normalize_optional_number,
    parse_plain_decimal,
    validate_allergy,
    validate_appointment,
    validate_condition,
    validate_health_entry,
    validate_lab,
    validate_medication,
    validate_person,
    validate_reminder,
    validate_wearable,
    with_usual_day,
)

BACKUP_VALIDATORS = {
    "people": validate_person,
    "allergies": validate_allergy,
    "medications": validate_medication,
    "lab_results": validate_lab,
    "health_entries": validate_health_entry,
    "appointments": validate_appointment,
    "reminders": validate_reminder,
    "wearable_records": validate_wearable,
    "conditions": validate_condition,
}


SYSTEM_COLUMNS = {"id", "person_id", "created_at", "updated_at"}


_CSV_NA_TOKENS = {
    "",
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NULL",
    "NaN",
    "None",
    "n/a",
    "nan",
    "null",
}

_LITERAL_CSV_FIELDS = {"result_value", "notes"}


def _csv_cell(row, column: str) -> str:
    value = row.get(column, "")
    text = "" if value is None else str(value)
    if column in _LITERAL_CSV_FIELDS:
        return text
    return "" if text in _CSV_NA_TOKENS else text


def _csv_rows(file_obj) -> Iterator[tuple[int, dict]]:
    import pandas as pd

    written = file_obj.read()
    text = written.decode("utf-8-sig") if isinstance(written, bytes) else written
    table = text.lstrip()
    line = 2 + text[: len(text) - len(table)].count("\n")
    for row in pd.read_csv(StringIO(table), dtype=str, keep_default_na=False, skip_blank_lines=False).fillna("").to_dict("records"):
        if any(row.values()):
            yield line, row
        line += 1 + sum(value.count("\n") for value in row.values())


def import_labs_csv(file_obj, person_id: int, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    rows = list(_csv_rows(file_obj))
    imported = 0
    skipped = []
    with db.write_transaction(db_path) as connection:
        for line, row in rows:
            data = {
                "test_name": _csv_cell(row, "test_name"),
                "result_value": _csv_cell(row, "result_value"),
                "numeric_value": _csv_cell(row, "numeric_value"),
                "unit": _csv_cell(row, "unit"),
                "reference_low": _csv_cell(row, "reference_low"),
                "reference_high": _csv_cell(row, "reference_high"),
                "flag": _csv_cell(row, "flag"),
                "lab_date": _csv_cell(row, "lab_date"),
                "notes": _csv_cell(row, "notes"),
            }
            errors = validate_lab(data)
            if is_blank(data["result_value"]) and is_blank(data["numeric_value"]):
                errors.append("There is no result. The column must be called result_value.")
            if errors:
                skipped.append({"row": line, "errors": errors})
                continue
            data["numeric_value"] = normalize_optional_number(data["numeric_value"])
            if data["numeric_value"] is None:
                data["numeric_value"] = parse_plain_decimal(data["result_value"])
            data["reference_low"] = normalize_optional_number(data["reference_low"])
            data["reference_high"] = normalize_optional_number(data["reference_high"])
            services.create_item("lab_results", person_id, data, db_path=db_path, connection=connection)
            imported += 1
    return {"imported": imported, "skipped": skipped}


def import_wearables_csv(file_obj, person_id: int, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    rows = list(_csv_rows(file_obj))
    imported = 0
    skipped = []
    with db.write_transaction(db_path) as connection:
        for line, row in rows:
            data: dict[str, object] = {column: _csv_cell(row, column) for column in ("metric_type", "value", "unit", "timestamp", "source")}
            errors = validate_wearable(data)
            if errors:
                skipped.append({"row": line, "errors": errors})
                continue
            data["value"] = float(str(data["value"]))
            data["timestamp"] = with_usual_day(str(data["timestamp"]))
            services.create_item("wearable_records", person_id, data, db_path=db_path, connection=connection)
            imported += 1
    return {"imported": imported, "skipped": skipped}


def _person_scoped_tables(person_id: int, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    person = services.get_person(person_id, db_path=db_path)
    tables = {table: [] for table in db.TABLES}
    if not person:
        return tables
    tables["people"] = [person]
    for table in db.TABLES:
        if table == "people":
            continue
        tables[table] = services.list_items(table, person_id, order_by="id", descending=False, db_path=db_path)
    return tables


def export_json_backup(db_path: Path | str | None = None, person_id: int | None = None) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    tables = _person_scoped_tables(person_id, db_path=db_path) if person_id is not None else db.export_all_tables(db_path=db_path)
    return json.dumps({"version": 1, "tables": tables}, indent=2)


def _checked_row(table: str, index: int, values: dict) -> dict:
    errors = BACKUP_VALIDATORS[table]({key: value for key, value in values.items() if key not in SYSTEM_COLUMNS})
    if errors:
        raise ValueError(f"Backup table '{table}' row {index} is invalid: {'; '.join(errors)}")
    if table == "lab_results":
        for key in ("numeric_value", "reference_low", "reference_high"):
            if key in values and not is_blank(values[key]):
                values[key] = normalize_optional_number(values[key])
    elif table == "wearable_records" and "value" in values and not is_blank(values["value"]):
        values["value"] = float(values["value"])
    elif table == "health_entries" and "severity" in values and not is_blank(values["severity"]):
        values["severity"] = int(float(values["severity"]))
    return values


def _validate_backup_tables(tables: dict, exported_here: bool) -> dict:
    validated = {}
    for table, rows in tables.items():
        if table not in db.TABLES:
            validated[table] = rows
            continue
        if not isinstance(rows, list):
            raise ValueError(f"Backup table '{table}' must be a list of records.")
        validated[table] = []
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                raise ValueError(f"Backup table '{table}' contains a non-object record.")
            values = {key: value for key, value in row.items() if key in {"id", *db.TABLE_COLUMNS[table]}}
            is_ours = exported_here and not any(isinstance(value, bool) for key, value in values.items() if key != "profile_password_enabled")
            validated[table].append(values if is_ours else _checked_row(table, index, values))
    return validated


def import_json_backup(payload_text: str, clear_existing: bool = False, db_path: Path | str | None = None) -> None:
    db_path = db.DB_PATH if db_path is None else db_path
    payload = json.loads(payload_text)
    if not isinstance(payload, dict):
        raise ValueError("Backup JSON must be an object.")
    tables = payload.get("tables", payload)
    if not isinstance(tables, dict):
        raise ValueError("Backup JSON 'tables' must be an object.")
    tables = _validate_backup_tables(tables, exported_here="version" in payload)
    if not any(tables.get(table) for table in db.TABLES):
        raise ValueError("This is not a backup from this app, or it holds no records.")
    db.import_all_tables(tables, clear_existing=clear_existing, db_path=db_path)


def export_fhir_bundle(version: str = "R4", person_id: int | None = None, db_path: Path | str | None = None) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    return fhir.export_bundle(version, person_id=person_id, db_path=db_path)


def import_fhir_bundle(payload_text: str, clear_existing: bool = False, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    return fhir.import_bundle(payload_text, clear_existing=clear_existing, db_path=db_path)


def sample_labs_csv() -> str:
    return "test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes\nHemoglobin A1c,5.6,5.6,%,4.0,5.6,Normal,2026-04-28,\n"


def sample_wearables_csv() -> str:
    return "metric_type,value,unit,timestamp,source\nSteps,7500,steps,2026-04-28,Manual\n"
