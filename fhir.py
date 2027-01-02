from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import db
import services
from clinical_codes import TESTS, VACCINES, VITALS, lab_flag, named_test, vital, worst_flag, worst_severity
from incoming import says_none, with_whole_dates
from models import CONDITION_SOURCES
from validation import (
    normalize_optional_number,
    parse_plain_decimal,
    validate_allergy,
    validate_appointment,
    validate_condition,
    validate_health_entry,
    validate_lab,
    validate_medication,
    validate_reminder,
    validate_wearable,
)

SUPPORTED_FHIR_VERSIONS = ["R4", "R5"]
OWN_BUNDLE = "phr-export"
USUAL_RANGE = re.compile(r"\b(?:normal|reference|usual|standard)\b", re.IGNORECASE)
FHIR_MIME_TYPE = "application/fhir+json"
DOSE_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:medication-dose"
FREQUENCY_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:medication-frequency"
LAB_NUMBER_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:lab-number"
LAB_UNIT_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:lab-unit"
PROFILE_NOTES_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:profile-notes"


FHIR_VALIDATORS = {
    "allergies": validate_allergy,
    "medications": validate_medication,
    "lab_results": validate_lab,
    "health_entries": validate_health_entry,
    "appointments": validate_appointment,
    "reminders": validate_reminder,
    "wearable_records": validate_wearable,
    "conditions": validate_condition,
}


def normalize_fhir_version(version: str) -> str:
    normalized = version.upper()
    if normalized not in SUPPORTED_FHIR_VERSIONS:
        raise ValueError(f"FHIR version must be one of: {', '.join(SUPPORTED_FHIR_VERSIONS)}.")
    return normalized


def export_bundle(version: str = "R4", person_id: int | None = None, db_path: Path | str | None = None) -> str:
    db_path = db.DB_PATH if db_path is None else db_path
    version = normalize_fhir_version(version)
    people = services.list_people(db_path=db_path) if person_id is None else [person] if (person := services.get_person(person_id, db_path=db_path)) else []

    entries = []
    for person in people:
        entries.append(_entry(_patient_resource(person)))
        current_person_id = int(person["id"])
        entries.extend(
            _entry(_allergy_resource(allergy, version))
            for allergy in services.list_items("allergies", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_medication_statement_resource(medication, version))
            for medication in services.list_items("medications", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_lab_observation_resource(lab))
            for lab in services.list_items("lab_results", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_health_entry_observation_resource(item))
            for item in services.list_items("health_entries", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_appointment_resource(appointment, version))
            for appointment in services.list_items("appointments", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_task_resource(reminder))
            for reminder in services.list_items("reminders", current_person_id, order_by="id", descending=False, db_path=db_path)
        )
        entries.extend(
            _entry(_wearable_observation_resource(wearable))
            for wearable in services.list_items("wearable_records", current_person_id, order_by="id", descending=False, db_path=db_path)
        )

    bundle = {
        "resourceType": "Bundle",
        "id": OWN_BUNDLE,
        "type": "collection",
        "timestamp": datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z",
        "meta": {"tag": [_coding("urn:phr:fhir-version", version, f"FHIR {version}")]},
        "entry": entries,
    }
    return json.dumps(bundle, indent=2)


_PERSON_BOOKKEEPING_COLUMNS = frozenset({"created_at", "updated_at"})
_PERSON_LOSS_DESCRIPTIONS = {
    "profile_password_enabled": "password protection (profiles would come back unlocked)",
    "profile_password_hash": "stored profile passwords",
    "profile_password_hint": "profile password hints",
    "notes": "profile notes (replaced with a fixed 'Imported from FHIR.' string)",
    "sex": "profile sex values FHIR cannot represent",
    "name": "profile names FHIR cannot represent",
    "date_of_birth": "profile dates of birth",
    "relationship": "profile relationships",
    "emergency_contact": "profile emergency contacts",
}


def tables_this_bundle_restores(resources: Sequence[dict], *, is_own: bool = False) -> set[str]:
    tables = {"people"} if any(r.get("resourceType") == "Patient" for r in resources) else set()
    for resource in resources:
        if resource.get("resourceType") != "Patient" and not _refused_reason(resource):
            tables.update(table for table, _ in _checked_records(resource, is_own=is_own)[0])
    return tables


def _lossy_person_columns(people: Sequence[dict]) -> set[str]:
    lossy: set[str] = set()
    for row in people:
        restored = person_from_patient(_patient_resource(row))
        for column in db.TABLE_COLUMNS["people"]:
            if column in _PERSON_BOOKKEEPING_COLUMNS or column in lossy:
                continue
            stored = row.get(column)
            if stored in (None, "", 0):
                continue
            if restored.get(column) != stored:
                lossy.add(column)
    return lossy


def bundle_person_ids(resources: Sequence[dict]) -> set[str]:
    found = set()
    for resource in resources:
        if resource.get("resourceType") != "Patient":
            continue
        for identifier in resource.get("identifier", []):
            if identifier.get("system") == "urn:phr:ids:person" and identifier.get("value"):
                found.add(str(identifier["value"]))
    return found


def unrestorable_state(
    db_path: Path | str | None = None,
    bundle_people: set[str] | None = None,
    bundle_tables: set[str] | None = None,
) -> list[str]:
    db_path = db.DB_PATH if db_path is None else db_path
    restorable = db.TABLES if bundle_tables is None else bundle_tables
    losses = []
    for table in db.TABLES:
        if table in restorable:
            continue
        if db.list_records(table, db_path=db_path):
            losses.append(table)

    people = db.list_records("people", db_path=db_path)
    losses.extend(_PERSON_LOSS_DESCRIPTIONS.get(column, f"people.{column}") for column in sorted(_lossy_person_columns(people)))

    if bundle_people is not None and any(str(row["id"]) not in bundle_people for row in people):
        losses.append("profiles this bundle does not contain")
    return losses


def refuse_unrestorable_clear(resources: Sequence[dict], db_path: Path | str | None = None, *, is_own: bool = False) -> None:
    blocked = unrestorable_state(
        db_path,
        bundle_people=bundle_person_ids(resources),
        bundle_tables=tables_this_bundle_restores(resources, is_own=is_own),
    )
    if not blocked:
        return
    protected = any(row.get("profile_password_enabled") for row in db.list_records("people", db_path=db_path))
    detail = "some existing data" if protected else ", ".join(blocked)
    raise ValueError(
        "Clearing existing records would permanently delete data this FHIR bundle cannot restore: "
        f"{detail}. Import without clearing, or use a JSON backup, which does round-trip all of it."
    )


def import_bundle(payload_text: str, clear_existing: bool = False, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    payload = json.loads(payload_text)
    resources, is_own = resources_in(payload), payload.get("id") == OWN_BUNDLE
    if clear_existing:
        refuse_unrestorable_clear(resources, db_path, is_own=is_own)
    with db.write_transaction(db_path) as connection:
        held = [table for table in db.TABLES if clear_existing and db.list_records(table, db_path=db_path)]
        if clear_existing:
            db.import_all_tables(
                {table: [] for table in db.TABLES},
                clear_existing=True,
                db_path=db_path,
                connection=connection,
            )

        imported = dict.fromkeys(db.TABLES, 0)
        skipped = []
        patient_map: dict[str, int | None] = {}

        for patient in _patients(resources):
            resource = patient[-1]
            person_id = services.create_person(person_from_patient(resource), db_path=db_path, connection=connection)
            imported["people"] += 1
            for key in set().union(*map(_reference_keys, patient)):
                patient_map[key] = None if key in patient_map else person_id

        others = {resource["_fullUrl"] for resource in resources if resource.get("_fullUrl") and resource.get("resourceType") != "Patient"}
        only_person_id = person_id if imported["people"] == 1 else None
        for resource in resources:
            resource_type = resource.get("resourceType")
            if resource_type == "Patient":
                continue
            refusal = _refused_reason(resource)
            if refusal:
                skipped.append({"resourceType": resource_type or "Unknown", "id": resource.get("id"), "reason": refusal})
                continue
            person_id = _resolve_patient_id(resource, patient_map, only_person_id, others)
            if person_id is None:
                skipped.append({"resourceType": resource_type or "Unknown", "id": resource.get("id"), "reason": "No matching Patient resource."})
                continue
            records, problem = _checked_records(resource, is_own=is_own)
            if problem:
                skipped.append({"resourceType": resource_type or "Unknown", "id": resource.get("id"), "reason": problem})
            for table, data in records:
                services.create_item(table, person_id, data, db_path=db_path, connection=connection)
                imported[table] += 1

        if lost := [table.replace("_", " ") for table in held if not imported[table]]:
            raise ValueError(f"Nothing was changed. This file would have removed every one of these and brought none back: {', '.join(lost)}.")
        return {"imported": imported, "skipped": skipped}


def problems_of(table: str, data: dict, *, is_own: bool = False) -> str | None:
    unchecked = {"flag": None} if table == "lab_results" else {"timestamp": date.min.isoformat()} if is_own and data.get("timestamp") else {}
    return "; ".join(FHIR_VALIDATORS[table](data | unchecked)) or None


def _checked_records(resource: dict, *, is_own: bool = False) -> tuple[list[tuple[str, dict]], str | None]:
    found = [(table, with_whole_dates(table, data)) for table, data in _local_records_from_resource(resource)]
    if not found:
        return [], "Unsupported FHIR resource."
    if not is_own and (none := says_none(*found[0])):
        return [], none
    problems = [problems_of(table, data, is_own=is_own) for table, data in found]
    good = [record for record, problem in zip(found, problems, strict=True) if problem is None]
    return good, next(filter(None, [*problems, _left_out(resource)]), None)


class SeveralPatients(ValueError):
    pass


def records_of_one_patient(payload_text: str) -> tuple[list[tuple[str, dict]], list[dict]]:
    payload = json.loads(payload_text)
    patients_in(payload)
    records, skipped = [], []
    for resource in resources_in(payload):
        found, problem = [], _refused_reason(resource) or _not_theirs(resource)
        if not problem:
            found, problem = _checked_records(resource)
        if any(has_no_result(*record) for record in found):
            found, problem = [record for record in found if not has_no_result(*record)], NO_RESULT
        if problem:
            name = _human_label(resource.get("code") or resource.get("medicationCodeableConcept") or resource.get("vaccineCode"))
            skipped.append({"resourceType": resource.get("resourceType") or "Unknown", "id": resource.get("id"), "reason": problem, "name": name})
        records += found
    return records, skipped


NO_RESULT = "The source gives no result that can be read."


def has_no_result(table: str, data: dict) -> bool:
    return table == "lab_results" and data.get("result_value") in (None, "") and data.get("numeric_value") is None


def patients_in(payload: dict) -> set[str]:
    named = _patients_named(payload)
    same: dict[str, str] = {}
    for entry in payload.get("entry") or []:
        resource = entry.get("resource") or {}
        if resource.get("resourceType") == "Patient" and entry.get("fullUrl"):
            same[entry["fullUrl"]] = f"Patient/{resource['id']}" if resource.get("id") else entry["fullUrl"]
    patients = {same.get(patient, patient) for _, patient in named} | set(same.values())
    if len(patients) > 1 or len({server for server, _ in named if server}) > 1:
        raise SeveralPatients("This file names more than one patient.")
    return patients


def _not_theirs(resource: dict) -> str | None:
    if resource.get("resourceType") == "Patient":
        return "Profile details are not taken from this file."
    named = [reference for reference in _patient_references(resource, set()) if reference.get("reference")]
    return "The record is not about a patient." if named and not any(_may_be_patient(reference, set()) for reference in named) else None


def _patients_named(value: object, key: str = "") -> set[tuple[str, str]]:
    if isinstance(value, list):
        return {patient for item in value for patient in _patients_named(item, key)}
    if not isinstance(value, dict):
        return set()
    found = {patient for name, item in value.items() for patient in _patients_named(item, name)}
    if value.get("resourceType") == "Patient" and value.get("id"):
        found.add(("", f"Patient/{value['id']}"))
    reference = str(value.get("reference") or "")
    if relative := _PATIENT_REFERENCE.search(reference):
        found.add((reference[: relative.start(1)], relative[1]))
    elif key in {"patient", "subject", "for"} and _may_be_patient(value, set()):
        found.add(("", re.sub("^#", "Patient/", reference) or _identifier_key(value["identifier"])))
    return found


def _entry(resource: dict) -> dict:
    return {"fullUrl": f"urn:uuid:{resource['resourceType'].lower()}-{resource['id']}", "resource": resource}


def _id(prefix: str, row: dict) -> str:
    return f"{prefix}-{row['id']}"


def _patient_ref(person_id: int) -> dict:
    return {"reference": f"Patient/person-{person_id}"}


def _coding(system: str, code: str, display: str | None = None) -> dict:
    coding = {"system": system, "code": code}
    if display:
        coding["display"] = display
    return coding


def _codeable_text(text: str | None, coding: dict | None = None) -> dict:
    concept: dict = {}
    if coding:
        concept["coding"] = [coding]
    if text:
        concept["text"] = str(text)
    return concept


def _note(text: str | None) -> list[dict]:
    return [{"text": str(text)}] if text else []


def _patient_resource(person: dict) -> dict:
    resource = {
        "resourceType": "Patient",
        "id": _id("person", person),
        "identifier": [{"system": "urn:phr:ids:person", "value": str(person["id"])}],
        "name": [{"text": person["name"]}],
    }
    gender = _gender_to_fhir(person.get("sex"))
    if gender:
        resource["gender"] = gender
    if person.get("date_of_birth"):
        resource["birthDate"] = person["date_of_birth"]
    if person.get("emergency_contact"):
        resource["contact"] = [{"name": {"text": person["emergency_contact"]}}]
    if person.get("relationship"):
        resource["extension"] = [
            {
                "url": "urn:phr:fhir:StructureDefinition:profile-relationship",
                "valueString": person["relationship"],
            }
        ]
    return resource


def _allergy_resource(allergy: dict, version: str) -> dict:
    reaction = {
        "description": allergy.get("reaction") or "",
        "severity": _severity_to_fhir(allergy.get("severity")),
    }
    if allergy.get("reaction"):
        if version == "R5":
            reaction["manifestation"] = [{"concept": _codeable_text(allergy["reaction"])}]
        else:
            reaction["manifestation"] = [_codeable_text(allergy["reaction"])]
    resource = {
        "resourceType": "AllergyIntolerance",
        "id": _id("allergy", allergy),
        "clinicalStatus": _codeable_text("Active", _coding("http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "active", "Active")),
        "code": _codeable_text(allergy.get("allergen")),
        "patient": _patient_ref(int(allergy["person_id"])),
        "reaction": [reaction],
        "note": _note(allergy.get("notes")),
    }
    return _strip_empty(resource)


def _medication_statement_resource(medication: dict, version: str) -> dict:
    extensions = []
    if medication.get("dose"):
        extensions.append({"url": DOSE_EXTENSION_URL, "valueString": str(medication["dose"])})
    if medication.get("frequency"):
        extensions.append({"url": FREQUENCY_EXTENSION_URL, "valueString": str(medication["frequency"])})
    resource = {
        "resourceType": "MedicationStatement",
        "id": _id("medication", medication),
        "status": _medication_status_to_fhir(medication, version),
        "subject": _patient_ref(int(medication["person_id"])),
        "effectivePeriod": _period(medication.get("start_date"), medication.get("end_date")),
        "dosage": [{"text": " ".join(part for part in [medication.get("dose"), medication.get("frequency")] if part)}],
        "note": _note(medication.get("notes")),
        "extension": extensions,
    }
    if version == "R5":
        if medication.get("status"):
            resource["adherence"] = _adherence(medication["status"])
        resource["medication"] = {"concept": _codeable_text(medication.get("name"))}
        if medication.get("reason"):
            resource["reason"] = [{"concept": _codeable_text(medication["reason"])}]
    else:
        resource["medicationCodeableConcept"] = _codeable_text(medication.get("name"))
        if medication.get("reason"):
            resource["reasonCode"] = [_codeable_text(medication["reason"])]
    return _strip_empty(resource)


def _lab_observation_resource(lab: dict) -> dict:
    resource = {
        "resourceType": "Observation",
        "id": _id("lab", lab),
        "status": "final",
        "category": [_codeable_text("Laboratory", _coding("http://terminology.hl7.org/CodeSystem/observation-category", "laboratory", "Laboratory"))],
        "code": _codeable_text(lab.get("test_name")),
        "subject": _patient_ref(int(lab["person_id"])),
        "effectiveDateTime": lab.get("lab_date"),
        "interpretation": [_codeable_text(lab["flag"])] if lab.get("flag") else [],
        "referenceRange": [_reference_range(lab.get("reference_low"), lab.get("reference_high"), lab.get("unit"))],
        "note": _note(lab.get("notes")),
    }
    number, written = lab.get("numeric_value"), lab.get("result_value")
    if number is not None and (not written or parse_plain_decimal(written) == number):
        resource["valueQuantity"] = _quantity(lab["numeric_value"], lab.get("unit"))
    elif lab.get("result_value"):
        resource["valueString"] = str(lab["result_value"])
        beside = {LAB_NUMBER_EXTENSION_URL: number, LAB_UNIT_EXTENSION_URL: lab.get("unit")}
        resource["extension"] = [{"url": url, "valueString": str(value)} for url, value in beside.items() if value not in (None, "")]
    return _strip_empty(resource)


def _health_entry_observation_resource(item: dict) -> dict:
    resource = {
        "resourceType": "Observation",
        "id": _id("health-entry", item),
        "status": "final",
        "category": [_codeable_text("Survey", _coding("http://terminology.hl7.org/CodeSystem/observation-category", "survey", "Survey"))],
        "code": _codeable_text(item.get("title")),
        "subject": _patient_ref(int(item["person_id"])),
        "effectiveDateTime": item.get("entry_date"),
        "bodySite": _codeable_text(item.get("body_part")),
        "valueString": item.get("note"),
        "component": [{"code": _codeable_text("Severity 1-10"), "valueInteger": int(item["severity"])}] if item.get("severity") is not None else [],
    }
    if item.get("body_system"):
        resource["category"].append(_codeable_text(item["body_system"]))
    return _strip_empty(resource)


def _wearable_observation_resource(wearable: dict) -> dict:
    return _strip_empty(
        {
            "resourceType": "Observation",
            "id": _id("wearable", wearable),
            "status": "final",
            "category": [_codeable_text("Wearable")],
            "code": _codeable_text(wearable.get("metric_type")),
            "subject": _patient_ref(int(wearable["person_id"])),
            "effectiveDateTime": wearable.get("timestamp"),
            "valueQuantity": _quantity(wearable.get("value"), wearable.get("unit")),
            "device": {"display": wearable.get("source")} if wearable.get("source") else None,
        }
    )


def _appointment_resource(appointment: dict, version: str) -> dict:
    resource = {
        "resourceType": "Appointment",
        "id": _id("appointment", appointment),
        "status": _appointment_status_to_fhir(appointment.get("status")),
        "description": appointment.get("title"),
        "requestedPeriod": [{"start": appointment.get("appointment_date")}],
        "participant": [{"actor": _patient_ref(int(appointment["person_id"])), "status": "accepted"}],
    }
    if appointment.get("notes"):
        if version == "R5":
            resource["note"] = _note(appointment["notes"])
        else:
            resource["comment"] = appointment["notes"]
    if appointment.get("provider"):
        resource["participant"].append({"actor": {"display": appointment["provider"]}, "status": "accepted"})
    if appointment.get("location"):
        resource["supportingInformation"] = [{"display": appointment["location"]}]
    return _strip_empty(resource)


def _task_resource(reminder: dict) -> dict:
    return _strip_empty(
        {
            "resourceType": "Task",
            "id": _id("reminder", reminder),
            "status": _task_status_to_fhir(reminder.get("status")),
            "intent": "plan",
            "code": _codeable_text(reminder.get("reminder_type")),
            "description": reminder.get("title"),
            "for": _patient_ref(int(reminder["person_id"])),
            "executionPeriod": {"end": reminder.get("due_date")},
            "note": _note(reminder.get("notes")),
        }
    )


def _quantity(value, unit: str | None) -> dict:
    quantity = {"value": float(value)}
    if unit:
        quantity["unit"] = unit
    return quantity


def _reference_range(low, high, unit: str | None) -> dict:
    result = {}
    if low is not None:
        result["low"] = _quantity(low, unit)
    if high is not None:
        result["high"] = _quantity(high, unit)
    return result


def _period(start: str | None, end: str | None) -> dict:
    period = {}
    if start:
        period["start"] = start
    if end:
        period["end"] = end
    return period


def _gender_to_fhir(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().lower()
    if normalized in {"male", "female", "other", "unknown"}:
        return normalized
    return {"f": "female", "m": "male"}.get(normalized, "unknown")


def _gender_from_fhir(value: str | None) -> str | None:
    if not value:
        return None
    return {"male": "Male", "female": "Female", "other": "Other", "unknown": "Unknown"}.get(value.lower(), value)


def _severity_to_fhir(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().lower()
    if normalized in {"mild", "moderate", "severe"}:
        return normalized
    return None


_ADHERENCE = {"Active": "taking", "Paused": "on-hold", "Completed": "stopped", "Stopped": "stopped", "Unknown": "unknown"}
_STATUS_OF_ADHERENCE = {
    "taking": "Active",
    "taking-as-directed": "Active",
    "taking-not-as-directed": "Active",
    "on-hold": "Paused",
    "on-hold-as-directed": "Paused",
    "stopped": "Stopped",
    "stopped-as-directed": "Stopped",
    "stopped-not-as-directed": "Stopped",
    "not-taking": "Stopped",
    "unknown": "Unknown",
}


def _adherence(status: str) -> dict:
    written = status if status in _ADHERENCE else "Unknown"
    return {"code": _codeable_text(written, _coding("http://hl7.org/fhir/CodeSystem/medication-statement-adherence", _ADHERENCE[written]))}


def _status_from_adherence(resource: dict, effective_period: dict) -> str | None:
    if resource.get("status") != "recorded":
        return None
    concept = (resource.get("adherence") or {}).get("code") or {}
    if concept.get("text") in _ADHERENCE:
        return concept["text"]
    codes = [coding.get("code") for coding in concept.get("coding") or []]
    status = next((_STATUS_OF_ADHERENCE[code] for code in codes if code in _STATUS_OF_ADHERENCE), None)
    return "Completed" if status == "Active" and _has_ended(effective_period) else status


def _has_ended(effective_period: dict | None) -> bool:
    end = str((effective_period or {}).get("end") or "")[:10]
    return bool(end) and end < date.today().isoformat()[: len(end)]


def _medication_status_to_fhir(medication: dict, version: str) -> str:
    normalized = (medication.get("status") or ("Active" if services.is_active(medication) else "Completed")).strip().lower()
    if version == "R5":
        return "recorded"
    return {
        "active": "active",
        "paused": "on-hold",
        "completed": "completed",
        "stopped": "stopped",
        "unknown": "unknown",
    }.get(normalized, "unknown")


def _medication_status_from_fhir(value: str | None, effective_period: dict | None = None) -> str:
    normalized = (value or "unknown").lower()
    mapped = {
        "active": "Active",
        "on-hold": "Paused",
        "completed": "Completed",
        "stopped": "Stopped",
        "unknown": "Unknown",
        "not-taken": "Stopped",
        "recorded": "Active",
        "draft": "Unknown",
    }.get(normalized, "Unknown")
    if normalized == "recorded" and _has_ended(effective_period):
        return "Completed"
    return mapped


def _appointment_status_to_fhir(value: str | None) -> str:
    normalized = (value or "Scheduled").strip().lower()
    return {
        "scheduled": "booked",
        "completed": "fulfilled",
        "canceled": "cancelled",
        "missed": "noshow",
        "needs follow-up": "pending",
        "needs-follow-up": "pending",
    }.get(normalized, "booked")


def _appointment_status_from_fhir(value: str | None) -> str:
    return {
        "booked": "Scheduled",
        "fulfilled": "Completed",
        "cancelled": "Canceled",
        "noshow": "Missed",
        "pending": "Needs Follow-Up",
    }.get((value or "").lower(), "Scheduled")


def _task_status_to_fhir(value: str | None) -> str:
    normalized = (value or "Upcoming").strip().lower()
    return {
        "upcoming": "requested",
        "overdue": "requested",
        "completed": "completed",
        "dismissed": "cancelled",
    }.get(normalized, "requested")


def _task_status_from_fhir(value: str | None) -> str:
    return {
        "requested": "Upcoming",
        "accepted": "Upcoming",
        "ready": "Upcoming",
        "in-progress": "Upcoming",
        "completed": "Completed",
        "cancelled": "Dismissed",
        "entered-in-error": "Dismissed",
    }.get((value or "").lower(), "Upcoming")


def resources_in(payload: dict) -> list[dict]:
    if payload.get("resourceType") == "Bundle":
        resources = []
        for entry in payload.get("entry", []):
            if not entry.get("resource"):
                continue
            resource = dict(entry["resource"])
            if entry.get("fullUrl"):
                resource["_fullUrl"] = entry["fullUrl"]
            resources += [resource, *_results_inside(resource)]
        return _with_medicine_names(resources)
    if payload.get("resourceType"):
        return _with_medicine_names([payload, *_results_inside(payload)])
    raise ValueError("FHIR import must be a Bundle or a single FHIR resource.")


def _results_inside(report: dict) -> list[dict]:
    if report.get("resourceType") != "DiagnosticReport":
        return []
    shared = {key: report[key] for key in ("subject", "effectiveDateTime", "effectivePeriod", "category") if report.get(key)}
    if report.get("status") in {"entered-in-error", "cancelled"}:
        shared["status"] = report["status"]
        return [item | shared for item in report.get("contained") or [] if item.get("resourceType") == "Observation"]
    return [shared | item for item in report.get("contained") or [] if item.get("resourceType") == "Observation"]


def _reference_keys(patient: dict) -> set[str]:
    keys = {_identifier_key(identifier) for identifier in patient.get("identifier", []) if identifier.get("value")}
    if patient.get("_fullUrl"):
        keys.add(patient["_fullUrl"])
        relative = _PATIENT_REFERENCE.search(patient["_fullUrl"])
        if relative:
            keys.add(relative[1])
    if patient.get("id"):
        keys.add(f"Patient/{patient['id']}")
    return keys


def _identifier_key(identifier: dict) -> str:
    return f"identifier {identifier.get('system') or ''}|{identifier['value']}"


_PATIENT_REFERENCE = re.compile(r"(?:^|/)(Patient/[^/]+)(?:/_history/[^/]+)?$")


def _patients(resources: list[dict]) -> list[list[dict]]:
    found: list[list[dict]] = []
    for resource in resources:
        if resource.get("resourceType") == "Patient":
            same = next((patient for patient in found if _is_same_patient(patient[-1], resource)), None)
            if same is None:
                found.append([resource])
            else:
                same.append(resource)
                same.sort(key=lambda entry: str((entry.get("meta") or {}).get("lastUpdated") or ""))
    return found


def _is_same_patient(one: dict, other: dict) -> bool:
    here, there = (re.sub(r"/_history/[^/]+$", "", str(entry.get("_fullUrl") or "")) for entry in (one, other))
    if (here and there and here != there) or one.get("id") != other.get("id"):
        return False
    is_one_name = bool(one.get("name")) and one["name"] == other.get("name") and one.get("birthDate") == other.get("birthDate")
    return is_one_name or bool(here and here == there and one.get("id"))


def _resolve_patient_id(resource: dict, patient_map: dict[str, int | None], only_person_id: int | None, others: set[str]) -> int | None:
    named = _patient_references(resource, others)
    if not named:
        return only_person_id
    for reference in named:
        text = reference.get("reference")
        if text:
            relative = _PATIENT_REFERENCE.search(text)
            person_id = patient_map.get(text) or (patient_map.get(relative[1]) if relative else None)
        elif reference.get("identifier", {}).get("value"):
            person_id = patient_map.get(_identifier_key(reference["identifier"]))
        else:
            person_id = None
        if person_id is not None:
            return person_id
    return None


def _patient_references(resource: dict, others: set[str]) -> list[dict]:
    named = [resource[key] for key in ("patient", "subject", "for") if resource.get(key)]
    actors = [participant["actor"] for participant in resource.get("participant", []) if participant.get("actor")]
    return named or [actor for actor in actors if _may_be_patient(actor, others)]


def _may_be_patient(actor: dict, others: set[str]) -> bool:
    if actor.get("type"):
        return actor["type"] == "Patient"
    reference = actor.get("reference")
    if not reference:
        return bool(actor.get("identifier"))
    kind = re.search(r"(?:^|/)([A-Z][A-Za-z]+)/[^/]+(?:/_history/[^/]+)?$", reference)
    return reference not in others and (kind is None or kind[1] == "Patient")


def _with_medicine_names(resources: list[dict]) -> list[dict]:
    medicines = {key: item["code"] for item in resources if item.get("resourceType") == "Medication" and item.get("code") for key in _keys_of(item)}
    return [_with_medicine_name(resource, medicines) for resource in resources]


def _keys_of(resource: dict) -> list[str]:
    return [str(key) for key in (resource.get("_fullUrl"), f"Medication/{resource.get('id')}") if key]


def _with_medicine_name(resource: dict, medicines: dict[str, dict]) -> dict:
    written = resource.get("medication") or {}
    reference = resource.get("medicationReference") or written.get("reference")
    if not isinstance(reference, dict) or resource.get("medicationCodeableConcept"):
        return resource
    inside = {f"#{item.get('id')}": item.get("code") for item in resource.get("contained") or []}
    target = str(reference.get("reference") or "")
    name = inside.get(target) or medicines.get(target) or medicines.get("/".join(target.split("/")[-2:]))
    return resource | {"medicationCodeableConcept": name or {"text": reference.get("display")}}


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def person_from_patient(resource: dict) -> dict:
    name = None
    if resource.get("name"):
        first_name = resource["name"][0]
        name = first_name.get("text") or " ".join(first_name.get("given", []) + ([first_name.get("family")] if first_name.get("family") else []))
    contact = resource.get("contact", [{}])[0].get("name", {}).get("text") if resource.get("contact") else None
    relationship = None
    for extension in resource.get("extension", []):
        if extension.get("url", "").endswith("profile-relationship"):
            relationship = extension.get("valueString")
    return {
        "name": name or f"FHIR Patient {resource.get('id') or ''}".strip(),
        "date_of_birth": _text(resource.get("birthDate")),
        "sex": _gender_from_fhir(resource.get("gender")),
        "relationship": relationship,
        "emergency_contact": contact,
        "notes": _extension_value(resource, PROFILE_NOTES_EXTENSION_URL) or "Imported from FHIR.",
    }


UNIMPORTABLE_CONDITION_STATUSES = {
    "refuted": "the source states this condition was ruled out",
    "entered-in-error": "the source has retracted this record",
    "unconfirmed": "the source has not confirmed this condition",
    "provisional": "the source records this condition as provisional only",
    "differential": "the source lists this condition as a differential, not a finding",
}


_RETRACTED = "The source has retracted this record."
_NOT_GIVEN = "The source says this was not done."
_NOT_FINISHED = "The source says this was not finished."
NOT_DONE = {
    "not-done": dict.fromkeys(("Immunization", "Procedure"), _NOT_GIVEN),
    "preparation": {"Procedure": _NOT_GIVEN},
    "stopped": {"Procedure": _NOT_FINISHED},
    "in-progress": {"Procedure": _NOT_FINISHED},
    "on-hold": {"Procedure": _NOT_FINISHED},
    "cancelled": {"Observation": "The source canceled this test.", "DiagnosticReport": "The source canceled this report."},
    "draft": {"MedicationRequest": "This medicine was only drafted."},
}
NOT_RECORDS = dict.fromkeys(
    ("Medication", "Practitioner", "PractitionerRole", "Organization", "Location", "Provenance", "Device", "RelatedPerson"),
    "This only supports other records.",
)


def _refused_reason(resource: dict) -> str | None:
    kind = resource.get("resourceType")
    if kind in NOT_RECORDS:
        return NOT_RECORDS[kind]
    if reason := _RETRACTED if resource.get("status") == "entered-in-error" else NOT_DONE.get(str(resource.get("status") or ""), {}).get(str(kind)):
        return reason
    if resource.get("doNotPerform") is True:
        return "The source says not to do this."
    if kind == "MedicationRequest" and resource.get("intent") in {"proposal", "plan"}:
        return "This medicine was only proposed."
    if kind == "DiagnosticReport" and not resource.get("conclusion"):
        return "This report has no written conclusion. Its results are read on their own."
    if kind not in {"Condition", "AllergyIntolerance"}:
        return None
    status = resource.get("verificationStatus", {})
    candidates = [coding.get("code") for coding in status.get("coding", [])] + [status.get("text")]
    for candidate in candidates:
        code = str(candidate or "").strip().lower()
        if code in UNIMPORTABLE_CONDITION_STATUSES:
            return f"{kind} verificationStatus is '{code}': {UNIMPORTABLE_CONDITION_STATUSES[code]}."
    return None


def _discarded_code(value: dict | None) -> str | None:
    if not value or _human_label(value):
        return None
    for coding in value.get("coding", []):
        if coding.get("code"):
            system = coding.get("system") or "unknown system"
            return f"Imported with no readable name; source code {coding['code']} ({system})."
    return None


def _append_note(existing: str | None, extra: str | None) -> str | None:
    parts = [part for part in (existing, extra) if part]
    return " ".join(parts) if parts else None


def _human_label(value: dict | None) -> str | None:
    if not value:
        return None
    if value.get("text"):
        return value["text"]
    for coding in value.get("coding", []):
        if coding.get("display"):
            return coding["display"]
    return None


def _condition_from_resource(resource: dict) -> dict:
    source = None
    for reference in (resource.get("recorder"), resource.get("asserter")):
        display = (reference or {}).get("display")
        if display in CONDITION_SOURCES:
            source = display
            break
    ended = _date_part(resource.get("abatementDateTime") or (resource.get("abatementPeriod") or {}).get("end"))
    return {
        "condition_name": _human_label(resource.get("code")),
        "source": source,
        "noted_date": _date_part(resource.get("recordedDate") or resource.get("onsetDateTime")),
        "notes": _append_note(_notes_text(resource.get("note")), f"The source gives an end date of {ended}." if ended else None),
    }


def _allergy_from_resource(resource: dict) -> dict:
    reactions = resource.get("reaction") or []
    told = [
        text
        for item in reactions
        for text in ([item["description"]] if item.get("description") else map(_text_from_codeable_reference, item.get("manifestation") or []))
    ]
    severities = [item["severity"] for item in reactions if item.get("severity")]
    return {
        "allergen": _human_label(resource.get("code")) or "Unknown allergen",
        "reaction": ", ".join(dict.fromkeys(filter(None, told))) or None,
        "severity": worst_severity(severities) or next((severity.title() for severity in severities), None),
        "notes": _append_note(_notes_text(resource.get("note")), _append_note(_discarded_code(resource.get("code")), _no_longer(resource))),
    }


def _no_longer(resource: dict) -> str | None:
    status = resource.get("clinicalStatus") or {}
    codes = {str(coding.get("code")).lower() for coding in status.get("coding") or []} | {str(status.get("text")).lower()}
    found = next((code for code in ("resolved", "inactive", "remission") if code in codes), None)
    return f"The source lists this as {'in remission' if found == 'remission' else found}." if found else None


def _medication_from_request(resource: dict) -> dict:
    asked = resource.get("status")
    status = "Stopped" if asked in {"cancelled", "ended"} else resource.get("status")
    period = {"start": _date_part(resource.get("authoredOn"))}
    statement = {**resource, "dosage": resource.get("dosageInstruction"), "effectivePeriod": period}
    name = _human_label(resource.get("medicationCodeableConcept") or (resource.get("medication") or {}).get("concept"))
    return _medication_from_resource(statement | {"status": status}) | {"name": name}


def _immunization_from_resource(resource: dict) -> dict:
    lot = resource.get("lotNumber")
    vaccine = resource.get("vaccineCode") or {}
    known = next(
        (
            VACCINES[str(coding.get("code"))]
            for coding in vaccine.get("coding") or []
            if "cvx" in str(coding.get("system")) and str(coding.get("code")) in VACCINES
        ),
        None,
    )
    return {
        "entry_date": _date_part(resource.get("occurrenceDateTime")),
        "title": f"Vaccine: {_human_label(vaccine) or known or 'name not given'}",
        "body_system": "Immune/Allergy",
        "note": _append_note(_notes_text(resource.get("note")), _append_note(f"Lot {lot}." if lot else None, None if known else _discarded_code(vaccine))),
    }


def _procedure_from_resource(resource: dict) -> dict:
    periods = [resource.get(f"{when}Period") or {} for when in ("performed", "occurrence")]
    days = [resource.get(f"{when}DateTime") for when in ("performed", "occurrence")]
    return {
        "entry_date": _date_part(next(filter(None, [*days, *(period.get("start") for period in periods)]), None)),
        "title": f"Procedure: {_human_label(resource.get('code')) or 'name not given'}",
        "body_part": _text_from_codeable((resource.get("bodySite") or [None])[0]),
        "note": _append_note(_append_note(_notes_text(resource.get("note")), _human_label(resource.get("outcome"))), _discarded_code(resource.get("code"))),
    }


def _report_from_resource(resource: dict) -> dict:
    period = resource.get("effectivePeriod") or {}
    return {
        "entry_date": _date_part(resource.get("effectiveDateTime") or period.get("start") or resource.get("issued")),
        "title": f"Report: {_human_label(resource.get('code')) or 'name not given'}",
        "note": _append_note(resource.get("conclusion"), _discarded_code(resource.get("code"))),
    }


def _encounter_from_resource(resource: dict) -> dict:
    period = resource.get("period") or resource.get("actualPeriod") or {}
    people = [person.get("individual") or person.get("actor") or {} for person in resource.get("participant") or []]
    places = [(place.get("location") or {}).get("display") for place in resource.get("location") or []]
    kind = next(filter(None, map(_human_label, resource.get("type") or [])), None)
    return {
        "appointment_date": _date_part(period.get("start")),
        "title": kind or _human_label((resource.get("reasonCode") or [None])[0]) or "Visit",
        "provider": next((person["display"] for person in people if person.get("display")), None),
        "location": next(filter(None, places), None),
        "status": {"planned": "Scheduled", "cancelled": "Canceled"}.get(str(resource.get("status")), "Completed"),
    }


def _medication_from_resource(resource: dict) -> dict:
    effective = resource.get("effectivePeriod") or {}
    medication = resource.get("medicationCodeableConcept") or resource.get("medication", {}).get("concept")
    reason = None
    if resource.get("reasonCode"):
        reason = _human_label(resource["reasonCode"][0])
    elif resource.get("reason"):
        reason = _text_from_codeable_reference(resource["reason"][0])
    dose = _extension_value(resource, DOSE_EXTENSION_URL) or "; ".join(filter(None, map(_dose_of, resource.get("dosage") or []))) or None
    frequency = _extension_value(resource, FREQUENCY_EXTENSION_URL)
    return {
        "name": _human_label(medication) or "Unknown medication",
        "dose": dose,
        "frequency": frequency,
        "start_date": _date_part(effective.get("start")),
        "end_date": _date_part(effective.get("end")),
        "status": _status_from_adherence(resource, effective) or _medication_status_from_fhir(resource.get("status"), effective),
        "reason": reason,
        "notes": _append_note(_notes_text(resource.get("note")), _discarded_code(medication)),
    }


def _dose_of(dosage: dict) -> str | None:
    amounts = [_amount(given.get("doseQuantity") or {}) for given in dosage.get("doseAndRate") or []]
    told = " ".join(filter(None, [*amounts, _text_from_codeable((dosage.get("timing") or {}).get("code"))]))
    return dosage.get("text") or dosage.get("patientInstruction") or told or None


def _unit_of(quantity: dict) -> str | None:
    unit = quantity.get("unit") or quantity.get("code")
    return unit if unit != "1" else None


def _amount(quantity: dict) -> str | None:
    if quantity.get("value") is None:
        return None
    return " ".join(filter(None, (f"{quantity.get('comparator') or ''}{quantity['value']}", _unit_of(quantity))))


def _codes_of(concept: dict | None) -> list[str]:
    return [str(coding.get("code")) for coding in (concept or {}).get("coding") or [] if "loinc" in str(coding.get("system")).lower()]


def _vital_signs(resource: dict) -> list[tuple[str, dict]]:
    moment = resource.get("effectiveDateTime") or (resource.get("effectivePeriod") or {}).get("start")
    found = []
    for item in (resource, *(resource.get("component") or [])):
        metric = next((VITALS[code] for code in _codes_of(item.get("code")) if code in VITALS), None)
        quantity = item.get("valueQuantity") or {}
        if metric and quantity.get("value") is not None and not quantity.get("comparator"):
            found.append(("wearable_records", vital(metric, quantity["value"], quantity.get("unit") or quantity.get("code"), moment)))
    return found


def _left_out(resource: dict) -> str | None:
    if resource.get("resourceType") != "Observation" or not _vital_signs(resource) or _is_lab(resource):
        return None
    parts = [item for item in resource.get("component") or [] if any(code in VITALS for code in _codes_of(item.get("code")))]
    whole = [(item.get("valueQuantity") or {}) for item in parts]
    return "One of its numbers was missing or only a limit." if any(item.get("value") is None or item.get("comparator") for item in whole) else None


def _is_lab(resource: dict) -> bool:
    category = " ".join(_text_from_codeable(item) or "" for item in resource.get("category", []))
    codes = {str(coding.get("code")).lower() for item in resource.get("category", []) for coding in item.get("coding") or []}
    known = any(code in TESTS for code in _codes_of(resource.get("code")))
    return "laboratory" in category.lower() or bool(codes & {"laboratory", "lab"}) or known or str(resource.get("id") or "").startswith("lab-")


def _observation_from_resource(resource: dict) -> list[tuple[str, dict]]:
    category = " ".join(_text_from_codeable(item) or "" for item in resource.get("category", []))
    if _is_lab(resource):
        return [("lab_results", _lab_from_observation(item)) for item in _with_parts(resource)]
    if "wearable" in category.lower() or str(resource.get("id") or "").startswith("wearable-"):
        return [("wearable_records", _wearable_from_observation(resource))]
    return _vital_signs(resource) or [("health_entries", _health_entry_from_observation(resource))]


def _with_parts(resource: dict) -> list[dict]:
    parts = resource.get("component") or []
    whole = {
        key: value for key, value in resource.items() if key not in {"component", "interpretation", "referenceRange", "note"} and not key.startswith("value")
    }
    return [*([resource] if _written_value(resource) or not parts else []), *(whole | part for part in parts)]


def _written_value(resource: dict) -> str | None:
    quantity = resource.get("valueQuantity") or {}
    if quantity.get("value") is not None:
        return f"{quantity.get('comparator') or ''}{quantity['value']}"
    if ratio := resource.get("valueRatio"):
        sides = [(ratio.get(side) or {}).get("value") for side in ("numerator", "denominator")]
        return ":".join(str(side) for side in sides) if None not in sides else None
    if between := resource.get("valueRange"):
        ends = [(between.get(side) or {}).get("value") for side in ("low", "high")]
        return f"{ends[0]} to {ends[1]}" if None not in ends else f"<={ends[1]}" if ends[1] is not None else f">={ends[0]}" if ends[0] is not None else None
    plain = next((resource[key] for key in ("valueString", "valueInteger", "valueDateTime", "valueTime") if resource.get(key) is not None), None)
    return str(plain) if plain is not None else _text_from_codeable(resource.get("valueCodeableConcept"))


def _flag_from_fhir(concept: dict) -> str | None:
    codes = [coding.get("code") for coding in concept.get("coding") or []]
    text = _text_from_codeable(concept)
    return lab_flag(codes, text)


def _is_usual(kind: dict) -> bool:
    return any(coding.get("code") == "normal" for coding in kind.get("coding") or []) or bool(USUAL_RANGE.search(_text_from_codeable(kind) or ""))


def _reference_from(ranges: list[dict]) -> tuple[float | None, float | None, str | None]:
    usual = [item for item in ranges if not item.get("type") or _is_usual(item["type"])]
    if len(usual) == 1:
        low, high = ((usual[0].get(side) or {}).get("value") for side in ("low", "high"))
        if low is not None or high is not None:
            return low, high, None
    told = []
    for item in ranges:
        least, most = (_amount(item.get(side) or {}) for side in ("low", "high"))
        limits = f"{least} to {most}" if least and most else f"from {least}" if least else f"up to {most}" if most else ""
        told.append(" ".join(filter(None, (item.get("text"), limits))))
    return None, None, f"The lab's range: {'; '.join(filter(None, told))}." if any(told) else None


def _lab_from_observation(resource: dict) -> dict:
    quantity = resource.get("valueQuantity") or {}
    between = next(filter(None, (_unit_of((resource.get("valueRange") or {}).get(side) or {}) for side in ("low", "high"))), None)
    low, high, words = _reference_from(resource.get("referenceRange") or [])
    name, called = named_test(_codes_of(resource.get("code")), _text_from_codeable(resource.get("code")))
    return {
        "test_name": name or "Unknown test",
        "result_value": _written_value(resource),
        "numeric_value": normalize_optional_number(quantity["value"])
        if quantity.get("value") is not None and not quantity.get("comparator")
        else _extension_value(resource, LAB_NUMBER_EXTENSION_URL),
        "unit": _unit_of(quantity) or between or _extension_value(resource, LAB_UNIT_EXTENSION_URL),
        "reference_low": normalize_optional_number(low) if low is not None else None,
        "reference_high": normalize_optional_number(high) if high is not None else None,
        "flag": worst_flag(map(_flag_from_fhir, resource.get("interpretation") or [])),
        "lab_date": _date_part(resource.get("effectiveDateTime") or (resource.get("effectivePeriod") or {}).get("start")),
        "notes": _append_note(_append_note(_notes_text(resource.get("note")), called), words),
    }


def _wearable_from_observation(resource: dict) -> dict:
    quantity = resource.get("valueQuantity") or {}
    return {
        "metric_type": _text_from_codeable(resource.get("code")) or "Other",
        "value": quantity.get("value"),
        "unit": quantity.get("unit"),
        "timestamp": _text(resource.get("effectiveDateTime")),
        "source": resource.get("device", {}).get("display"),
    }


def _measured(resource: dict) -> str | None:
    written = _written_value(resource)
    unit = _unit_of(resource.get("valueQuantity") or {})
    return f"{written} {unit}" if written and unit else written


def _health_entry_from_observation(resource: dict) -> dict:
    severity, parts = None, []
    for component in resource.get("component", []):
        label = _text_from_codeable(component.get("code")) or ""
        if "severity" in label.lower():
            severity = component.get("valueInteger")
        elif measured := _measured(component):
            parts.append(f"{label}: {measured}." if label else f"{measured}.")
    categories = [_text_from_codeable(item) for item in resource.get("category", [])]
    body_system = next((item for item in categories if item and item.strip().lower() != "survey"), None)
    return {
        "entry_date": _date_part(resource.get("effectiveDateTime")),
        "title": _human_label(resource.get("code")) or "FHIR observation",
        "body_system": body_system,
        "body_part": _text_from_codeable(resource.get("bodySite")),
        "severity": severity,
        "note": _append_note(
            _append_note(_measured(resource) or _notes_text(resource.get("note")), " ".join(parts)),
            _discarded_code(resource.get("code")),
        ),
    }


def _appointment_from_resource(resource: dict) -> dict:
    requested_period = resource.get("requestedPeriod", [{}])[0] if resource.get("requestedPeriod") else {}
    provider = None
    for participant in resource.get("participant", []):
        actor = participant.get("actor", {})
        if actor.get("display") and actor.get("type") != "Patient" and not _PATIENT_REFERENCE.search(actor.get("reference") or ""):
            provider = actor["display"]
    return {
        "appointment_date": _date_part(requested_period.get("start") or resource.get("start")),
        "title": resource.get("description") or "FHIR appointment",
        "provider": provider,
        "location": resource.get("supportingInformation", [{}])[0].get("display") if resource.get("supportingInformation") else None,
        "status": _appointment_status_from_fhir(resource.get("status")),
        "notes": resource.get("comment") or _notes_text(resource.get("note")),
    }


def _task_from_resource(resource: dict) -> dict:
    period = resource.get("executionPeriod") or {}
    return {
        "reminder_type": _text_from_codeable(resource.get("code")) or "FHIR Task",
        "title": resource.get("description") or "FHIR task",
        "due_date": _date_part(period.get("end") or period.get("start")),
        "status": _task_status_from_fhir(resource.get("status")),
        "notes": _notes_text(resource.get("note")),
    }


def _text_from_codeable(value: dict | None) -> str | None:
    if not value:
        return None
    if value.get("text"):
        return value["text"]
    for coding in value.get("coding", []):
        if coding.get("display"):
            return coding["display"]
        if coding.get("code"):
            return coding["code"]
    return None


def _text_from_codeable_reference(value: dict | None) -> str | None:
    if not value:
        return None
    if value.get("concept"):
        return _text_from_codeable(value["concept"])
    if value.get("display"):
        return value["display"]
    if value.get("text"):
        return value["text"]
    return _text_from_codeable(value)


def _notes_text(notes: list[dict] | None) -> str | None:
    if not notes:
        return None
    values = [note.get("text") for note in notes if note.get("text")]
    return "\n".join(values) if values else None


def _extension_value(resource: dict, url: str) -> str | None:
    for extension in resource.get("extension", []):
        if extension.get("url") == url and extension.get("valueString"):
            return str(extension["valueString"])
    return None


def _date_part(value: str | None) -> str | None:
    if not value:
        return None
    return value[:10]


def _strip_empty(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            stripped = _strip_empty(item)
            if stripped not in (None, "", [], {}):
                result[key] = stripped
        return result
    if isinstance(value, list):
        result = []
        for item in value:
            stripped = _strip_empty(item)
            if stripped not in (None, "", [], {}):
                result.append(stripped)
        return result
    return value


READERS = {
    "AllergyIntolerance": ("allergies", _allergy_from_resource),
    "MedicationStatement": ("medications", _medication_from_resource),
    "MedicationRequest": ("medications", _medication_from_request),
    "Appointment": ("appointments", _appointment_from_resource),
    "Encounter": ("appointments", _encounter_from_resource),
    "Task": ("reminders", _task_from_resource),
    "Condition": ("conditions", _condition_from_resource),
    "Immunization": ("health_entries", _immunization_from_resource),
    "Procedure": ("health_entries", _procedure_from_resource),
    "DiagnosticReport": ("health_entries", _report_from_resource),
}


def _local_records_from_resource(resource: dict) -> list[tuple[str, dict]]:
    kind = str(resource.get("resourceType"))
    if kind == "Observation":
        return _observation_from_resource(resource)
    if kind not in READERS:
        return []
    table, read = READERS[kind]
    return [(table, read(resource))]
