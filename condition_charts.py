"""Frames and chart specifications for the Tracked Conditions detail view.

Imports pandas and altair; **deliberately imports no Streamlit and touches no database**. That seam
is the point: a chart returned from here is an ``alt.Chart``, which is a declarative spec, so a test
can assert on ``chart.to_dict()`` instead of driving a browser. The app's existing
``st.line_chart`` call sites cannot be checked that way at all.

Retrieval stays in ``condition_services`` (AGENTS.md section 3) and rendering stays in
``condition_ui``; every function here takes rows it was handed and returns a frame or a spec.

Colour is a medical-safety surface, not decoration
--------------------------------------------------
Every colour below encodes a ``flag`` **that the source recorded and this app stored**. Nothing is
computed from a value at render time, and a record with no flag column -- wearables -- is drawn as a
hollow mark rather than being assigned a status it does not have.

The palette was validated rather than eyeballed, which mattered: an earlier six-hue attempt put
purple and blue 1.6 ΔE apart under deuteranopia, and a later four-hue attempt could not find a grey
that was both distinguishable from the teal and above 3:1 on the app's background. The resolution is
three well-separated hues carrying *severity*, with **direction carried by mark shape** and "not
flagged" carried by a hollow mark -- so identity never rests on colour alone, which is also what the
reserved-status-palette rule requires.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from math import isfinite

import altair as alt
import pandas as pd

# Pure formatting, no Streamlit and no database -- so the seam this module's docstring describes
# still holds, and a tooltip date reads the same as the same date in a record table.
from display_format import format_display_date

# Drawn from APP_CSS custom properties so charts sit in the same palette as the page around them.
ACCENT = "#16705c"
INK = "#17211d"
MUTED = "#5f6f68"
BORDER = "#d9e1dd"

# Validated all-pairs: worst normal-vision ΔE 16.8, worst CVD ΔE 9.0 (deutan), all above 3:1 on the
# app's #f6f8f7 surface. High, Low and Abnormal deliberately share the warning hue -- they are the
# same severity, and which direction a value went is already legible from where the point sits on
# the y axis. Duplicating a hue is safer than inventing a fourth that no longer separates.
FLAG_COLORS = {
    "Normal": "#12805f",
    "High": "#c47a00",
    "Low": "#c47a00",
    "Abnormal": "#c47a00",
    "Critical": "#c0261a",
    "Unknown": MUTED,
}
# The secondary encoding. Without it, High and Low would be indistinguishable to anyone reading the
# legend rather than the axis.
FLAG_SHAPES = {
    "Normal": "circle",
    "High": "triangle-up",
    "Low": "triangle-down",
    "Abnormal": "square",
    "Critical": "diamond",
    "Unknown": "cross",
}
FLAG_ORDER = list(FLAG_COLORS)
NOT_FLAGGED = "Not flagged"

# Lives beside the palette because it is what keeps that palette from reading as an assessment this
# app made. Every surface that renders a flag-coloured chart shows it; a third call site is what moved
# it out of `condition_ui` (AGENTS.md section 6.2, rule of three).
FLAG_CAPTION = (
    "Point colour and shape show the flag recorded by the source, not an assessment by this app. "
    "Records with no flag are drawn hollow."
)


def missing_numeric_value_caption(count: int) -> str:
    """Explain labs that carry a written result but no number, and name the field that fixes it.

    `trend_frame` charts `numeric_value`; a lab whose result was only typed into the free-text
    `result_value` box has nothing to plot. Saying so beats a series silently missing from the chart.
    """

    return (
        f"Not charted: {count} lab records have no Numeric Result. "
        "Add one where the source reported a number. Results such as 'Positive' or '<0.01' have no "
        "number to chart, and entering an estimate would record a precision the source did not give."
    )

# `row_id` is the database row's own id, carried purely as an ordering tie-breaker. Two readings can
# share a date, and `services.list_items` returns rows id-*descending*, so sorting on date alone let
# the newer row land first and inverted "first" and "most recent" -- with the flag and the sign of
# `change` inverted along with them. AGENTS.md section 9 requires an explicit tie-breaker; this is it.
TREND_COLUMNS = ["date", "value", "record", "unit", "flag", "table", "row_id"]
# `end_label` is what the tooltip shows, so a row with no recorded end date says so in words instead
# of displaying the clamped `end` as though the record contained that date.
MEDICATION_COLUMNS = ["name", "start", "end", "status", "open_ended", "end_label"]
FLAG_HISTORY_COLUMNS = ["record", "date", "flag"]
MONTHLY_COUNT_COLUMNS = ["month", "record_type", "count"]
RANGE_COLUMNS = ["period", "minimum", "maximum", "average"]
SEVERITY_COLUMNS = ["date", "title", "severity", "body_part", "note"]
FIRST_LATEST_COLUMNS = [
    "record",
    "unit",
    "first_date",
    "first_value",
    "first_flag",
    "latest_date",
    "latest_value",
    "latest_flag",
    "change",
    "results",
]
SPARKLINE_COLUMNS = ["condition", "record", "date", "value", "row_id"]

_NUMERIC_FIELDS = {
    "wearable_records": ("timestamp", "value", "metric_type", "unit", None),
    "lab_results": ("lab_date", "numeric_value", "test_name", "unit", "flag"),
}
_TABLE_LABELS = {
    "lab_results": "Lab results",
    "medications": "Medications",
    "wearable_records": "Wearable records",
    "health_entries": "Health entries",
}
DATE_FIELDS = {
    "lab_results": "lab_date",
    "medications": "start_date",
    "wearable_records": "timestamp",
    "health_entries": "entry_date",
}
# What to call a row of each table on an axis. Paired with DATE_FIELDS: a table needs both to appear
# on the flag strip at all.
NAME_FIELDS = {
    "lab_results": "test_name",
    "medications": "name",
    "wearable_records": "metric_type",
    "health_entries": "title",
}
# `lab_results` is the only table with a `flag` column (schema.sql), so it is the only source that
# can report one. Every other table's rows are NOT_FLAGGED by construction, never by inference.
FLAG_FIELDS = {"lab_results": "flag"}


def _empty(columns: list[str]) -> pd.DataFrame:
    """An empty frame that still carries its columns, so callers can filter without a key error."""

    return pd.DataFrame(columns=columns)


def _row_id(value: object) -> int:
    """A row's database id as a sortable int, 0 when it has none.

    Only a genuine integer id counts. ``bool`` is excluded because it is an ``int`` subclass, so
    ``True`` would become row 1; a float is rejected rather than truncated, because ``1.9`` and
    ``1.2`` both collapsing to 1 would silently reintroduce the tie this exists to break. Rows built
    by hand in tests carry no id, tie at 0, and fall back to the stable sort -- deterministic
    without pretending they have identities they do not.
    """

    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        # `int()` inside a guard, not after one: "--5" survives `lstrip("-").isdigit()` and then
        # raises, which would turn an ordering helper into a page crash.
        try:
            return int(value.strip())
        except ValueError:
            return 0
    return 0


# Stored dates are almost always ISO 8601, which `pd.Timestamp` parses to the same value as
# `pd.to_datetime` at a small fraction of the per-value cost.
_ISO_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?)?", re.ASCII
)


def to_timestamp(value: object, errors: str = "coerce") -> pd.Timestamp:
    """`pd.to_datetime` for one stored value, with a fast path for ISO 8601 text."""

    if isinstance(value, str) and _ISO_TIMESTAMP.fullmatch(value):
        try:
            return pd.Timestamp(value)
        except ValueError:
            pass  # an impossible date: let pandas apply `errors`
    return pd.to_datetime(value, errors=errors)


def _coerce_point(date_value: object, raw_value: object) -> tuple[pd.Timestamp, float] | None:
    """Parse one dated numeric reading, returning None for anything unusable.

    Booleans are rejected before ``float`` sees them: ``float(True)`` is 1.0, which would silently
    plot a checkbox as a measurement.

    Timestamps are reduced to their **local wall clock**, dropping any offset without shifting the
    clock. ``validate_wearable`` only requires a timestamp to be present, so ``2026-01-02T08:00:00Z``
    is storable, while a lab date is a bare ``2026-01-01``. Mixing the two gave a column of tz-aware
    and tz-naive values, and sorting it raised ``TypeError: Cannot compare tz-naive and tz-aware
    timestamps`` -- which took out the whole Tracked Conditions page for any condition mapping both a
    lab and a wearable, which is what Diabetes does.

    Converting to UTC would also have fixed the crash, and would have been wrong: ``2026-01-01`` at
    ``00:30+14:00`` becomes ``2025-12-31`` in UTC, so the page would show a reading on a different
    calendar day than the record states. A reading's date is the day the person recorded it.
    """

    if date_value in (None, "") or isinstance(raw_value, bool) or raw_value in (None, ""):
        return None
    try:
        value = float(raw_value)
        parsed = to_timestamp(date_value, errors="raise")
    except (TypeError, ValueError, OverflowError):
        return None
    if pd.isna(parsed) or not isfinite(value):
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.tz_localize(None)
    return parsed, value


def trend_frame(records_by_table: Mapping[str, Sequence[dict]]) -> pd.DataFrame:
    """Dated numeric readings across the mapped lab and wearable tables.

    Generalises what used to be ``condition_ui._numeric_series`` by carrying ``unit`` and ``flag``
    as well. Wearables have no flag column in the schema, so theirs is ``"Not flagged"`` -- an
    absence, never an assertion that a reading was normal.
    """

    rows = []
    for table, records in records_by_table.items():
        fields = _NUMERIC_FIELDS.get(table)
        if fields is None:
            continue
        date_column, value_column, name_column, unit_column, flag_column = fields
        for record in records:
            point = _coerce_point(record.get(date_column), record.get(value_column))
            if point is None:
                continue
            parsed, value = point
            flag = record.get(flag_column) if flag_column else None
            rows.append(
                {
                    "date": parsed,
                    "value": value,
                    "record": record.get(name_column),
                    "unit": record.get(unit_column) or "",
                    "flag": str(flag) if flag else NOT_FLAGGED,
                    "table": table,
                    "row_id": _row_id(record.get("id")),
                }
            )
    if not rows:
        return _empty(TREND_COLUMNS)
    # `table` before `row_id` because ids are only unique within a table, and one series name can
    # draw from two of them. Stable sort so rows that tie on all three keep their input order.
    return (
        pd.DataFrame(rows, columns=TREND_COLUMNS)
        .sort_values(["date", "table", "row_id"], kind="stable")
        .reset_index(drop=True)
    )


def medication_spans(rows: Sequence[dict], as_of: object) -> pd.DataFrame:
    """One dated span per medication row, for the timeline drawn beneath a trend.

    A row with no end date is clamped to ``as_of`` and marked ``open_ended`` so the chart can show
    it running to the edge rather than inventing a stop date it does not have. ``end_label`` carries
    that distinction into the tooltip: the clamped date is a drawing coordinate, not a fact about
    the record, and showing it under "Recorded through" stated a date the record does not contain.

    ``validate_medication`` accepts a blank end date at any status, so this fires for a medication
    recorded as Stopped or Completed as readily as for an active one. The status stays in the
    tooltip beside the label, which is what lets "Stopped" and "no end date recorded" be read
    together rather than the bar being taken for a confirmed span running to today.
    """

    spans = []
    end_stamp = pd.to_datetime(as_of, errors="coerce")
    for record in rows:
        start = pd.to_datetime(record.get("start_date"), errors="coerce")
        if pd.isna(start):
            continue
        end = pd.to_datetime(record.get("end_date"), errors="coerce")
        open_ended = bool(pd.isna(end))
        if open_ended:
            end = end_stamp
        if pd.isna(end) or end < start:
            end = start
        spans.append(
            {
                "name": record.get("name"),
                "start": start,
                "end": end,
                "status": record.get("status") or "Unknown",
                "open_ended": open_ended,
                "end_label": "No end date recorded" if open_ended else format_display_date(end.date().isoformat()),
            }
        )
    if not spans:
        return _empty(MEDICATION_COLUMNS)
    return (
        pd.DataFrame(spans, columns=MEDICATION_COLUMNS)
        .sort_values(["start", "name"], kind="stable")
        .reset_index(drop=True)
    )


def flag_history(records_by_table: Mapping[str, Sequence[dict]]) -> pd.DataFrame:
    """Every dated record as one mark, carrying the flag its source recorded.

    A row whose stored flag is NULL or blank becomes ``NOT_FLAGGED``, the same absence
    ``trend_frame`` records. It previously became ``"Unknown"`` -- which is a real member of
    ``models.LAB_FLAGS``, i.e. a flag a source can actually record -- so a lab nobody flagged was
    drawn identically to one a source explicitly flagged Unknown, under a caption promising "the
    flag the source recorded at the time". Absence is not a flag value.

    Spans every table rather than labs alone. Only ``lab_results`` has a ``flag`` column, so rows
    from the others arrive NOT_FLAGGED and draw hollow -- an absence, never an inferred status. They
    are included because a condition tracked mostly through wearables previously rendered a
    one-row strip that read as a broken chart rather than as "few flagged labs".
    """

    history = []
    for table, rows in records_by_table.items():
        date_column = DATE_FIELDS.get(table)
        name_column = NAME_FIELDS.get(table)
        if date_column is None or name_column is None:
            continue
        flag_column = FLAG_FIELDS.get(table)
        for record in rows:
            date_value = to_timestamp(record.get(date_column))
            if pd.isna(date_value):
                continue
            # The same wall-clock reduction `_coerce_point` applies, for the same reason: now that
            # this spans every dated table, a zoned wearable timestamp beside a bare lab date gives
            # `sort_values` below a column mixing tz-aware and tz-naive values, which raises and
            # takes out the Tracked Conditions page from this strip down.
            if date_value.tzinfo is not None:
                date_value = date_value.tz_localize(None)
            raw_flag = record.get(flag_column) if flag_column else None
            flag = str(raw_flag).strip() if raw_flag is not None else ""
            history.append(
                {
                    "record": record.get(name_column),
                    "date": date_value,
                    "flag": flag or NOT_FLAGGED,
                }
            )
    if not history:
        return _empty(FLAG_HISTORY_COLUMNS)
    return (
        pd.DataFrame(history, columns=FLAG_HISTORY_COLUMNS)
        .sort_values(["date", "record"], kind="stable")
        .reset_index(drop=True)
    )


def monthly_counts(records_by_table: Mapping[str, Sequence[dict]]) -> pd.DataFrame:
    """How many linked records exist per calendar month, split by record type.

    Describes how consistently something was measured. It says nothing about whether the cadence
    was appropriate.
    """

    counts: dict[tuple[pd.Timestamp, str], int] = {}
    for table, records in records_by_table.items():
        date_column = DATE_FIELDS.get(table)
        if date_column is None:
            continue
        label = _TABLE_LABELS.get(table, table)
        for record in records:
            parsed = to_timestamp(record.get(date_column))
            if pd.isna(parsed):
                continue
            key = (parsed.to_period("M").to_timestamp(), label)
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return _empty(MONTHLY_COUNT_COLUMNS)
    rows = [{"month": month, "record_type": label, "count": count} for (month, label), count in counts.items()]
    return pd.DataFrame(rows, columns=MONTHLY_COUNT_COLUMNS).sort_values(["month", "record_type"]).reset_index(drop=True)


# Finest to coarsest. A twice-weekly wearable has a real spread inside a single month; a quarterly
# lab does not, and bucketing it monthly produces a band collapsed onto its own mean -- a chart that
# looks like data but says nothing the plain trend did not. Widening the bucket until readings
# actually share one keeps the section meaningful for sparse series instead of empty.
RANGE_PERIODS = (("M", "month"), ("Q", "quarter"), ("Y", "year"))


def choose_range_period(frame: pd.DataFrame, record_name: str) -> tuple[str, str] | None:
    """Finest bucket in which this series has at least one period holding two or more readings."""

    if frame.empty:
        return None
    subset = frame[frame["record"] == record_name]
    if subset.empty:
        return None
    for code, label in RANGE_PERIODS:
        if subset.groupby(subset["date"].dt.to_period(code)).size().max() >= 2:
            return code, label
    return None


def series_with_a_visible_range(frame: pd.DataFrame) -> list[str]:
    """Series that have a spread to show at some bucket size, densest first."""

    if frame.empty:
        return []
    totals = frame["record"].value_counts()
    qualifying = [
        str(record)
        for record in frame["record"].dropna().unique()
        if choose_range_period(frame, record) is not None
    ]
    return sorted(qualifying, key=lambda record: (-int(totals.get(record, 0)), str(record)))


def value_ranges(frame: pd.DataFrame, record_name: str, period: str = "M") -> pd.DataFrame:
    """Lowest, highest and mean per period for one series.

    A dense line of several hundred readings hides its own spread; this is the view where a metric
    that swings between two values looks different from one that sits still.
    """

    if frame.empty:
        return _empty(RANGE_COLUMNS)
    subset = frame[frame["record"] == record_name]
    if subset.empty:
        return _empty(RANGE_COLUMNS)
    buckets = subset["date"].dt.to_period(period).dt.to_timestamp()
    grouped = subset.assign(period=buckets).groupby("period")["value"]
    ranges = grouped.agg(minimum="min", maximum="max", average="mean").reset_index()
    ranges["average"] = ranges["average"].round(2)
    return ranges[RANGE_COLUMNS].sort_values("period").reset_index(drop=True)


def severity_frame(rows: Sequence[dict]) -> pd.DataFrame:
    """Dated symptom entries carrying a 1-10 severity the person recorded themselves."""

    entries = []
    for record in rows:
        parsed = to_timestamp(record.get("entry_date"))
        severity = record.get("severity")
        if pd.isna(parsed) or severity in (None, ""):
            continue
        try:
            severity_value = int(severity)
        except (TypeError, ValueError):
            continue
        entries.append(
            {
                "date": parsed,
                "title": record.get("title"),
                "severity": severity_value,
                "body_part": record.get("body_part") or "",
                "note": record.get("note") or "",
            }
        )
    if not entries:
        return _empty(SEVERITY_COLUMNS)
    return pd.DataFrame(entries, columns=SEVERITY_COLUMNS).sort_values("date").reset_index(drop=True)


def first_latest(frame: pd.DataFrame) -> pd.DataFrame:
    """Earliest and most recent reading per series, with the arithmetic difference between them.

    ``change`` is subtraction over two stored numbers, which is why it is safe to show. It is not
    labelled better or worse anywhere, because the app has no basis for either word.

    Two guards on that subtraction:

    * Ordering uses the same ``(date, table, row_id)`` tie-breaker as ``trend_frame``. Sorting on
      date alone let two readings sharing a date resolve by sort accident, so first and latest --
      and with them both flags and the sign of ``change`` -- could swap between runs.
    * A series whose rows carry more than one unit gets no ``change`` at all. Subtracting 93 kg from
      232 lb is arithmetically true of the stored numbers and clinically meaningless, and labelling
      the result with only the latest row's unit hid that it had happened. A blank unit counts as
      its own value rather than being discarded: a bare ``232`` beside ``93 kg`` is exactly as
      incomparable as ``232 lb`` beside ``93 kg``, and dropping blanks let that pair through.
    """

    if frame.empty:
        return _empty(FIRST_LATEST_COLUMNS)
    summaries = []
    for record, group in frame.groupby("record", sort=True):
        ordered = group.sort_values(["date", "table", "row_id"], kind="stable")
        first, latest = ordered.iloc[0], ordered.iloc[-1]
        units = {"" if pd.isna(unit) else str(unit).strip() for unit in ordered["unit"]}
        comparable = len(units) <= 1
        summaries.append(
            {
                "record": record,
                "unit": latest["unit"] if comparable else "Mixed units",
                "first_date": first["date"],
                "first_value": first["value"],
                "first_flag": first["flag"],
                "latest_date": latest["date"],
                "latest_value": latest["value"],
                "latest_flag": latest["flag"],
                "change": round(float(latest["value"]) - float(first["value"]), 2) if comparable else None,
                "results": int(len(ordered)),
            }
        )
    return pd.DataFrame(summaries, columns=FIRST_LATEST_COLUMNS)


def sparkline_frame(series_by_condition: Mapping[str, Sequence[dict]]) -> pd.DataFrame:
    """Flatten pre-fetched primary series into one long frame for the faceted overview.

    Takes rows rather than fetching them: keeping this module free of database access is what lets
    every chart here be tested without a fixture. ``condition_services`` owns the query.
    """

    rows = []
    for condition, records in series_by_condition.items():
        for record in records:
            date_value = record.get("date")
            point = _coerce_point(date_value, record.get("value"))
            if point is None:
                continue
            parsed, value = point
            rows.append(
                {
                    "condition": condition,
                    "record": record.get("record"),
                    "date": parsed,
                    "value": value,
                    "row_id": _row_id(record.get("id")),
                }
            )
    if not rows:
        return _empty(SPARKLINE_COLUMNS)
    return (
        pd.DataFrame(rows, columns=SPARKLINE_COLUMNS)
        .sort_values(["condition", "date", "row_id"], kind="stable")
        .reset_index(drop=True)
    )


# --- chart specifications ------------------------------------------------------------------------


def present_flags(frame: pd.DataFrame) -> list[str]:
    """The flags actually present, in the canonical order.

    The legend lists only these. Showing all six regardless would put four entries with no marks
    beside them under most charts, which reads as missing data rather than as an unused vocabulary.
    Restricting the *domain* while keeping each flag's own colour means a flag never changes hue
    depending on which others happen to be on screen -- colour follows the flag, not its position.

    Returns an empty list when nothing is flagged, and callers then omit the flag scales entirely.
    Falling back to the whole vocabulary was the exact failure the paragraph above describes: a
    profile whose only mapped series is a wearable -- which has no flag column at all -- got a
    six-entry legend advertising Critical and Abnormal beside a plot with no flagged marks.
    """

    if frame.empty or "flag" not in frame:
        return []
    seen = set(frame["flag"].dropna())
    return [flag for flag in FLAG_ORDER if flag in seen]


def _flag_color(domain: Sequence[str]) -> alt.Color:
    """Colour by stored flag against an explicit domain.

    The domain is spelled out so an unexpected flag value falls outside the scale and renders in
    Vega's default rather than silently borrowing the hue of a flag it is not.
    """

    return alt.Color(
        "flag:N",
        title="Source flag",
        scale=alt.Scale(domain=list(domain), range=[FLAG_COLORS[flag] for flag in domain]),
        legend=alt.Legend(orient="bottom"),
    )


def _flag_shape(domain: Sequence[str]) -> alt.Shape:
    return alt.Shape(
        "flag:N",
        title="Source flag",
        scale=alt.Scale(domain=list(domain), range=[FLAG_SHAPES[flag] for flag in domain]),
        legend=alt.Legend(orient="bottom"),
    )


def _value_axis(frame: pd.DataFrame) -> alt.Y:
    units = [unit for unit in frame["unit"].dropna().unique() if unit]
    title = f"Value ({units[0]})" if len(units) == 1 else "Value"
    # Not zero-based: these are physiological measurements where zero is not a meaningful baseline,
    # and forcing it would flatten every real movement into a straight line.
    return alt.Y("value:Q", title=title, scale=alt.Scale(zero=False))


def units_in(frame: pd.DataFrame) -> list[str]:
    """The distinct units present, in a stable order. One trend chart is drawn per unit.

    Series are split by unit rather than plotted together because a single linear y scale spanning
    two of them destroys the smaller: LDL around 130 mg/dL against a step count around 9,000 renders
    the cholesterol line flat on the axis, which reads as missing data rather than as a scale
    problem.
    """
    if frame.empty:
        return []
    return sorted(frame["unit"].fillna("").astype(str).unique())


def date_domain(*frames: pd.DataFrame) -> list[str] | None:
    """Least and greatest date across every frame, as ISO strings, or None when there is none.

    Charts that used to be one concatenated spec are now rendered as siblings; pinning both to this
    domain is what keeps their time axes aligned, which was the entire point of concatenating them.
    """
    stamps = []
    for frame in frames:
        for column in ("date", "start", "end"):
            if not frame.empty and column in frame.columns:
                stamps.extend(pd.to_datetime(frame[column], errors="coerce").dropna().tolist())
    if not stamps:
        return None
    return [min(stamps).isoformat(), max(stamps).isoformat()]


# Streamlit fits a chart to the *total* height it declares, legend included, so a trend that renders
# a flag legend loses that much from its plot while an unflagged one beside it keeps all of it. The
# two then read as differently proportioned charts rather than one comparison. Charts that will draw
# a legend declare this much extra so every plot area ends up the same height.
_LEGEND_ALLOWANCE = 50


def _time_axis(x_domain: list[str] | None) -> alt.X:
    scale = alt.Scale(domain=x_domain) if x_domain else alt.Undefined
    return alt.X("date:T", title=None, scale=scale)


def build_trend_chart(frame: pd.DataFrame, height: int = 260, x_domain: list[str] | None = None) -> alt.Chart:
    """Line with points coloured and shaped by their stored flag.

    Three layers rather than one: a neutral line for the path, filled marks for records that carry a
    real flag, and hollow marks for records that do not. The hollow layer is what keeps an unflagged
    wearable reading from being assigned a status it never had.
    """

    flags = present_flags(frame[frame["flag"] != NOT_FLAGGED] if not frame.empty else frame)
    base = alt.Chart(frame).encode(x=_time_axis(x_domain))
    # No flagged rows means no flag scales at all, so Vega emits no legend rather than one listing
    # a vocabulary -- Critical included -- that nothing on the plot uses.
    tooltip = [
        alt.Tooltip("date:T", title="Date"),
        alt.Tooltip("record:N", title="Record"),
        alt.Tooltip("value:Q", title="Value"),
        alt.Tooltip("unit:N", title="Unit"),
        alt.Tooltip("flag:N", title="Source flag"),
    ]
    # A line joins only readings that are the same measurement, in the same units, from the same
    # table. Unit for the reason `first_latest` withholds `change` across units (see its docstring);
    # table because one name can live in two of them, and a path from a clinic-measured "Weight" to a
    # wearable-estimated one implied the two instruments were a single continuous series.
    line = base.mark_line(color=ACCENT, strokeWidth=2, opacity=0.55).encode(
        y=_value_axis(frame), detail=alt.Detail(["record:N", "unit:N", "table:N"])
    )
    flagged = (
        base.transform_filter(alt.datum.flag != NOT_FLAGGED)
        .mark_point(filled=True, size=85, stroke="white", strokeWidth=1)
        .encode(y=_value_axis(frame), color=_flag_color(flags), shape=_flag_shape(flags), tooltip=tooltip)
    )
    unflagged = (
        base.transform_filter(alt.datum.flag == NOT_FLAGGED)
        .mark_point(filled=False, size=42, stroke=MUTED, strokeWidth=1.2, opacity=0.7)
        .encode(y=_value_axis(frame), tooltip=tooltip)
    )
    layers = [line, unflagged, flagged] if flags else [line, unflagged]
    total = height + _LEGEND_ALLOWANCE if flags else height
    return alt.layer(*layers).properties(height=total)


def build_medication_timeline(spans: pd.DataFrame, height: int = 110, x_domain: list[str] | None = None) -> alt.Chart:
    """One horizontal bar per medication, from start to end date.

    Drawn as its own chart so it can be concatenated *under* a trend on a shared time axis rather
    than layered into it. A second y scale on one plot is the classic way to imply a relationship
    between two measures that nothing has established -- here the axis is shared and the y encodes
    only which medication a bar belongs to.
    """

    tooltip = [
        alt.Tooltip("name:N", title="Medication"),
        alt.Tooltip("start:T", title="Started"),
        alt.Tooltip("end_label:N", title="Recorded through"),
        alt.Tooltip("status:N", title="Status"),
    ]
    base = alt.Chart(spans).encode(
        x=alt.X("start:T", title=None, scale=alt.Scale(domain=x_domain) if x_domain else alt.Undefined),
        x2="end:T",
        y=alt.Y("name:N", title=None, sort="-x"),
        tooltip=tooltip,
    )
    # Two marks rather than one, for the same reason the trend chart draws unflagged points hollow:
    # a bar whose end date the record does not contain must not look like one whose it does. The
    # solid bar is a span the record establishes at both ends; the faded, dashed bar runs to the
    # chart edge only because there is nowhere else to stop it.
    confirmed = base.transform_filter(~alt.datum.open_ended).mark_bar(
        height=13, cornerRadius=4, color=ACCENT, opacity=0.75
    )
    open_ended = base.transform_filter(alt.datum.open_ended).mark_bar(
        height=13,
        cornerRadius=4,
        color=ACCENT,
        opacity=0.28,
        stroke=ACCENT,
        strokeWidth=1,
        strokeDash=[4, 3],
    )
    return alt.layer(confirmed, open_ended).properties(height=height)


# Vertical room one strip row needs to stay readable. Rows are named records, and the strip now
# spans every dated table rather than labs alone, so their number is no longer close to fixed.
_STRIP_ROW_HEIGHT = 28


def build_flag_strip(history: pd.DataFrame, height: int = 150) -> alt.Chart:
    """One mark per record, records down the side and time across, coloured by stored flag.

    Reads at a glance in a way a line chart cannot: a run of amber turning teal is visible across
    several tests at once, without anyone having to compare numbers to a range in their head.

    ``height`` is a floor, not the value. It held the one or two rows labs alone produced; spanning
    every table takes Hypertension to six, which a fixed 150 crushed to 5px apart with the top row
    label rendered outside the chart. The plot grows with the rows, and declares the same
    ``_LEGEND_ALLOWANCE`` ``build_trend_chart`` does, because Streamlit fits to the *total* height
    and a flag legend would otherwise take its 50px out of the plot.

    Layered filled-and-hollow exactly as ``build_trend_chart`` is, and for the same reason: a lab
    row with no stored flag reaches here as ``NOT_FLAGGED`` and must render as an absence, not
    borrow a hue from the status vocabulary.
    """

    flags = present_flags(history[history["flag"] != NOT_FLAGGED] if not history.empty else history)
    tooltip = [
        alt.Tooltip("date:T", title="Date"),
        # Not "Test": medications, wearable metrics and health entries reach this strip too, and
        # labelling a prescription as a test misreports what the record is.
        alt.Tooltip("record:N", title="Record"),
        alt.Tooltip("flag:N", title="Source flag"),
    ]
    base = alt.Chart(history).encode(
        x=alt.X("date:T", title=None),
        # Row labels are record names now, not just test names, and the default limit clipped
        # "Blood Pressure Diastolic" and "Blood Pressure Systolic" to the same visible prefix.
        y=alt.Y("record:N", title=None, axis=alt.Axis(labelLimit=170)),
        tooltip=tooltip,
    )
    flagged = (
        base.transform_filter(alt.datum.flag != NOT_FLAGGED)
        .mark_point(filled=True, size=110, stroke="white", strokeWidth=1)
        .encode(color=_flag_color(flags), shape=_flag_shape(flags))
    )
    unflagged = base.transform_filter(alt.datum.flag == NOT_FLAGGED).mark_point(
        filled=False, size=60, stroke=MUTED, strokeWidth=1.2, opacity=0.7
    )
    layers = [unflagged, flagged] if flags else [unflagged]
    rows = int(history["record"].nunique()) if not history.empty else 0
    plot = max(height, rows * _STRIP_ROW_HEIGHT)
    total = plot + _LEGEND_ALLOWANCE if flags else plot
    return alt.layer(*layers).properties(height=total)


def build_density_chart(counts: pd.DataFrame, height: int = 200) -> alt.Chart:
    """Linked records per month, stacked by record type."""

    return (
        alt.Chart(counts)
        .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, stroke="white", strokeWidth=1)
        .encode(
            x=alt.X("yearmonth(month):T", title=None),
            y=alt.Y("count:Q", title="Records"),
            color=alt.Color(
                "record_type:N",
                title="Record type",
                scale=alt.Scale(
                    domain=["Lab results", "Wearable records", "Medications", "Health entries"],
                    range=[ACCENT, "#7fb3a4", "#c47a00", "#6b8f9e"],
                ),
                legend=alt.Legend(orient="bottom"),
            ),
            tooltip=[
                alt.Tooltip("yearmonth(month):T", title="Month"),
                alt.Tooltip("record_type:N", title="Record type"),
                alt.Tooltip("count:Q", title="Records"),
            ],
        )
        .properties(height=height)
    )


def build_range_band_chart(ranges: pd.DataFrame, height: int = 220) -> alt.Chart:
    """Lowest-to-highest band per period with the mean drawn through it."""

    band = (
        alt.Chart(ranges)
        .mark_area(color=ACCENT, opacity=0.18)
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("minimum:Q", title="Value", scale=alt.Scale(zero=False)),
            y2="maximum:Q",
        )
    )
    mean_line = (
        alt.Chart(ranges)
        .mark_line(color=ACCENT, strokeWidth=2, point=alt.OverlayMarkDef(color=ACCENT, size=45))
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("average:Q", scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("period:T", title="Period"),
                alt.Tooltip("minimum:Q", title="Lowest"),
                alt.Tooltip("average:Q", title="Mean"),
                alt.Tooltip("maximum:Q", title="Highest"),
            ],
        )
    )
    return alt.layer(band, mean_line).properties(height=height)


def build_severity_chart(entries: pd.DataFrame, height: int = 200) -> alt.Chart:
    """Self-recorded symptom severity over time, on the 1-10 scale the entry form uses."""

    return (
        alt.Chart(entries)
        .mark_point(filled=True, size=110, color=ACCENT, stroke="white", strokeWidth=1)
        .encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("severity:Q", title="Severity (1-10)", scale=alt.Scale(domain=[0, 10])),
            tooltip=[
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip("title:N", title="Entry"),
                alt.Tooltip("severity:Q", title="Severity"),
                alt.Tooltip("body_part:N", title="Body area"),
                alt.Tooltip("note:N", title="Note"),
            ],
        )
        .properties(height=height)
    )


def build_sparklines(frame: pd.DataFrame, columns: int = 3) -> alt.Chart:
    """One small line per condition, faceted, for the whole profile at a glance.

    Each panel gets its own y scale: these are different measurements in different units, and a
    shared scale would make one of them a flat line against another's range.
    """

    return (
        alt.Chart(frame)
        # Point overlay because a Vega-Lite line mark with a single datum draws no path at all: a
        # condition with exactly one recorded reading rendered an empty panel under a caption
        # promising a measurement. `build_trend_chart` layers explicit points for the same reason.
        .mark_line(color=ACCENT, strokeWidth=2, point=alt.OverlayMarkDef(color=ACCENT, size=22))
        .encode(
            x=alt.X("date:T", title=None, axis=alt.Axis(labels=False, ticks=False)),
            y=alt.Y("value:Q", title=None, scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("condition:N", title="Condition"),
                alt.Tooltip("record:N", title="Series"),
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip("value:Q", title="Value"),
            ],
        )
        .properties(width=190, height=90)
        .facet(facet=alt.Facet("condition:N", title=None), columns=columns)
        .resolve_scale(y="independent")
    )
