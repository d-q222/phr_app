"""How a lab result becomes a number: the strict parser, the forms, CSV and FHIR imports."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import body_map_summary  # noqa: E402
import db  # noqa: E402
import services  # noqa: E402
import validation  # noqa: E402
from body_map_services import NormalizedBodyRecord  # noqa: E402
from models import APPOINTMENT_STATUSES, MEDICATION_STATUSES  # noqa: E402


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    path = tmp_path / "trends.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db(path)
    return path


def _person(app_db, name="Fictional Person"):
    return services.create_person({"name": name}, db_path=app_db)


def _lab(app_db, person_id, **overrides):
    data = {
        "test_name": "TSH",
        "result_value": "5.6",
        "numeric_value": 5.6,
        "unit": "mIU/L",
        "flag": "High",
        "lab_date": "2026-01-05",
    }
    return services.create_item("lab_results", person_id, data | overrides, db_path=app_db)


def test_a_filled_numeric_value_survives_a_round_trip_through_storage(app_db):
    """The number the UI derives must be readable back, since the edit form defaults from the row."""
    person_id = _person(app_db)
    payload = validation.clean_payload(
        "lab_results",
        {"test_name": "TSH", "result_value": "5.6", "numeric_value": "", "lab_date": "2026-01-05", "flag": "Normal"},
    )
    services.create_item("lab_results", person_id, payload, db_path=app_db)

    stored = services.filter_labs(person_id, db_path=app_db)[0]

    assert stored["numeric_value"] == 5.6
    assert stored["result_value"] == "5.6", "the written result must survive alongside the parsed number"


# --- the strict lab-value parser -------------------------------------------------------------------

PARSES = ["5.6", "5", "-2.3", "  5.6  ", "0", ".5", "5.", "+7", "0.0"]
REJECTED = [
    "<0.01", ">1000", "<=5", ">=5",           # censored / limit-of-detection
    "5.6-7.2", "5.6/7.2",                       # ranges
    "nan", "inf", "-inf", "infinity", "Infinity", "NaN",
    "5.6 mg/dL", "5.6%", "5.6mg",              # value carrying a unit
    "1,234.5", "5,6",                           # separator-ambiguous
    "５.６", "٥.٦", "１２３",                      # non-ASCII digits `float` accepts
    "1_0", "1_000.5",                           # underscore digit separators `float` accepts
    "Positive", "Not detected", "Negative", "", "   ", "--5", "5..6", "+-5",
]


@pytest.mark.parametrize("text", PARSES)
def test_strict_parse_accepts_plain_finite_decimals(text):
    assert validation.parse_plain_decimal(text) == float(text.strip())


@pytest.mark.parametrize("text", REJECTED)
def test_strict_parse_rejects_everything_that_is_not_a_plain_decimal(text):
    """A bare `try: float(...)` passes several of these -- notably the non-ASCII and underscore rows."""
    assert validation.parse_plain_decimal(text) is None


def test_censored_lab_values_never_become_numbers():
    """Storing 0.01 for "<0.01" would assert a precision the lab explicitly refused to give."""
    for censored in ("<0.01", ">1000", "< 0.01", "> 1000", "<0.01 mg/dL"):
        assert validation.parse_plain_decimal(censored) is None


def test_no_string_carrying_a_comparison_operator_parses_in_any_position():
    """Absence of the bug, not presence of the fix: every operator, anywhere in the string."""
    for operator in ("<", ">", "=", "~", "≤", "≥"):
        for candidate in (f"{operator}5.6", f"5.6{operator}", f"5{operator}6"):
            assert validation.parse_plain_decimal(candidate) is None, candidate


def test_ui_path_fills_numeric_value_from_a_numeric_result_value():
    cleaned = validation.clean_payload("lab_results", {"result_value": "5.6", "numeric_value": ""})

    assert cleaned["numeric_value"] == 5.6


def test_ui_path_leaves_numeric_value_empty_for_a_written_result():
    cleaned = validation.clean_payload("lab_results", {"result_value": "Positive", "numeric_value": ""})

    assert cleaned["numeric_value"] is None


def test_an_existing_numeric_value_is_never_overwritten():
    """A deliberate entry wins over the free-text field, even when the two disagree."""
    cleaned = validation.clean_payload("lab_results", {"result_value": "5.6", "numeric_value": "9.9"})

    assert cleaned["numeric_value"] == 9.9


def test_a_stored_zero_is_not_treated_as_a_missing_numeric_value():
    """`0` is falsy; a truthiness check here would overwrite a real reading from the text field."""
    cleaned = validation.clean_payload("lab_results", {"result_value": "5.6", "numeric_value": "0"})

    assert cleaned["numeric_value"] == 0.0


def test_csv_import_fills_numeric_value_from_a_numeric_result_value(app_db):
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = "test_name,result_value,numeric_value,unit,flag,lab_date\nTSH,5.6,,mIU/L,Normal,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 1
    assert services.filter_labs(person_id, db_path=app_db)[0]["numeric_value"] == 5.6


def test_csv_import_leaves_a_written_result_unparsed(app_db):
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = "test_name,result_value,numeric_value,unit,flag,lab_date\nStrep,Positive,,,Abnormal,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 1
    assert services.filter_labs(person_id, db_path=app_db)[0]["numeric_value"] is None


def test_csv_import_does_not_let_pandas_round_a_result_before_the_parser_sees_it(app_db):
    """The number that reaches `parse_plain_decimal` must be the one in the file.

    `pd.read_csv` infers a dtype per column, and its C parser reads "0.000000000000000001" as 0.0.
    A trace-level result would import, chart and export as zero -- a wrong reading, not a missing one.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    # Both rows numeric, so the column infers as float64. A single non-numeric row would keep it
    # text and hide the bug, which is what makes this defect depend on the rest of the file.
    csv = (
        "test_name,result_value,numeric_value,unit,flag,lab_date\n"
        "Trace,0.000000000000000001,,mg/dL,Normal,2026-01-05\n"
        "TSH,5.6,,mIU/L,Normal,2026-01-06\n"
    )

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 2
    labs = {row["test_name"]: row for row in services.filter_labs(person_id, db_path=app_db)}
    assert labs["Trace"]["numeric_value"] == 1e-18
    # The written result is preserved verbatim too; inference rewrote this to "0.0".
    assert labs["Trace"]["result_value"] == "0.000000000000000001"
    assert labs["TSH"]["numeric_value"] == 5.6


def test_csv_import_refuses_exponent_notation_exactly_as_the_form_does(app_db):
    """Type inference made the CSV path more permissive than the UI form for the same string.

    Inference turned "1e-3" into 0.001, which then satisfied the plain-decimal allowlist that the
    form rejects. Two entry paths disagreeing about what a lab value is defeats the point of the
    allowlist.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = (
        "test_name,result_value,numeric_value,unit,flag,lab_date\n"
        "Exp,1e-3,,mg/dL,Normal,2026-01-05\n"
        "TSH,5.6,,mIU/L,Normal,2026-01-06\n"
    )

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 2
    labs = {row["test_name"]: row for row in services.filter_labs(person_id, db_path=app_db)}
    assert labs["Exp"]["numeric_value"] is None
    assert validation.clean_payload("lab_results", {"result_value": "1e-3", "numeric_value": ""})["numeric_value"] is None


# --- edge cases that actually bite ------------------------------------------------------------------


def test_a_written_zero_fills_the_numeric_field_rather_than_reading_as_absent():
    """"0" is a real result. A truthiness check in the parser path would discard it."""
    cleaned = validation.clean_payload("lab_results", {"result_value": "0", "numeric_value": ""})

    assert cleaned["numeric_value"] == 0.0


# --- absence of the bug, not presence of the fix ---------------------------------------------------


def test_workflow_status_vocabularies_cannot_be_mistaken_for_clinical_flags():
    """Fails loudly if someone adds e.g. "Low" to `MEDICATION_STATUSES`.

    `medications.status` and `appointments.status` land in the same `NormalizedBodyRecord.status_flag`
    field as `lab_results.flag`. They cannot reach a chart today because `_NUMERIC_FIELDS` excludes
    those tables -- but `body_map_summary._flag` reads that field too, and is safe only because no
    workflow token collides with its abnormal set.
    """
    base = NormalizedBodyRecord(
        record_id=1, person_id=1, source_table="medications", record_type="medication",
        name="X", display_name="X", date="2026-01-05", value=None, unit=None,
        status_flag=None, reference_range=None, body_parts=("heart",), body_systems=("cardiovascular",),
        relevance_type="medication", relationship_strength="primary", mapping_source="stored",
        mapping_confidence="high", summary_text=None, raw_record={},
    )
    misread = {
        token
        for token in set(MEDICATION_STATUSES) | set(APPOINTMENT_STATUSES)
        if body_map_summary._flag(replace(base, status_flag=token))[0] is not None
    }

    assert not misread, f"workflow status {sorted(misread)} is being read as a clinical flag"


def test_csv_import_keeps_a_written_result_that_pandas_reads_as_missing(app_db):
    """"NA" and "NULL" are results a person can write; pandas treats them as absent.

    Blanking them is silent loss rather than a reported skip: `validate_lab` requires `test_name` and
    `lab_date` but returns no error for an empty `result_value`, so the row imports looking complete.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = (
        "test_name,result_value,numeric_value,unit,flag,lab_date\n"
        "NotApplicable,NA,,mg/dL,Normal,2026-01-05\n"
        "NullResult,NULL,,mg/dL,Normal,2026-01-06\n"
    )

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 2
    labs = {row["test_name"]: row for row in services.filter_labs(person_id, db_path=app_db)}
    assert labs["NotApplicable"]["result_value"] == "NA"
    assert labs["NullResult"]["result_value"] == "NULL"
    # Neither is a number, so the chart still has nothing to plot -- but the record kept what it said.
    assert labs["NotApplicable"]["numeric_value"] is None
    assert labs["NullResult"]["numeric_value"] is None


def test_csv_import_still_accepts_na_in_the_coded_and_numeric_columns(app_db):
    """`keep_default_na=False` must not turn a tolerant import into a rejecting one.

    "NA"/"NULL" in a flag, unit or numeric column is how exported CSVs spell "nothing here". Reading
    them literally makes `validate_lab` reject the row -- `valid_choice` on the flag, `valid_number`
    on the value -- so a file that used to import would come back entirely as `skipped`.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = (
        "test_name,result_value,numeric_value,unit,flag,lab_date\n"
        "TSH,5.6,,mIU/L,NA,2026-01-05\n"
        "LDL,120,NA,mg/dL,NULL,2026-01-06\n"
    )

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["skipped"] == []
    assert result["imported"] == 2
    labs = {row["test_name"]: row for row in services.filter_labs(person_id, db_path=app_db)}
    # Read as absent, not stored as the literal token.
    assert not labs["TSH"]["flag"]
    assert not labs["LDL"]["flag"]
    # ...while the written result keeps its own reading, and still derives a number.
    assert labs["TSH"]["result_value"] == "5.6"
    assert labs["TSH"]["numeric_value"] == 5.6
    assert labs["LDL"]["numeric_value"] == 120.0


def test_csv_na_tokens_still_cover_the_pandas_defaults():
    """`import_labs_csv` replaces pandas' NA handling, so its token set must not fall behind it.

    Every token pandas would have read as missing has to still read as missing, or a file that
    imported before this change comes back as `skipped`. Imports the private constant here rather
    than in `imports_exports`, so a pandas upgrade that moves it fails a test run instead of taking
    the app down at import time.
    """
    from pandas._libs.parsers import STR_NA_VALUES

    import imports_exports

    uncovered = {t for t in STR_NA_VALUES if t not in imports_exports._CSV_NA_TOKENS}
    extra = {t for t in imports_exports._CSV_NA_TOKENS if t not in STR_NA_VALUES}

    assert not uncovered, f"pandas reads these as missing and the lab import no longer does: {sorted(uncovered)}"
    # Both directions: a token pandas would have kept literal must not be blanked here either.
    assert not extra, f"the lab import blanks these and pandas would not: {sorted(extra)}"


@pytest.mark.parametrize("token", ["<NA>", "#NA", "-NaN", "1.#IND", "#N/A N/A", "NULL", "n/a"])
def test_every_pandas_na_token_still_imports_as_absent(app_db, token):
    """One parametrized case per token, because the set is only correct if each member behaves."""
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = f"test_name,result_value,numeric_value,unit,flag,lab_date\nTSH,5.6,{token},mIU/L,,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["skipped"] == [], f"{token!r} in a numeric column now rejects the row"
    # Absent, then derived from the written result -- not rejected, and not stored as the token.
    assert services.filter_labs(person_id, db_path=app_db)[0]["numeric_value"] == 5.6


def test_editing_an_existing_lab_does_not_backfill_its_numeric_value():
    """README: "existing records are never rewritten."

    `clean_payload` runs on the edit path too, so deriving there would mean opening a legacy lab to
    fix a typo in its notes also invented a `numeric_value` the person never entered.
    """
    payload = {"result_value": "5.6", "numeric_value": "", "notes": "corrected"}

    edited = validation.clean_payload("lab_results", payload, derive_numeric_value=False)
    created = validation.clean_payload("lab_results", payload)

    assert edited["numeric_value"] is None, "editing a record backfilled a value it did not have"
    assert created["numeric_value"] == 5.6, "new entries must still derive it"


@pytest.mark.parametrize("test_name", ["Na", "none", "NONE", "nA"])
def test_a_lab_named_like_an_na_token_still_imports(app_db, test_name):
    """"Na" is sodium. Case-folding the NA comparison silently deleted its test name.

    `validate_lab` requires a test name, so the blanked row was rejected outright: a sodium panel
    would not import at all. Pandas matches its missing-value tokens case-sensitively and "Na",
    "none" and "NONE" are not among them.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = f"test_name,result_value,numeric_value,unit,flag,lab_date\n{test_name},140,,mmol/L,Normal,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["skipped"] == [], f"a lab named {test_name!r} no longer imports"
    stored = services.filter_labs(person_id, db_path=app_db)[0]
    assert stored["test_name"] == test_name
    assert stored["numeric_value"] == 140.0


def test_a_boolean_numeric_cell_is_reported_rather_than_stored_as_one(app_db):
    """Deliberate behavior change, pinned so it is a decision rather than an accident.

    The merge-base importer let pandas infer `True` as a boolean and stored the lab reading `1.0`.
    That is a fabricated measurement. Reading the column as text means it now fails `valid_number`
    and the row is reported in `skipped`, which is the visible outcome rather than the silent one.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = "test_name,result_value,numeric_value,unit,flag,lab_date\nX,5.6,True,mg/dL,Normal,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 0
    assert len(result["skipped"]) == 1
    assert "Numeric value" in result["skipped"][0]["errors"][0]
    assert services.filter_labs(person_id, db_path=app_db) == []


def test_a_fhir_boolean_quantity_does_not_become_a_lab_reading(app_db):
    """`float(True)` is 1.0. The CSV path already refuses "True"; FHIR must not disagree.

    `fhir._lab_from_observation` normalizes before validation, so the boolean was already the number
    1.0 by the time `validate_lab` saw it -- and the body map now charts `numeric_value`.
    """
    import fhir

    person_id = _person(app_db)
    observation = {
        "resourceType": "Observation",
        "category": [{"coding": [{"code": "laboratory"}]}],
        "code": {"text": "TSH"},
        "valueQuantity": {"value": True, "unit": "mIU/L"},
        "effectiveDateTime": "2026-01-05",
    }

    _table, data = fhir._local_record_from_resource(observation)

    assert data["numeric_value"] is None, "a boolean quantity was recorded as a measurement"
    # The record still keeps what the source said; only the invented number is refused.
    assert data["result_value"] == "True"
    assert services.filter_labs(person_id, db_path=app_db) == []


@pytest.mark.parametrize("field", ["test_name", "unit"])
def test_a_whitespace_padded_na_token_is_kept_verbatim(app_db, field):
    """Pandas does not strip before matching its NA tokens, so neither may this.

    Stripping first looked like harmless tolerance and blanked a value the merge-base importer kept.
    """
    import io

    import imports_exports

    person_id = _person(app_db)
    columns = {"test_name": "TSH", "result_value": "5.6", "numeric_value": "", "unit": "mIU/L",
               "flag": "Normal", "lab_date": "2026-01-05"}
    columns[field] = " NA "
    header = ",".join(columns)
    csv = f"{header}\n" + ",".join(f'"{value}"' for value in columns.values()) + "\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["skipped"] == []
    assert services.filter_labs(person_id, db_path=app_db)[0][field] == " NA "
