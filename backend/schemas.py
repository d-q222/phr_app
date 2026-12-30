from __future__ import annotations

from pydantic import BaseModel, Field


class PersonIn(BaseModel):
    name: str
    date_of_birth: str | None = None
    sex: str | None = None
    relationship: str | None = None
    emergency_contact: str | None = None
    notes: str | None = None


class PersonEdit(BaseModel):
    """Only the fields sent are changed."""

    name: str | None = None
    date_of_birth: str | None = None
    sex: str | None = None
    relationship: str | None = None
    emergency_contact: str | None = None
    notes: str | None = None


class PersonOut(BaseModel):
    """A profile. A locked one carries only what is needed to unlock it."""

    id: int
    name: str
    date_of_birth: str | None = None
    sex: str | None = None
    relationship: str | None = None
    emergency_contact: str | None = None
    notes: str | None = None
    has_password: bool = False
    locked: bool = False
    password_hint: str | None = None


class Password(BaseModel):
    password: str = Field(min_length=1, max_length=1000)


class NewPassword(Password):
    hint: str | None = Field(default=None, max_length=500)
