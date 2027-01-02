from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given
from hypothesis import strategies as st

import db
import imports_exports
import services
from backend.config import Settings
from backend.main import create_app
from backend.records import RECORD_TYPES, Field
from tests.test_api import LOCAL

BOB_ONLY = "ZQXBOBONLY"
HARD_WORDS = ["<b>x</b>", "| a | b |", "# head", "\x00", "line\nline", "<0.01", "1,234", "NaN", "1e400", "\u202eabc", "'; DROP TABLE people;--", "a" * 300]
HARD_DAYS = ["0001-01-01", "9999-12-31", "2024-02-29", "2026-02-30", "12/31/2026", ""]
PAGES = [
    "/provider-summary",
    "/emergency-snapshot",
    "/reading-summary",
    "/condition-records",
    "/body-map",
    "/body-map/heart",
    "/measures",
    "/healthy-living",
    "/concerns",
    "/export/backup",
    "/export/fhir?version=R4",
    "/export/fhir?version=R5",
    *(f"/records/{kind.table}" for kind in RECORD_TYPES),
]
IMPORTS = [
    "/people/1/import/health-record",
    "/people/1/import/apple-health",
    "/people/1/import/labs",
    "/people/1/import/wearables",
    "/import/backup",
    "/import/fhir",
]

words = st.one_of(st.sampled_from(HARD_WORDS), st.text(max_size=30))
days = st.one_of(st.dates(date(1900, 1, 1), date(2100, 1, 1)).map(date.isoformat), st.sampled_from(HARD_DAYS))
numbers = st.one_of(st.none(), st.integers(-5, 400), st.floats(allow_nan=False, allow_infinity=False), st.sampled_from(["", "12", "abc", 10**20]))


def _value(field: Field) -> st.SearchStrategy:
    if field.options:
        return st.sampled_from(field.options)
    return {"date": days, "timestamp": days, "number": numbers}.get(field.kind, words)


def _record(kind) -> st.SearchStrategy:
    needed = {field.name: _value(field) for field in kind.fields if field.required}
    others = {field.name: _value(field) for field in kind.fields if not field.required}
    return st.tuples(st.just(kind), st.fixed_dictionaries(needed, optional=others))


records = st.lists(st.sampled_from(RECORD_TYPES).flatmap(_record), min_size=1, max_size=8)


@contextmanager
def two_people() -> Iterator[tuple[TestClient, Path]]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "phr.db"
        db.init_db(path)
        for name in ("Alice", "Bob"):
            services.create_person({"name": name}, db_path=path)
        with TestClient(create_app(Settings(demo=False, db_path=path)), base_url=LOCAL) as client:
            yield client, path


def _add(client: TestClient, person: int, kind, record: dict) -> dict | None:
    answer = client.post(f"/api/people/{person}/records/{kind.table}", json=record)
    assert answer.status_code in {201, 422}, answer.text
    return answer.json() if answer.status_code == 201 else None


def _everything(client: TestClient) -> dict:
    return {where: client.get(f"/api/people{where}").json() for where in ["", *(f"/1/records/{kind.table}" for kind in RECORD_TYPES)]}


@given(records, records)
def test_no_made_up_record_breaks_a_page_or_shows_up_for_someone_else(hers, his):
    with two_people() as (client, _):
        for kind, record in hers:
            _add(client, 1, kind, record)
        for kind, record in his:
            marked = {field.name: BOB_ONLY for field in kind.fields if field.kind in {"text", "textarea"}}
            _add(client, 2, kind, {**record, **marked})
        for page in PAGES:
            answer = client.get(f"/api/people/1{page}")
            assert answer.status_code == 200, f"{page}: {answer.text}"
            assert BOB_ONLY not in answer.text, page


@given(records)
def test_saving_a_record_unchanged_changes_nothing(made_up):
    with two_people() as (client, _):
        for kind, record in made_up:
            if saved := _add(client, 1, kind, record):
                answer = client.patch(f"/api/people/1/records/{kind.table}/{saved['id']}", json={name: saved[name] for name in record})
                assert answer.status_code == 200, answer.text
                assert {**answer.json(), "updated_at": None} == {**saved, "updated_at": None}


@given(records)
def test_any_backup_the_app_writes_restores_the_same_records(made_up):
    with two_people() as (client, path):
        for kind, record in made_up:
            _add(client, 1, kind, record)
        before = _everything(client)
        other = path.with_name("other.db")
        db.init_db(other)
        imports_exports.import_json_backup(imports_exports.export_json_backup(db_path=path), clear_existing=True, db_path=other)
        with TestClient(create_app(Settings(demo=False, db_path=other)), base_url=LOCAL) as restored:
            assert _everything(restored) == before


resource = st.fixed_dictionaries(
    {
        "resourceType": st.sampled_from(
            ["Patient", "Observation", "MedicationRequest", "AllergyIntolerance", "Condition", "Encounter", "Bundle", "DiagnosticReport"]
        )
    },
    optional={
        name: st.recursive(
            st.one_of(st.none(), st.booleans(), st.integers(), words),
            lambda inner: st.one_of(
                st.lists(inner, max_size=3),
                st.dictionaries(st.sampled_from(["text", "coding", "code", "display", "reference", "value", "unit", "start"]), inner, max_size=3),
            ),
            max_leaves=6,
        )
        for name in (
            "id",
            "name",
            "birthDate",
            "subject",
            "patient",
            "code",
            "valueQuantity",
            "referenceRange",
            "interpretation",
            "effectiveDateTime",
            "status",
            "period",
            "contained",
        )
    },
)
bundle = st.lists(resource, max_size=4).map(
    lambda items: json.dumps({"resourceType": "Bundle", "type": "collection", "entry": [{"resource": item} for item in items]})
)
files = st.one_of(
    bundle,
    st.binary(max_size=80),
    words,
    st.lists(st.lists(words, max_size=5).map(",".join), max_size=4).map("\n".join),
    st.just('{"version": 1, "tables": {"people": [{}]}}'),
)


@example("/people/1/import/wearables", "0\n,")
@given(st.sampled_from(IMPORTS), files)
def test_a_refused_file_changes_nothing(where, content):
    with two_people() as (client, path):
        before = db.export_all_tables(db_path=path)
        answer = client.post(f"/api{where}", content=content if isinstance(content, bytes) else content.encode("utf-8", "surrogatepass"))
        assert answer.status_code < 500, answer.text
        if answer.status_code >= 400:
            assert db.export_all_tables(db_path=path) == before


@pytest.mark.parametrize("day", ["0001-01-01", "9999-12-31"])
def test_every_page_opens_with_records_on_the_first_or_last_day_there_is(day):
    made_up = {"date": day, "timestamp": day, "number": 5}
    with two_people() as (client, _):
        for kind in RECORD_TYPES:
            assert _add(client, 1, kind, {field.name: field.options[-1] if field.options else made_up.get(field.kind, "x") for field in kind.fields})
            if kind.table == "wearable_records":
                assert _add(client, 1, kind, {"timestamp": day, "value": 80, "metric_type": "Weight", "unit": "kg"})
        answers = {page: client.get(f"/api/people/1{page}").status_code for page in PAGES}
        assert answers == dict.fromkeys(PAGES, 200)


def test_a_wearables_file_with_an_empty_column_is_read():
    with two_people() as (client, _):
        file = "metric_type,value,unit,timestamp,source\nSteps,9100,steps,2026-12-31,\nWeight,80.5,kg,2026-12-30,\n"
        answer = client.post("/api/people/1/import/wearables", content=file)
        assert answer.status_code == 200, answer.text
        rows = client.get("/api/people/1/records/wearable_records").json()
        assert [(row["metric_type"], row["value"], row["source"]) for row in rows] == [("Steps", 9100, ""), ("Weight", 80.5, "")]


names = st.text("abcdefghij", min_size=3, max_size=8)


@given(
    st.lists(st.tuples(names, st.sampled_from(["Critical", "High", "Normal", None]), st.integers(0, 181)), max_size=8),
    st.lists(names, max_size=8),
    st.lists(st.tuples(names, st.sampled_from(["Active", "Paused", "Unknown"])), max_size=8),
)
def test_the_emergency_card_never_drops_what_matters(labs, allergies, medicines):
    with two_people() as (client, _):
        types = {kind.table: kind for kind in RECORD_TYPES}
        for name, flag, ago in labs:
            _add(
                client, 1, types["lab_results"], {"test_name": name, "result_value": "9", "flag": flag, "lab_date": (date.today() - timedelta(ago)).isoformat()}
            )
        for name in allergies:
            _add(client, 1, types["allergies"], {"allergen": name})
        for name, status in medicines:
            _add(client, 1, types["medications"], {"name": name, "status": status})
        card = client.get("/api/people/1/emergency-snapshot").text
        for name in [*(name for name, flag, _ in labs if flag == "Critical"), *allergies, *(name for name, _ in medicines)]:
            assert name in card
