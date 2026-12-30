from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import body_map_summary
import db
import services
import validation
from body_map_services import NormalizedBodyRecord
from models import APPOINTMENT_STATUSES, MEDICATION_STATUSES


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
    person_id = _person(app_db)
    payload = validation.clean_payload(
        "lab_results",
        {"test_name": "TSH", "result_value": "5.6", "numeric_value": "", "lab_date": "2026-01-05", "flag": "Normal"},
    )
    services.create_item("lab_results", person_id, payload, db_path=app_db)

    stored = services.filter_labs(person_id, db_path=app_db)[0]

    assert stored["numeric_value"] == 5.6
    assert stored["result_value"] == "5.6", "the written result must survive alongside the parsed number"


PARSES = ["5.6", "5", "-2.3", "  5.6  ", "0", ".5", "5.", "+7", "0.0"]
REJECTED = [
    "<0.01", ">1000", "<=5", ">=5",
    "5.6-7.2", "5.6/7.2",
    "nan", "inf", "-inf", "infinity", "Infinity", "NaN",
    "5.6 mg/dL", "5.6%", "5.6mg",
    "1,234.5", "5,6",
    "５.６", "٥.٦", "１２３",
    "1_0", "1_000.5",
    "Positive", "Not detected", "Negative", "", "   ", "--5", "5..6", "+-5",
]


@pytest.mark.parametrize("text", PARSES)
def test_strict_parse_accepts_plain_finite_decimals(text):
    assert validation.parse_plain_decimal(text) == float(text.strip())


@pytest.mark.parametrize("text", REJECTED)
def test_strict_parse_rejects_everything_that_is_not_a_plain_decimal(text):
    assert validation.parse_plain_decimal(text) is None


def test_censored_lab_values_never_become_numbers():
    for censored in ("<0.01", ">1000", "< 0.01", "> 1000", "<0.01 mg/dL"):
        assert validation.parse_plain_decimal(censored) is None


def test_no_string_carrying_a_comparison_operator_parses_in_any_position():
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
    cleaned = validation.clean_payload("lab_results", {"result_value": "5.6", "numeric_value": "9.9"})

    assert cleaned["numeric_value"] == 9.9


def test_a_stored_zero_is_not_treated_as_a_missing_numeric_value():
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
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = (
        "test_name,result_value,numeric_value,unit,flag,lab_date\n"
        "Trace,0.000000000000000001,,mg/dL,Normal,2026-01-05\n"
        "TSH,5.6,,mIU/L,Normal,2026-01-06\n"
    )

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["imported"] == 2
    labs = {row["test_name"]: row for row in services.filter_labs(person_id, db_path=app_db)}
    assert labs["Trace"]["numeric_value"] == 1e-18
    assert labs["Trace"]["result_value"] == "0.000000000000000001"
    assert labs["TSH"]["numeric_value"] == 5.6


def test_csv_import_refuses_exponent_notation_exactly_as_the_form_does(app_db):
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


def test_a_written_zero_fills_the_numeric_field_rather_than_reading_as_absent():
    cleaned = validation.clean_payload("lab_results", {"result_value": "0", "numeric_value": ""})

    assert cleaned["numeric_value"] == 0.0


def test_workflow_status_vocabularies_cannot_be_mistaken_for_clinical_flags():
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
    assert labs["NotApplicable"]["numeric_value"] is None
    assert labs["NullResult"]["numeric_value"] is None


def test_csv_import_still_accepts_na_in_the_coded_and_numeric_columns(app_db):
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
    assert not labs["TSH"]["flag"]
    assert not labs["LDL"]["flag"]
    assert labs["TSH"]["result_value"] == "5.6"
    assert labs["TSH"]["numeric_value"] == 5.6
    assert labs["LDL"]["numeric_value"] == 120.0


def test_csv_na_tokens_still_cover_the_pandas_defaults():
    from pandas._libs.parsers import STR_NA_VALUES

    import imports_exports

    uncovered = {t for t in STR_NA_VALUES if t not in imports_exports._CSV_NA_TOKENS}
    extra = {t for t in imports_exports._CSV_NA_TOKENS if t not in STR_NA_VALUES}

    assert not uncovered, f"pandas reads these as missing and the lab import no longer does: {sorted(uncovered)}"
    assert not extra, f"the lab import blanks these and pandas would not: {sorted(extra)}"


@pytest.mark.parametrize("token", ["<NA>", "#NA", "-NaN", "1.#IND", "#N/A N/A", "NULL", "n/a"])
def test_every_pandas_na_token_still_imports_as_absent(app_db, token):
    import io

    import imports_exports

    person_id = _person(app_db)
    csv = f"test_name,result_value,numeric_value,unit,flag,lab_date\nTSH,5.6,{token},mIU/L,,2026-01-05\n"

    result = imports_exports.import_labs_csv(io.StringIO(csv), person_id, db_path=app_db)

    assert result["skipped"] == [], f"{token!r} in a numeric column now rejects the row"
    assert services.filter_labs(person_id, db_path=app_db)[0]["numeric_value"] == 5.6


def test_editing_an_existing_lab_does_not_backfill_its_numeric_value():
    payload = {"result_value": "5.6", "numeric_value": "", "notes": "corrected"}

    edited = validation.clean_payload("lab_results", payload, derive_numeric_value=False)
    created = validation.clean_payload("lab_results", payload)

    assert edited["numeric_value"] is None, "editing a record backfilled a value it did not have"
    assert created["numeric_value"] == 5.6, "new entries must still derive it"


@pytest.mark.parametrize("test_name", ["Na", "none", "NONE", "nA"])
def test_a_lab_named_like_an_na_token_still_imports(app_db, test_name):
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
    assert data["result_value"] == "True"
    assert services.filter_labs(person_id, db_path=app_db) == []


@pytest.mark.parametrize("field", ["test_name", "unit"])
def test_a_whitespace_padded_na_token_is_kept_verbatim(app_db, field):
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
