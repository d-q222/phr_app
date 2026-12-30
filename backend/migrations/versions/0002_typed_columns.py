"""Typed columns, checked vocabularies, and records deleted with their profile.

Values a typed column cannot hold move, unchanged, to ``unreadable_values`` on the same row. The
schema and rules below are frozen copies: a migration must not change when the models later do.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

from backend.typed_values import DATE, NUMBER, TIMESTAMP, pack, split

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

MEDICATION_STATUSES = ("Active", "Paused", "Completed", "Stopped", "Unknown")
LAB_FLAGS = ("Normal", "High", "Low", "Abnormal", "Critical", "Unknown")
APPOINTMENT_STATUSES = ("Scheduled", "Completed", "Canceled", "Missed", "Needs Follow-Up")
REMINDER_STATUSES = ("Upcoming", "Completed", "Dismissed", "Overdue")
STAMPS = {"created_at": TIMESTAMP, "updated_at": TIMESTAMP}
RULES = {
    "people": STAMPS | {"date_of_birth": DATE, "profile_password_enabled": (0, 1)},
    "allergies": STAMPS,
    "medications": STAMPS | {"start_date": DATE, "end_date": DATE, "status": MEDICATION_STATUSES},
    "lab_results": STAMPS
    | {"numeric_value": NUMBER, "reference_low": NUMBER, "reference_high": NUMBER, "flag": LAB_FLAGS, "lab_date": DATE},
    "health_entries": STAMPS | {"entry_date": DATE, "severity": tuple(range(1, 11))},
    "appointments": STAMPS | {"appointment_date": DATE, "status": APPOINTMENT_STATUSES},
    "reminders": STAMPS | {"due_date": DATE, "status": REMINDER_STATUSES},
    "wearable_records": {"value": NUMBER, "created_at": TIMESTAMP},
    "conditions": STAMPS | {"noted_date": DATE},
}
REQUIRED = {
    "created_at", "updated_at", "lab_date", "entry_date", "appointment_date", "due_date", "value", "profile_password_enabled",
}  # fmt: skip

SCHEMA = """
CREATE TABLE people (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    date_of_birth DATE,
    sex TEXT,
    relationship TEXT,
    emergency_contact TEXT,
    notes TEXT,
    profile_password_enabled INTEGER DEFAULT '0',
    profile_password_hash TEXT,
    profile_password_hint TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT people_password_flag CHECK (profile_password_enabled IN (0, 1)),
    CONSTRAINT people_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT people_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL)
);

CREATE TABLE allergies (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    allergen TEXT NOT NULL,
    reaction TEXT,
    severity TEXT,
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT allergies_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT allergies_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE medications (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    dose TEXT,
    frequency TEXT,
    start_date DATE,
    end_date DATE,
    status TEXT DEFAULT 'Active',
    reason TEXT,
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT medications_status_known CHECK (status IN ('Active', 'Paused', 'Completed', 'Stopped', 'Unknown')),
    CONSTRAINT medications_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT medications_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE lab_results (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    test_name TEXT NOT NULL,
    result_value TEXT,
    numeric_value REAL,
    unit TEXT,
    reference_low REAL,
    reference_high REAL,
    flag TEXT,
    lab_date DATE,
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT lab_results_flag_known CHECK (flag IN ('Normal', 'High', 'Low', 'Abnormal', 'Critical', 'Unknown')),
    CONSTRAINT lab_results_lab_date_present CHECK (lab_date IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT lab_results_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT lab_results_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE health_entries (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    entry_date DATE,
    title TEXT NOT NULL,
    body_system TEXT,
    body_part TEXT,
    severity INTEGER,
    note TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT health_entries_severity_scale CHECK (severity BETWEEN 1 AND 10),
    CONSTRAINT health_entries_entry_date_present CHECK (entry_date IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT health_entries_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT health_entries_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE appointments (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    appointment_date DATE,
    title TEXT NOT NULL,
    provider TEXT,
    location TEXT,
    status TEXT,
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT appointments_status_known CHECK (status IN ('Scheduled', 'Completed', 'Canceled', 'Missed', 'Needs Follow-Up')),
    CONSTRAINT appointments_appointment_date_present CHECK (appointment_date IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT appointments_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT appointments_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE reminders (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    reminder_type TEXT NOT NULL,
    title TEXT NOT NULL,
    due_date DATE,
    status TEXT DEFAULT 'Upcoming',
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT reminders_status_known CHECK (status IN ('Upcoming', 'Completed', 'Dismissed', 'Overdue')),
    CONSTRAINT reminders_due_date_present CHECK (due_date IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT reminders_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT reminders_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE wearable_records (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    metric_type TEXT NOT NULL,
    value REAL,
    unit TEXT,
    timestamp TEXT NOT NULL,
    source TEXT,
    created_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT wearable_records_value_present CHECK (value IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT wearable_records_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE TABLE conditions (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    condition_name TEXT NOT NULL,
    source TEXT,
    noted_date DATE,
    notes TEXT,
    created_at DATETIME,
    updated_at DATETIME,
    unreadable_values TEXT,
    CONSTRAINT conditions_created_at_present CHECK (created_at IS NOT NULL OR unreadable_values IS NOT NULL),
    CONSTRAINT conditions_updated_at_present CHECK (updated_at IS NOT NULL OR unreadable_values IS NOT NULL),
    FOREIGN KEY(person_id) REFERENCES people (id) ON DELETE CASCADE
);

CREATE INDEX ix_people_name ON people (name);

CREATE INDEX idx_allergies_person_allergen ON allergies (person_id, allergen);

CREATE INDEX idx_medications_person_status_name ON medications (person_id, status, name);

CREATE INDEX idx_lab_results_person_date ON lab_results (person_id, lab_date);

CREATE INDEX idx_lab_results_person_test ON lab_results (person_id, test_name);

CREATE INDEX idx_health_entries_person_date ON health_entries (person_id, entry_date);

CREATE INDEX idx_appointments_person_date ON appointments (person_id, appointment_date);

CREATE INDEX idx_reminders_person_due_status ON reminders (person_id, due_date, status);

CREATE INDEX idx_wearable_records_person_metric ON wearable_records (person_id, metric_type);

CREATE INDEX idx_wearable_records_person_timestamp ON wearable_records (person_id, timestamp);

CREATE INDEX idx_conditions_person_name ON conditions (person_id, condition_name)
"""


def _stored(value: object) -> object:
    return value.isoformat() if hasattr(value, "isoformat") else value


def upgrade() -> None:
    connection = op.get_bind()
    sequences = connection.execute(text("SELECT name, seq FROM sqlite_sequence")).all()
    saved = {table: [dict(row) for row in connection.execute(text(f"SELECT * FROM {table}")).mappings()] for table in RULES}
    for table in reversed(RULES):
        op.drop_table(table)
    for statement in SCHEMA.split(";\n"):
        if statement.strip():
            op.execute(statement)
    for table, rows in saved.items():
        known = {column[1] for column in connection.execute(text(f"PRAGMA table_info({table})"))}
        for row in rows:
            values, set_aside = split(row, RULES[table], REQUIRED)
            # A column this app never had goes along with the values its own columns cannot hold.
            set_aside |= {key: values.pop(key) for key in set(values) - known if values[key] is not None}
            values = {key: value for key, value in values.items() if key in known}
            values = {key: _stored(value) for key, value in values.items()} | {"unreadable_values": pack(set_aside)}
            columns = ", ".join(values)
            connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES (:{', :'.join(values)})"), values)
    # Keep counting from where the old file stopped, so a deleted record's id is never reused.
    connection.execute(text("DELETE FROM sqlite_sequence"))
    for name, seq in sequences:
        connection.execute(text("INSERT INTO sqlite_sequence (name, seq) VALUES (:name, :seq)"), {"name": name, "seq": seq})


def downgrade() -> None:
    raise NotImplementedError("Restore the backup written before the upgrade.")
