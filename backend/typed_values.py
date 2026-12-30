"""Fit source values into typed columns without losing any of them.

Shared by every write and by the migration of older files, so both keep the same promise: a value
either survives a round trip through its column unchanged, or is set aside exactly as written.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Collection, Mapping
from datetime import date, datetime
from math import isfinite

DATE, TIMESTAMP, NUMBER = "date", "timestamp", "number"
_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
Rule = str | tuple  # one of the three kinds above, or the tuple of values the column accepts


def _number(value: object) -> float:
    """``value`` as a finite number, if that is plainly what its source wrote.

    float() also reads b"1", "1_000", "５.６" and "0" in other scripts, none of which would be stored as written.
    """
    if isinstance(value, str) and not _NUMBER.fullmatch(value.strip(" \t\r\n")):
        raise ValueError("not a plain number")
    if isinstance(value, (bool, bytes)) or not isfinite(number := float(value)):
        raise ValueError("not a number")
    return number


def _parse(value: object, rule: Rule) -> object:
    """Return ``value`` as the column stores it, or raise ValueError when it does not fit."""
    if isinstance(rule, tuple):
        if isinstance(rule[0], int) and not isinstance(value, bool):
            number = _number(value)
            value = int(number) if number.is_integer() else value
        if isinstance(value, bool) or value not in rule:
            raise ValueError("not an accepted value")
        return value
    if rule == NUMBER:
        return _number(value)
    if rule == DATE:
        parsed = date.fromisoformat(str(value))
    else:
        parsed = datetime.fromisoformat(str(value))
    # "20260131" and "2026-01-31T08:00:00+05:00" parse, but would come back as something else.
    if parsed.isoformat() != str(value) or getattr(parsed, "tzinfo", None) or getattr(parsed, "microsecond", 0):
        raise ValueError("would not be stored as written")
    return parsed


def _is_blank(value: object) -> bool:
    return value is None or value != value or str(value).strip() == ""  # NaN is not equal to itself


def split(values: Mapping[str, object], rules: Mapping[str, Rule], keep_blank: Collection[str] = ()) -> tuple[dict, dict]:
    """Return ``(stored, set_aside)``; a column whose value is set aside is stored as None.

    ``keep_blank`` names required columns whose blank text is also set aside. Old files and backups
    contain such records, and they must load; a new record must not leave a required value blank.
    """
    stored, set_aside = {}, {}
    for column, value in values.items():
        rule = rules.get(column)
        if rule is None:
            stored[column] = value
            continue
        if _is_blank(value):
            stored[column] = None
            if column in keep_blank and value is not None:
                set_aside[column] = value
            continue
        try:
            stored[column] = _parse(value, rule)
        except (TypeError, ValueError, OverflowError):
            stored[column] = None
            set_aside[column] = value
    return stored, set_aside


def _encode(value: object) -> dict:
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    raise TypeError(f"Cannot keep a {type(value).__name__}")


def _decode(value: dict) -> object:
    return base64.b64decode(value["base64"]) if value.keys() == {"base64"} else value


def pack(set_aside: Mapping[str, object]) -> str | None:
    return json.dumps(set_aside, ensure_ascii=False, sort_keys=True, default=_encode) if set_aside else None


def unpack(text: str | None) -> dict:
    return json.loads(text, object_hook=_decode) if text else {}


def readable(text: bytes) -> str:
    """Old files can hold text saved as Latin-1, which would otherwise stop everything around it from loading."""
    try:
        return text.decode("utf-8")
    except UnicodeDecodeError:
        return text.decode("latin-1")


def as_shown(row: Mapping[str, object], rules: Mapping[str, Rule]) -> dict:
    """``as_written``, but with nothing that breaks a page: bytes become text, and "20260428" a normal date."""
    values = {key: readable(value) if isinstance(value, bytes) else value for key, value in as_written(row).items()}
    for column, rule in rules.items():
        if rule == DATE and values.get(column) is not None:
            text = str(values[column])
            try:
                values[column] = date.fromisoformat(text.strip()).isoformat()
            except ValueError:
                values[column] = text
    return values


def as_written(row: Mapping[str, object]) -> dict:
    """A stored row the way its source wrote it: ISO text for dates, set-aside values in place."""
    values = {key: value.isoformat() if isinstance(value, date) else value for key, value in row.items() if key != "unreadable_values"}
    return values | unpack(row.get("unreadable_values"))
