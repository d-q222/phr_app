"""Fit source values into typed columns without losing any of them.

Shared by every write and by the migration of older files, so both keep the same promise: a value
either survives a round trip through its column unchanged, or is set aside exactly as written.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime
from math import isfinite

DATE, TIMESTAMP, NUMBER = "date", "timestamp", "number"
Rule = str | tuple  # one of the three kinds above, or the tuple of values the column accepts


def _parse(value: object, rule: Rule) -> object:
    """Return ``value`` as the column stores it, or raise ValueError when it does not fit."""
    if isinstance(rule, tuple):
        if isinstance(rule[0], int) and not isinstance(value, bool):
            number = float(value)
            value = int(number) if number.is_integer() else value
        if isinstance(value, bool) or value not in rule:
            raise ValueError("not an accepted value")
        return value
    if rule == NUMBER:
        if isinstance(value, bool) or not isfinite(number := float(value)):
            raise ValueError("not a number")
        return number
    if rule == DATE:
        parsed = date.fromisoformat(str(value))
    else:
        parsed = datetime.fromisoformat(str(value))
    # "20260131" and "2026-01-31T08:00:00+05:00" parse, but would come back as something else.
    if parsed.isoformat() != str(value):
        raise ValueError("would not be stored as written")
    return parsed


def split(values: Mapping[str, object], rules: Mapping[str, Rule]) -> tuple[dict, dict]:
    """Return ``(stored, set_aside)``; a column whose value is set aside is stored as None."""
    stored, set_aside = {}, {}
    for column, value in values.items():
        rule = rules.get(column)
        if rule is None:
            stored[column] = value
            continue
        if value is None or str(value).strip() == "":
            stored[column] = None
            continue
        try:
            stored[column] = _parse(value, rule)
        except (TypeError, ValueError, OverflowError):
            stored[column] = None
            set_aside[column] = value
    return stored, set_aside


def pack(set_aside: Mapping[str, object]) -> str | None:
    return json.dumps(set_aside, ensure_ascii=False, sort_keys=True) if set_aside else None


def unpack(text: str | None) -> dict:
    return json.loads(text) if text else {}


def as_written(row: Mapping[str, object]) -> dict:
    """A stored row the way its source wrote it: ISO text for dates, set-aside values in place."""
    values = {key: value.isoformat() if isinstance(value, date) else value for key, value in row.items() if key != "unreadable_values"}
    return values | unpack(row.get("unreadable_values"))
