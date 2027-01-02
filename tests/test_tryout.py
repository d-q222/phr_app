import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend import tryout
from backend.config import Settings, load_settings
from backend.main import create_app

pytestmark = pytest.mark.sqlite_only
LABS = "/api/people/1/records/lab_results"
ADD = {"method": "POST", "path": LABS, "body": {"test_name": "Ferritin", "result_value": "15", "unit": "ng/mL", "flag": "Low", "lab_date": "2026-03-14"}}
READ = {"method": "GET", "path": LABS}


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setenv("PHR_DEMO", "1")
    with TestClient(create_app(load_settings())) as client:
        yield client


def _try(demo, then, *changes):
    return demo.post(tryout.PATH, json={"changes": changes, "ask": then})


def _names(answer):
    assert answer.status_code == 200, answer.text
    return [row["test_name"] for row in answer.json()]


def test_a_visitor_sees_their_own_changes_and_nobody_else_does(demo):
    before = demo.get(LABS).json()
    added = _try(demo, ADD)
    assert added.status_code == 201
    assert "Ferritin" in _names(_try(demo, READ, ADD))
    assert "Ferritin" not in _names(_try(demo, READ, ADD | {"body": ADD["body"] | {"test_name": "Folate"}}))
    assert "Ferritin" not in _names(_try(demo, READ | {"path": LABS.replace("/1/", "/2/")}, ADD))
    assert demo.get(LABS).json() == before == _try(demo, READ).json()


def test_a_demo_opened_by_its_one_time_address_can_be_tried_too(demo):
    settings = replace(demo.app.state.settings, launch_token="once")
    with TestClient(create_app(settings)) as opened:
        assert opened.post(tryout.PATH, json={"changes": [], "ask": ADD}).status_code == 403
        opened.get("/api/open", params={"token": "once"}, follow_redirects=False)
        assert _try(opened, ADD).status_code == 201


def test_a_record_that_was_added_can_be_edited_and_then_deleted(demo):
    own = f"{LABS}/{_try(demo, ADD).json()['id']}"
    edit = {"method": "PATCH", "path": own, "body": {"flag": "Normal"}}
    assert _try(demo, edit, ADD).json()["flag"] == "Normal"
    [row] = [row for row in _try(demo, READ, ADD, edit).json() if row["test_name"] == "Ferritin"]
    assert row["flag"] == "Normal"
    remove = {"method": "DELETE", "path": own}
    assert _try(demo, remove, ADD, edit).status_code == 204
    assert _try(demo, READ, ADD, edit, remove).json() == demo.get(LABS).json()


def test_a_change_reaches_the_pages_and_files_made_from_the_records(demo):
    for page in ("/api/people/1/measures", "/api/people/1/export/backup"):
        answer = _try(demo, {"method": "GET", "path": page}, ADD)
        assert answer.status_code == 200, page
        assert "Ferritin" in answer.text
        assert answer.headers["content-type"] == demo.get(page).headers["content-type"]
        assert answer.headers.get("content-disposition") == demo.get(page).headers.get("content-disposition")


def test_a_recorded_answer_leaves_out_what_the_visitor_deleted(demo):
    ask = {"method": "POST", "path": "/api/people/1/chat", "body": {"question": demo.get("/api/ai").json()["example_questions"][0], "history": []}}
    before = _try(demo, ask)
    assert before.status_code == 200
    gone = [{"method": "DELETE", "path": f"{path}/{row['id']}"} for path in (LABS, LABS.replace("lab_results", "medications")) for row in demo.get(path).json()]
    after = _try(demo, ask, *gone[: tryout.MOST_CHANGES])
    assert after.status_code == 200
    assert after.json() != before.json()


def test_a_change_the_app_refuses_says_why(demo):
    answer = _try(demo, ADD | {"body": {"test_name": "Ferritin"}})
    assert answer.status_code == 422
    assert answer.json()["detail"][0]["field"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/people"),
        ("PATCH", "/api/people/1"),
        ("DELETE", "/api/people/1"),
        ("POST", "/api/import/backup"),
        ("POST", "/api/people/1/import/lab-report"),
        ("POST", "/api/people/1/records/lab_results/1/../../../../people"),
    ],
)
def test_only_records_can_be_changed(demo, method, path):
    step = {"method": method, "path": path, "body": {"name": "Visitor"}}
    assert _try(demo, step).status_code == 403
    assert _try(demo, READ, step).status_code == 403


def test_a_visitor_can_keep_only_so_many_changes(demo):
    assert len(_names(_try(demo, READ, *[ADD] * tryout.MOST_CHANGES))) == len(demo.get(LABS).json()) + tryout.MOST_CHANGES
    assert _try(demo, ADD, *[ADD] * (tryout.MOST_CHANGES - 1)).status_code == 201
    full = _try(demo, ADD, *[ADD] * tryout.MOST_CHANGES)
    assert (full.status_code, full.json()["detail"]) == (422, tryout.TOO_MANY)


def test_too_much_text_and_changes_that_do_not_fit_are_refused(demo):
    spare = tryout.MOST_BYTES - len(json.dumps({"changes": [], "ask": READ}))
    assert demo.post(tryout.PATH, content=json.dumps({"changes": [], "ask": READ}) + " " * spare).status_code == 200
    assert demo.post(tryout.PATH, content=json.dumps({"changes": [], "ask": READ}) + " " * (spare + 1)).status_code == 413
    long = _try(demo, ADD | {"body": {"notes": "x" * tryout.MOST_BYTES}})
    assert (long.status_code, long.json()["detail"]) == (413, tryout.TOO_LONG)
    assert _try(demo, READ, {"method": "DELETE", "path": f"{LABS}/999999"}).status_code == 409
    assert _try(demo, READ, READ).status_code == 403
    assert demo.post(tryout.PATH, content=b"{").status_code == 422
    assert _try(demo, {"method": "GET", "path": "https://phr-app.local/"}).status_code == 422


def test_another_site_cannot_send_changes(demo):
    answer = demo.post(tryout.PATH, json={"changes": [], "ask": ADD}, headers={"Origin": "https://phr-app.local"})
    assert answer.status_code == 403


def test_a_family_s_own_app_has_no_such_address(tmp_path):
    with TestClient(create_app(Settings(demo=False, db_path=tmp_path / "phr.db")), base_url="http://localhost") as client:
        assert client.post(tryout.PATH, json={"changes": [], "ask": {"method": "GET", "path": "/api/health"}}).status_code in {404, 405}
