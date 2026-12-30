from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import db
import services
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
FHIR_MIME_TYPE = "application/fhir+json"
DOSE_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:medication-dose"
FREQUENCY_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:medication-frequency"
LAB_NUMBER_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:lab-number"
LAB_UNIT_EXTENSION_URL = "urn:phr:fhir:StructureDefinition:lab-unit"
# Read on import only, never written on export. Profile notes are free text that can carry health
# detail, and `_patient_resource` has never emitted them; adding them to export would newly place
# that text into every exported file, which is a privacy change this feature does not need.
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
    if person_id is None:
        people = services.list_people(db_path=db_path)
    else:
        people = [person] if (person := services.get_person(person_id, db_path=db_path)) else []

    entries = []
    for person in people:
        entries.append(_entry(_patient_resource(person)))
        current_person_id = int(person["id"])
        for allergy in services.list_items("allergies", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_allergy_resource(allergy, version)))
        for medication in services.list_items("medications", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_medication_statement_resource(medication, version)))
        for lab in services.list_items("lab_results", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_lab_observation_resource(lab)))
        for item in services.list_items("health_entries", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_health_entry_observation_resource(item)))
        for appointment in services.list_items("appointments", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_appointment_resource(appointment, version)))
        for reminder in services.list_items("reminders", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_task_resource(reminder)))
        for wearable in services.list_items("wearable_records", current_person_id, order_by="id", descending=False, db_path=db_path):
            entries.append(_entry(_wearable_observation_resource(wearable)))

    bundle = {
        "resourceType": "Bundle",
        "id": "phr-export",
        "type": "collection",
        "timestamp": datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z",
        "meta": {"tag": [_coding("urn:phr:fhir-version", version, f"FHIR {version}")]},
        "entry": entries,
    }
    return json.dumps(bundle, indent=2)


# Regenerated on insert. Losing the previous values is bookkeeping, not data loss.
_PERSON_BOOKKEEPING_COLUMNS = frozenset({"created_at", "updated_at"})
# Phrasing for the columns whose loss needs more explanation than a column name gives. Anything not
# named here falls back to the raw column, so a newly added column still surfaces rather than hiding.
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


def tables_this_bundle_restores(resources: Sequence[dict]) -> set[str]:
    """Which tables the resources in hand can actually repopulate.

    Asked of the payload, not of the codebase's capabilities. The obvious version of this check --
    "which tables can the importer populate in principle", i.e. ``{"people", *FHIR_VALIDATORS}`` --
    is a trap, and a live one:

    ``FHIR_VALIDATORS`` is keyed by what the **importer** accepts. Restoring after a clear needs
    what the **exporter** emits. Those two sets coincided only by accident, and the very next change
    in this stack separates them: adding Condition *import* support puts ``conditions`` into
    ``FHIR_VALIDATORS`` while ``export_bundle`` still deliberately emits no Condition. A
    capability-derived guard would then stop reporting conditions as at risk, and a full export
    re-imported with "clear existing" would delete every tracked condition and restore none --
    reinstating, silently, the exact data loss this guard was written to prevent.

    Deriving from the bundle is immune to that, because a bundle that carries no Condition resource
    cannot restore the conditions table no matter what the importer is capable of.
    """

    tables = {"people"} if any(r.get("resourceType") == "Patient" for r in resources) else set()
    for resource in resources:
        if resource.get("resourceType") == "Patient":
            continue
        table, _ = _local_record_from_resource(resource)
        if table:
            tables.add(table)
    return tables


def _lossy_person_columns(people: Sequence[dict]) -> set[str]:
    """Which `people` columns actually lose their value in a Patient round trip, for these rows.

    Measured, not declared. An earlier version listed the "faithful" columns by hand and the list was
    wrong: `sex` looked faithful because Male/Female survive, but `_gender_to_fhir` collapses
    anything outside its vocabulary to "unknown" and `profile_form` takes free text, so a profile
    recorded as "Nonbinary" came back "Unknown" and the guard permitted the clear. A hand-written
    list also cannot notice a converter that later stops carrying a field.

    Round-tripping each real row through both converters answers the question directly, per value:
    "Female" is not flagged, "Nonbinary" is. It also stops a re-import loop from being blocked
    forever -- a profile already carrying the importer's own "Imported from FHIR." note round-trips
    to the identical string, so there is nothing to lose and nothing to refuse.
    """

    lossy: set[str] = set()
    for row in people:
        restored = _person_from_patient(_patient_resource(row))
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
    """The local person ids a bundle's Patient resources claim to be.

    ``_patient_resource`` stamps each Patient with ``identifier`` ``urn:phr:ids:person`` carrying the
    row's own id, so a bundle exported from this database names exactly which profiles it can put
    back. A bundle from elsewhere carries none of them, which is the correct answer: it cannot
    restore local profiles either.
    """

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
    """What a clear-and-replace FHIR import would destroy, as descriptions in a stable order.

    Three levels, because each of the first two alone gave false assurance:

    * whole tables the **incoming bundle** carries no resource for -- see
      ``tables_this_bundle_restores`` for why this is asked of the payload rather than of what the
      importer is capable of;
    * columns of ``people`` a ``Patient`` cannot carry, measured by round-tripping each real row
      through both converters (see ``_lossy_person_columns``) -- a password-protected profile with
      no conditions passed the table-level check and came back with ``profile_password_enabled``
      reset to 0, silently unlocked by an import;
    * **profiles this particular bundle does not contain.** The clear is database-wide while a
      bundle is usually one profile's export, so importing profile B's bundle over a two-profile
      database deleted profile A outright -- every table, restorable or not. Being *representable*
      in FHIR is not the same as being *in this bundle*, and only the second one saves the data.

    ``bundle_people`` is the set of local person ids the incoming bundle's Patients claim (see
    ``bundle_person_ids``). Passing ``None`` skips that check, for callers asking only "what is at
    risk here" without a specific payload in hand.

    **Names what would be lost, never how much, and stays generic when any profile is protected.**
    This is database-global by necessity and the result is shown verbatim to the user;
    AGENTS.md section 4 lists error messages among the channels a locked profile must not leak
    through. A count is a fact about someone's health, and so is the category, so when a protected
    profile exists the caller gets no categories at all.
    """

    db_path = db.DB_PATH if db_path is None else db_path
    # Falls back to "every table" only when no payload is supplied, i.e. a caller asking what is at
    # risk in the abstract. The destructive path always supplies one.
    restorable = db.TABLES if bundle_tables is None else bundle_tables
    losses = []
    for table in db.TABLES:
        if table in restorable:
            continue
        if db.list_records(table, db_path=db_path):
            losses.append(table)

    people = db.list_records("people", db_path=db_path)
    for column in sorted(_lossy_person_columns(people)):
        losses.append(_PERSON_LOSS_DESCRIPTIONS.get(column, f"people.{column}"))

    # Identity, not arithmetic. Counting Patients let one existing profile be replaced by one
    # unrelated incoming Patient: the counts matched, the guard passed, and the profile was gone.
    if bundle_people is not None and any(str(row["id"]) not in bundle_people for row in people):
        losses.append("profiles this bundle does not contain")
    return losses


def refuse_unrestorable_clear(resources: Sequence[dict], db_path: Path | str | None = None) -> None:
    """Raise if clearing before replaying `resources` would destroy something they cannot restore.

    Extracted from `import_bundle` rather than inlined: three separate changes in this stack each add
    a branch to that function, and it is the one place where a missed early return means data loss,
    so it should stay short enough to read in one go.

    A FHIR bundle carries no Condition on export, so clearing every table and replaying the bundle
    deleted a profile's tracked conditions with nothing able to bring them back -- while the result
    dict reported `conditions: 0`, indistinguishable from "the bundle had none". The rows cannot
    simply be spared either: `import_all_tables` deletes in reverse table order precisely so children
    go before `people`, and leaving conditions behind would fail the foreign key on the parent delete.
    """

    blocked = unrestorable_state(
        db_path,
        bundle_people=bundle_person_ids(resources),
        bundle_tables=tables_this_bundle_restores(resources),
    )
    if not blocked:
        return
    # Categories are withheld entirely when any profile is password-protected: "a profile here
    # tracks conditions" is health data about someone who locked their record, and this string is
    # shown verbatim to the user (AGENTS.md section 4).
    protected = any(row.get("profile_password_enabled") for row in db.list_records("people", db_path=db_path))
    detail = "some existing data" if protected else ", ".join(blocked)
    # The remedies named here are the ones that actually change this outcome. "Take a backup first"
    # does not: the guard would refuse the retry identically, which reads as a precondition the user
    # can satisfy when it is not one.
    raise ValueError(
        "Clearing existing records would permanently delete data this FHIR bundle cannot restore: "
        f"{detail}. Import without clearing, or use a JSON backup, which does round-trip all of it."
    )


def import_bundle(payload_text: str, clear_existing: bool = False, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    payload = json.loads(payload_text)
    resources = _resources_from_payload(payload)
    if clear_existing:
        # Outside the transaction: the guard reads the database, and a read taken after the DELETE
        # inside an open write transaction is the second-connection problem write_transaction warns
        # about. It raises before anything opens, so there is nothing to roll back.
        refuse_unrestorable_clear(resources, db_path)
    with db.write_transaction(db_path) as connection:
        if clear_existing:
            db.import_all_tables(
                {table: [] for table in db.TABLES},
                clear_existing=True,
                db_path=db_path,
                connection=connection,
            )

        imported = {table: 0 for table in db.TABLES}
        skipped = []
        patient_map: dict[str, int | None] = {}

        for patient in _patients(resources):
            resource = patient[-1]
            person_id = services.create_person(
                _person_from_patient(resource), db_path=db_path, connection=connection
            )
            imported["people"] += 1
            for key in set().union(*map(_reference_keys, patient)):
                # Two patients under one reference: it says nothing about which is meant.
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
            table, data = _local_record_from_resource(resource)
            if not table:
                skipped.append({"resourceType": resource_type or "Unknown", "id": resource.get("id"), "reason": "Unsupported FHIR resource."})
                continue
            # Storage keeps a flag it does not know word for word. Dropping the result would hide it.
            errors = FHIR_VALIDATORS[table](data | {"flag": None} if table == "lab_results" else data)
            if errors:
                skipped.append({"resourceType": resource_type or "Unknown", "id": resource.get("id"), "reason": "; ".join(errors)})
                continue
            services.create_item(table, person_id, data, db_path=db_path, connection=connection)
            imported[table] += 1

        return {"imported": imported, "skipped": skipped}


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
        "status": _medication_status_to_fhir(medication.get("status"), version),
        "subject": _patient_ref(int(medication["person_id"])),
        "effectivePeriod": _period(medication.get("start_date"), medication.get("end_date")),
        "dosage": [{"text": " ".join(part for part in [medication.get("dose"), medication.get("frequency")] if part)}],
        "note": _note(medication.get("notes")),
        "extension": extensions,
    }
    if version == "R5":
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
    # "<0.01" with 0.01 beside it is not the quantity 0.01. Where the two differ, the written result is the source's.
    if number is not None and (not written or parse_plain_decimal(written) == number):
        resource["valueQuantity"] = _quantity(lab["numeric_value"], lab.get("unit"))
    elif lab.get("result_value"):
        resource["valueString"] = str(lab["result_value"])
        # A written result has no place for these, so they travel beside it as this app's own.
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
    return "unknown"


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


def _medication_status_to_fhir(value: str | None, version: str) -> str:
    normalized = (value or "Active").strip().lower()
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
    if normalized == "recorded" and effective_period and effective_period.get("end"):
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


def _resources_from_payload(payload: dict) -> list[dict]:
    if payload.get("resourceType") == "Bundle":
        resources = []
        for entry in payload.get("entry", []):
            if not entry.get("resource"):
                continue
            resource = dict(entry["resource"])
            if entry.get("fullUrl"):
                resource["_fullUrl"] = entry["fullUrl"]
            resources.append(resource)
        return resources
    if payload.get("resourceType"):
        return [payload]
    raise ValueError("FHIR import must be a Bundle or a single FHIR resource.")


def _reference_keys(patient: dict) -> set[str]:
    """Every way another resource can point at this patient."""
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
    """The patients in a bundle, each as its entries in order: one may be listed twice, or in several versions."""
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
        return False  # two servers can both have a patient 1
    is_one_name = bool(one.get("name")) and one["name"] == other.get("name") and one.get("birthDate") == other.get("birthDate")
    return is_one_name or bool(here and here == there and one.get("id"))


def _resolve_patient_id(resource: dict, patient_map: dict[str, int | None], only_person_id: int | None, others: set[str]) -> int | None:
    """Whose record this is, or None. A bundle about one patient need not say so in each resource, but a
    resource that does name someone belongs to that person or to nobody here."""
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
    """An appointment also lists the doctor and the room, by a reference or only by name."""
    if actor.get("type"):
        return actor["type"] == "Patient"
    reference = actor.get("reference")
    if not reference:
        return bool(actor.get("identifier"))
    kind = re.search(r"(?:^|/)([A-Z][A-Za-z]+)/[^/]+(?:/_history/[^/]+)?$", reference)
    return reference not in others and (kind is None or kind[1] == "Patient")


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _person_from_patient(resource: dict) -> dict:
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
        # A supplied profile note wins over the generic literal: the Dashboard renders this string
        # directly in its callout, so "Imported from FHIR." is what an imported profile would
        # otherwise say where every other profile shows a real summary. Falls back to the literal
        # when the bundle carries no note, which is every bundle written before this extension.
        "notes": _extension_value(resource, PROFILE_NOTES_EXTENSION_URL) or "Imported from FHIR.",
    }


def _local_record_from_resource(resource: dict) -> tuple[str | None, dict]:
    resource_type = resource.get("resourceType")
    if resource_type == "AllergyIntolerance":
        return "allergies", _allergy_from_resource(resource)
    if resource_type == "MedicationStatement":
        return "medications", _medication_from_resource(resource)
    if resource_type == "Observation":
        return _observation_from_resource(resource)
    if resource_type == "Appointment":
        return "appointments", _appointment_from_resource(resource)
    if resource_type == "Task":
        return "reminders", _task_from_resource(resource)
    if resource_type == "Condition":
        return "conditions", _condition_from_resource(resource)
    return None, {}


# FHIR verification statuses this app cannot honestly represent. Applied to Condition and to
# AllergyIntolerance, which carries the identical value set and reaches the same Emergency Snapshot:
# a refuted penicillin allergy asserted as real makes a clinician withhold a first-line drug.
#
# Two groups, refused for related reasons. `refuted` (a clinician considered it and ruled it out)
# and `entered-in-error` (the source retracted the record) are **negations**: importing one inverts
# the source's meaning into an assertion of illness. `unconfirmed`, `provisional` and `differential`
# are **not yet established**: the source is explicitly withholding the claim, and with no status
# column to carry that qualification, storing them in a list titled "Tracked Conditions" -- which
# feeds the Emergency Snapshot -- states more than the bundle does.
#
# `confirmed`, and an absent status, are accepted. Absent is the common case: real bundles routinely
# omit it, this repository's own demo bundle included.
UNIMPORTABLE_CONDITION_STATUSES = {
    "refuted": "the source states this condition was ruled out",
    "entered-in-error": "the source has retracted this record",
    "unconfirmed": "the source has not confirmed this condition",
    "provisional": "the source records this condition as provisional only",
    "differential": "the source lists this condition as a differential, not a finding",
}


def _refused_reason(resource: dict) -> str | None:
    """Why this resource must not be imported at all, or None if it may proceed.

    Distinct from validation, which asks whether a record is well formed. This asks whether the
    source is asserting the thing exists.

    The Condition converter drops `clinicalStatus` and `verificationStatus` because the schema has no
    column for them, and for `active` versus `resolved` that is right -- dropping a field you cannot
    represent is not an overclaim. It inverts for `refuted` and `entered-in-error`: those are not
    statuses of a real condition, they are the source stating the condition is not real. A Condition
    coded `refuted` for "Cancer" was imported as a tracked condition and then listed in the
    **Emergency Snapshot** -- the app asserting a diagnosis the source explicitly ruled out.

    Skipping is reported in the visible `skipped` list, so an omission is something the user can see
    rather than a silent difference between the bundle and what landed.
    """

    kind = resource.get("resourceType")
    if kind not in {"Condition", "AllergyIntolerance"}:
        return None
    status = resource.get("verificationStatus", {})
    # `text` as well as `coding[]`: a text-only CodeableConcept is not exotic -- this module's own
    # `_codeable_text` emits one whenever no coding is supplied -- and checking codings alone let
    # `{"text": "refuted"}` walk straight past the whole set.
    candidates = [coding.get("code") for coding in status.get("coding", [])] + [status.get("text")]
    for candidate in candidates:
        code = str(candidate or "").strip().lower()
        if code in UNIMPORTABLE_CONDITION_STATUSES:
            return f"{kind} verificationStatus is '{code}': {UNIMPORTABLE_CONDITION_STATUSES[code]}."
    return None


def _discarded_code(value: dict | None) -> str | None:
    """The terminology code `_human_label` refused, as a note, or None if there was nothing to drop.

    A bare code is a bad medical *name* and still real information: SNOMED 7980 is Penicillin G, and
    turning that into "Unknown allergen" in an Emergency Snapshot loses the drug to avoid entirely,
    which is worse than showing an ugly decodable code. The name gets the honest placeholder and the
    code travels in the note, so nothing the bundle carried is silently dropped.
    """

    if not value or _human_label(value):
        return None
    for coding in value.get("coding", []):
        if coding.get("code"):
            system = coding.get("system") or "unknown system"
            return f"Imported with no readable name; source code {coding['code']} ({system})."
    return None


def _append_note(existing: str | None, extra: str | None) -> str | None:
    """Join an imported note with provenance, keeping whichever of the two exists."""

    parts = [part for part in (existing, extra) if part]
    return " ".join(parts) if parts else None


def _human_label(value: dict | None) -> str | None:
    """A label a person would recognise, or None -- never a bare terminology code.

    `text` and `coding[].display` are written for humans; `coding[].code` is an identifier.
    `_text_from_codeable` falls back to the code, which is right for routing decisions and wrong
    everywhere a value becomes a medical string a person reads: a tracked condition named
    "44054006", an allergen named "227493005", a medication named "1049502". All three reach the
    provider summary or the Emergency Snapshot. Returning None lets each caller fall back to its own
    honest placeholder, or lets validation reject the row into the visible skip list.
    """

    if not value:
        return None
    if value.get("text"):
        return value["text"]
    for coding in value.get("coding", []):
        if coding.get("display"):
            return coding["display"]
    return None


def _condition_from_resource(resource: dict) -> dict:
    """Map a FHIR Condition onto the local `conditions` columns.

    Inputs a Condition resource; outputs a dict for the `conditions` table. Import only --
    `export_bundle` deliberately emits no Condition, and the asymmetry is the point:

    A FHIR Condition expects `clinicalStatus` (active/resolved) and `verificationStatus`
    (confirmed). This schema stores neither, so emitting one would write an unfounded clinical claim
    into a file other software ingests as fact. Importing is the mirror image: the Bundle supplies a
    status and we simply do not store it, because there is no column for it. Dropping a field you
    cannot represent is not an overclaim; inventing one is.

    Two deliberate departures from the sibling converters:

    - No fallback name. `_allergy_from_resource` falls back to "Unknown allergen" because a nameless
      allergy row is a harmless placeholder. A row named "Unknown condition" would appear in the
      tracked-condition list *and* the Emergency Snapshot, asserting someone has a condition nobody
      can name. Leaving it blank lets `validate_condition` reject it into the visible skip list.
    - `source` is taken only on an exact `models.CONDITION_SOURCES` match. An unrecognised recorder
      leaves it blank rather than inventing a vocabulary value the rest of the app would then treat
      as a real provider category.
    """

    source = None
    for reference in (resource.get("recorder"), resource.get("asserter")):
        display = (reference or {}).get("display")
        if display in CONDITION_SOURCES:
            source = display
            break
    return {
        # Deliberately NOT `_text_from_codeable`, which falls back to `coding[].code`. That fallback
        # is right for a lab test but wrong here: a machine-generated EHR export routinely codes a
        # Condition as SNOMED `44054006` with no text and no display, and the shared helper turned
        # that into a tracked condition literally named "44054006" -- shown in the condition list and
        # in the Emergency Snapshot, and matching no entry in CONDITION_RECORD_MAPPINGS. That is the
        # same failure the "no fallback name" rule below exists to prevent, arriving by another door.
        # A blank name lets `validate_condition` reject it into the visible skip list instead.
        "condition_name": _human_label(resource.get("code")),
        "source": source,
        "noted_date": _date_part(resource.get("recordedDate") or resource.get("onsetDateTime")),
        "notes": _notes_text(resource.get("note")),
    }


def _allergy_from_resource(resource: dict) -> dict:
    reaction = resource.get("reaction", [{}])[0] if resource.get("reaction") else {}
    manifestation = reaction.get("manifestation", [{}])[0] if reaction.get("manifestation") else {}
    reaction_text = reaction.get("description") or _text_from_codeable_reference(manifestation)
    return {
        "allergen": _human_label(resource.get("code")) or "Unknown allergen",
        "reaction": reaction_text,
        "severity": (reaction.get("severity") or "").title() or None,
        "notes": _append_note(_notes_text(resource.get("note")), _discarded_code(resource.get("code"))),
    }


def _medication_from_resource(resource: dict) -> dict:
    effective = resource.get("effectivePeriod") or {}
    medication = resource.get("medicationCodeableConcept") or resource.get("medication", {}).get("concept")
    reason = None
    if resource.get("reasonCode"):
        reason = _human_label(resource["reasonCode"][0])
    elif resource.get("reason"):
        reason = _text_from_codeable_reference(resource["reason"][0])
    dosage = resource.get("dosage", [{}])[0].get("text") if resource.get("dosage") else None
    dose = _extension_value(resource, DOSE_EXTENSION_URL) or dosage
    frequency = _extension_value(resource, FREQUENCY_EXTENSION_URL)
    return {
        "name": _human_label(medication) or "Unknown medication",
        "dose": dose,
        "frequency": frequency,
        "start_date": effective.get("start"),
        "end_date": effective.get("end"),
        "status": _medication_status_from_fhir(resource.get("status"), effective),
        "reason": reason,
        "notes": _append_note(_notes_text(resource.get("note")), _discarded_code(medication)),
    }


def _observation_from_resource(resource: dict) -> tuple[str, dict]:
    category = " ".join(_text_from_codeable(item) or "" for item in resource.get("category", []))
    category_lower = category.lower()
    if "laboratory" in category_lower or "lab" in resource.get("id", "").lower():
        return "lab_results", _lab_from_observation(resource)
    if "wearable" in category_lower or "wearable" in resource.get("id", "").lower():
        return "wearable_records", _wearable_from_observation(resource)
    return "health_entries", _health_entry_from_observation(resource)


# The codes hospitals send, by their definitions in HL7's ObservationInterpretation list.
_FLAG_CODES = {"N": "Normal", "H": "High", "HU": "High", "L": "Low", "LU": "Low", "A": "Abnormal", "AA": "Critical", "HH": "Critical", "LL": "Critical"}


def _flag_from_fhir(concept: dict) -> str | None:
    """The code decides, because its label varies: HH can read "Critical high"."""
    codes = [coding.get("code") for coding in concept.get("coding") or []]
    text = _text_from_codeable(concept)
    return next((_FLAG_CODES[code] for code in codes if code in _FLAG_CODES), _FLAG_CODES.get(text or "", text))


def _lab_from_observation(resource: dict) -> dict:
    quantity = resource.get("valueQuantity") or {}
    reference = resource.get("referenceRange", [{}])[0] if resource.get("referenceRange") else {}
    low = reference.get("low", {}).get("value")
    high = reference.get("high", {}).get("value")
    return {
        "test_name": _text_from_codeable(resource.get("code")) or "Unknown test",
        "result_value": resource.get("valueString") or (str(quantity.get("value")) if quantity.get("value") is not None else None),
        "numeric_value": normalize_optional_number(quantity["value"]) if quantity.get("value") is not None else _extension_value(resource, LAB_NUMBER_EXTENSION_URL),
        "unit": quantity.get("unit") or _extension_value(resource, LAB_UNIT_EXTENSION_URL),
        "reference_low": normalize_optional_number(low) if low is not None else None,
        "reference_high": normalize_optional_number(high) if high is not None else None,
        # No `interpretation` means no source flag, so the field stays empty. It used to fall back
        # to "Unknown", which is a real member of `models.LAB_FLAGS` -- a value a source can
        # actually record -- so a round trip through FHIR silently converted "nobody flagged this"
        # into "the source flagged this Unknown", and the charts then drew it as a recorded flag.
        "flag": _flag_from_fhir(resource["interpretation"][0]) if resource.get("interpretation") else None,
        "lab_date": _date_part(resource.get("effectiveDateTime")),
        "notes": _notes_text(resource.get("note")),
    }


def _wearable_from_observation(resource: dict) -> dict:
    quantity = resource.get("valueQuantity") or {}
    return {
        "metric_type": _text_from_codeable(resource.get("code")) or "Other",
        "value": quantity.get("value"),
        "unit": quantity.get("unit"),
        "timestamp": _date_part(resource.get("effectiveDateTime")),
        "source": resource.get("device", {}).get("display"),
    }


def _health_entry_from_observation(resource: dict) -> dict:
    severity = None
    for component in resource.get("component", []):
        if "severity" in (_text_from_codeable(component.get("code")) or "").lower():
            severity = component.get("valueInteger")
    categories = [_text_from_codeable(item) for item in resource.get("category", [])]
    # Case-insensitive: the standard FHIR category coding is lowercase `survey` with no display, so
    # `_text_from_codeable` yields "survey" and a title-cased comparison let a raw category code land
    # in the user-facing body_system column.
    body_system = next((item for item in categories if item and item.strip().lower() != "survey"), None)
    return {
        "entry_date": _date_part(resource.get("effectiveDateTime")),
        "title": _human_label(resource.get("code")) or "FHIR observation",
        "body_system": body_system,
        "body_part": _text_from_codeable(resource.get("bodySite")),
        "severity": severity,
        "note": _append_note(
            resource.get("valueString") or _notes_text(resource.get("note")),
            _discarded_code(resource.get("code")),
        ),
    }


def _appointment_from_resource(resource: dict) -> dict:
    requested_period = resource.get("requestedPeriod", [{}])[0] if resource.get("requestedPeriod") else {}
    provider = None
    for participant in resource.get("participant", []):
        actor = participant.get("actor", {})
        if not actor.get("reference", "").startswith("Patient/") and actor.get("display"):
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
