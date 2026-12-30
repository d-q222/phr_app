"""The database schema. These declarations are the only place it is defined.

Columns hold real types. A source value a column cannot hold ("sometime last year" in a date) is
never coerced or dropped: ``db.py`` keeps it verbatim in ``unreadable_values`` on the same row and
puts it back on every read, so no health record disappears because one field was written oddly.

Portable types only (ADR-0003): the suite runs on SQLite and PostgreSQL.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, Text
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from models import APPOINTMENT_STATUSES, LAB_FLAGS, MEDICATION_STATUSES, REMINDER_STATUSES

# Stored as "2026-01-31T08:00:00", the format every existing file already uses.
Timestamp = DateTime().with_variant(
    sqlite.DATETIME(storage_format="%(year)04d-%(month)02d-%(day)02dT%(hour)02d:%(minute)02d:%(second)02d"), "sqlite"
)
Measurement = Numeric(asdecimal=False).with_variant(sqlite.REAL(), "sqlite")


class Base(DeclarativeBase):
    type_annotation_map = {str: Text, date: Date, datetime: Timestamp, float: Measurement}


def _one_of(column: str, choices: list[str]) -> CheckConstraint:
    allowed = ", ".join("'" + choice.replace("'", "''") + "'" for choice in choices)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_known")


def _present(*columns: str) -> list[CheckConstraint]:
    """Required, but allowed to be unreadable: the source value is then in ``unreadable_values``."""
    return [CheckConstraint(f"{column} IS NOT NULL OR unreadable_values IS NOT NULL", name=f"{column}_present") for column in columns]


class Record:
    """What every table carries."""

    id: Mapped[int] = mapped_column(primary_key=True, sort_order=-2)
    unreadable_values: Mapped[str | None] = mapped_column(sort_order=200)


class Dated:
    created_at: Mapped[datetime | None] = mapped_column(sort_order=100)
    updated_at: Mapped[datetime | None] = mapped_column(sort_order=101)


class Owned(Record):
    """A record that belongs to one profile and is deleted with it."""

    @declared_attr
    def person_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("people.id", ondelete="CASCADE"), sort_order=-1)


def _table(name: str, *constraints: CheckConstraint, dated: bool = True) -> tuple:
    required = _present("created_at", "updated_at") if dated else _present("created_at")
    renamed = [CheckConstraint(item.sqltext, name=f"{name}_{item.name}") for item in (*constraints, *required)]
    return (*renamed, {"sqlite_autoincrement": True})  # a deleted record's id is never handed out again


class Person(Record, Dated, Base):
    __tablename__ = "people"
    __table_args__ = _table("people", CheckConstraint("profile_password_enabled IN (0, 1)", name="password_flag"))
    name: Mapped[str] = mapped_column(index=True)
    date_of_birth: Mapped[date | None]
    sex: Mapped[str | None]
    relationship: Mapped[str | None]
    emergency_contact: Mapped[str | None]
    notes: Mapped[str | None]
    profile_password_enabled: Mapped[int | None] = mapped_column(server_default="0", info={"choices": (0, 1)})
    profile_password_hash: Mapped[str | None]
    profile_password_hint: Mapped[str | None]


class Allergy(Owned, Dated, Base):
    __tablename__ = "allergies"
    __table_args__ = _table("allergies")
    allergen: Mapped[str]
    reaction: Mapped[str | None]
    severity: Mapped[str | None]  # words from the source; not the 1-10 scale of HealthEntry.severity
    notes: Mapped[str | None]


class Medication(Owned, Dated, Base):
    __tablename__ = "medications"
    __table_args__ = _table("medications", _one_of("status", MEDICATION_STATUSES))
    name: Mapped[str]
    dose: Mapped[str | None]
    frequency: Mapped[str | None]
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]
    status: Mapped[str | None] = mapped_column(server_default="Active", info={"choices": MEDICATION_STATUSES})
    reason: Mapped[str | None]
    notes: Mapped[str | None]


class LabResult(Owned, Dated, Base):
    __tablename__ = "lab_results"
    __table_args__ = _table("lab_results", _one_of("flag", LAB_FLAGS), *_present("lab_date"))
    test_name: Mapped[str]
    result_value: Mapped[str | None]  # exactly as the source wrote it, "<0.01" included
    numeric_value: Mapped[float | None]
    unit: Mapped[str | None]
    reference_low: Mapped[float | None]
    reference_high: Mapped[float | None]
    flag: Mapped[str | None] = mapped_column(info={"choices": LAB_FLAGS})
    lab_date: Mapped[date | None]
    notes: Mapped[str | None]


class HealthEntry(Owned, Dated, Base):
    __tablename__ = "health_entries"
    __table_args__ = _table(
        "health_entries", CheckConstraint("severity BETWEEN 1 AND 10", name="severity_scale"), *_present("entry_date")
    )
    entry_date: Mapped[date | None]
    title: Mapped[str]
    body_system: Mapped[str | None]
    body_part: Mapped[str | None]
    severity: Mapped[int | None] = mapped_column(info={"choices": list(range(1, 11))})
    note: Mapped[str | None]


class Appointment(Owned, Dated, Base):
    __tablename__ = "appointments"
    __table_args__ = _table("appointments", _one_of("status", APPOINTMENT_STATUSES), *_present("appointment_date"))
    appointment_date: Mapped[date | None]
    title: Mapped[str]
    provider: Mapped[str | None]
    location: Mapped[str | None]
    status: Mapped[str | None] = mapped_column(info={"choices": APPOINTMENT_STATUSES})
    notes: Mapped[str | None]


class Reminder(Owned, Dated, Base):
    __tablename__ = "reminders"
    __table_args__ = _table("reminders", _one_of("status", REMINDER_STATUSES), *_present("due_date"))
    reminder_type: Mapped[str]
    title: Mapped[str]
    due_date: Mapped[date | None]
    status: Mapped[str | None] = mapped_column(server_default="Upcoming", info={"choices": REMINDER_STATUSES})
    notes: Mapped[str | None]


class WearableRecord(Owned, Base):
    __tablename__ = "wearable_records"
    __table_args__ = _table("wearable_records", *_present("value"), dated=False)
    metric_type: Mapped[str]  # open vocabulary: devices report metrics this app has no name for
    value: Mapped[float | None]
    unit: Mapped[str | None]
    timestamp: Mapped[str]  # source text: its UTC offset says when the reading happened
    source: Mapped[str | None]
    created_at: Mapped[datetime | None] = mapped_column(sort_order=100)


class Condition(Owned, Dated, Base):
    __tablename__ = "conditions"
    __table_args__ = _table("conditions")
    condition_name: Mapped[str]
    source: Mapped[str | None]
    noted_date: Mapped[date | None]
    notes: Mapped[str | None]


Index("idx_allergies_person_allergen", Allergy.person_id, Allergy.allergen)
Index("idx_medications_person_status_name", Medication.person_id, Medication.status, Medication.name)
Index("idx_lab_results_person_date", LabResult.person_id, LabResult.lab_date)
Index("idx_lab_results_person_test", LabResult.person_id, LabResult.test_name)
Index("idx_health_entries_person_date", HealthEntry.person_id, HealthEntry.entry_date)
Index("idx_appointments_person_date", Appointment.person_id, Appointment.appointment_date)
Index("idx_reminders_person_due_status", Reminder.person_id, Reminder.due_date, Reminder.status)
Index("idx_wearable_records_person_timestamp", WearableRecord.person_id, WearableRecord.timestamp)
Index("idx_wearable_records_person_metric", WearableRecord.person_id, WearableRecord.metric_type)
Index("idx_conditions_person_name", Condition.person_id, Condition.condition_name)

# Parents before children: imports insert in this order.
MODELS = [Person, Allergy, Medication, LabResult, HealthEntry, Appointment, Reminder, WearableRecord, Condition]
