from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import ai_chat
import db
import doctor_summary
import fhir
import imports_exports
import insights
import services
import visit_services
from backend import access, main, records, reports, transfer
from backend.config import Settings
from backend.main import SECURITY_HEADERS, create_app
from tests.test_api import LOCAL
from tests.test_basic import _two_profiles_with_allergies

PASSWORD = "correct horse"
NO_SUCH_PROFILE = {"{}", "[]", "Profile not found.", "Profile not found"}


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def app_and_ids(tmp_path):
    db_path, alice, bob, _record = _two_profiles_with_allergies(tmp_path)
    app = create_app(Settings(demo=False, db_path=db_path))
    clock = Clock()
    app.state.sessions = access.Sessions(clock)
    with TestClient(app, base_url=LOCAL) as client:
        assert client.put(f"/api/people/{alice}/password", json={"password": PASSWORD, "hint": "a horse"}).status_code == 204
    return app, alice, bob, clock


@pytest.fixture
def client(app_and_ids):
    app, *_ = app_and_ids
    with TestClient(app, base_url=LOCAL) as test_client:
        yield test_client


def unlock(client, person_id, password=PASSWORD):
    return client.post(f"/api/people/{person_id}/unlock", json={"password": password})


def is_locked(client, person_id):
    return client.get(f"/api/people/{person_id}").status_code == 423


def test_a_locked_profile_is_masked_and_every_route_refuses_it(client, app_and_ids):
    _, alice, bob, _ = app_and_ids
    people = client.get("/api/people")
    assert "Alice" not in people.text
    assert "Bob" in people.text
    masked = next(person for person in people.json() if person["id"] == alice)
    assert {key for key, value in masked.items() if value} == {"id", "name", "has_password", "locked", "password_hint"}
    for method, path, body in [
        ("GET", "", None),
        ("PATCH", "", {"name": "Taken over"}),
        ("DELETE", "", None),
        ("PUT", "/password", {"password": "mine now"}),
        ("DELETE", "/password", None),
    ]:
        response = client.request(method, f"/api/people/{alice}{path}", json=body)
        assert response.status_code == 423
        assert "Alice" not in response.text
    assert client.get(f"/api/people/{bob}").json()["name"] == "Bob"


def test_unlocking_opens_one_profile_in_one_browser(client, app_and_ids):
    app, alice, bob, _ = app_and_ids
    client.put(f"/api/people/{bob}/password", json={"password": "another"})
    response = unlock(client, alice)
    assert response.json()["name"] == "Alice"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert not is_locked(client, alice)
    assert is_locked(client, bob)
    with TestClient(app, base_url=LOCAL) as other_browser:
        assert is_locked(other_browser, alice)


@pytest.mark.parametrize("password", ["wrong", "correct horse ", "CORRECT HORSE"])
def test_a_wrong_password_opens_nothing(client, app_and_ids, password):
    _, alice, *_ = app_and_ids
    assert unlock(client, alice, password).status_code == 403
    assert is_locked(client, alice)


def test_guessing_is_slowed_down(client, app_and_ids):
    _, alice, _, clock = app_and_ids
    assert [unlock(client, alice, "guess").status_code for _ in range(access.MAX_TRIES)] == [403] * access.MAX_TRIES
    assert unlock(client, alice).status_code == 429
    clock.now += access.WAIT_SECONDS
    assert unlock(client, alice).status_code == 200


def test_a_quiet_session_locks_itself(client, app_and_ids):
    _, alice, _, clock = app_and_ids
    unlock(client, alice)
    clock.now += access.IDLE_SECONDS - 1
    assert not is_locked(client, alice)
    clock.now += access.IDLE_SECONDS
    assert is_locked(client, alice)


def test_a_page_nobody_is_using_does_not_hold_a_profile_open(client, app_and_ids):
    _, alice, _, clock = app_and_ids
    unlock(client, alice)
    for _ in range(access.IDLE_SECONDS // 60):
        client.get("/api/people?in_use=false")
        clock.now += 60
    assert is_locked(client, alice)


@pytest.mark.parametrize("jump", [access.LIFETIME_SECONDS, -60])
def test_a_busy_session_still_ends_and_a_clock_set_back_locks(client, app_and_ids, jump):
    _, alice, _, clock = app_and_ids
    unlock(client, alice)
    step = access.IDLE_SECONDS - 1 if jump > 0 else jump
    for _ in range(max(1, jump // (access.IDLE_SECONDS - 1) + 1)):
        clock.now += step
        client.get("/api/people")
    assert is_locked(client, alice)


def test_locking_again_and_replaying_an_old_cookie(client, app_and_ids):
    _, alice, bob, _ = app_and_ids
    client.put(f"/api/people/{bob}/password", json={"password": "another"})
    unlock(client, alice)
    old = client.cookies[access.COOKIE]
    unlock(client, bob, "another")
    assert client.cookies[access.COOKIE] != old
    replay = client.get(f"/api/people/{alice}", headers={"cookie": f"{access.COOKIE}={old}"})
    assert replay.status_code == 423
    assert client.post(f"/api/people/{alice}/lock").status_code == 204
    assert is_locked(client, alice)
    assert not is_locked(client, bob)


def test_a_new_password_locks_every_browser(client, app_and_ids):
    app, alice, *_ = app_and_ids
    unlock(client, alice)
    with TestClient(app, base_url=LOCAL) as other_browser:
        unlock(other_browser, alice)
        other_browser.put(f"/api/people/{alice}/password", json={"password": "changed"})
        assert is_locked(other_browser, alice)
        assert is_locked(client, alice)
        assert unlock(client, alice).status_code == 403
        assert unlock(client, alice, "changed").status_code == 200


def test_a_profile_can_be_locked_from_the_moment_it_is_made(client, app_and_ids):
    app, *_ = app_and_ids
    made = client.post("/api/people", json={"name": "Carol", "notes": "private", "password": {"password": PASSWORD, "hint": "a horse"}})
    assert made.status_code == 201
    assert "Carol" not in made.text and "private" not in made.text
    assert made.json() | {"locked": True, "has_password": True, "password_hint": "a horse"} == made.json()
    carol = made.json()["id"]
    with TestClient(app, base_url=LOCAL) as other_browser:
        for browser in (client, other_browser):
            assert is_locked(browser, carol)
            assert "Carol" not in browser.get("/api/people").text
    assert unlock(client, carol, "wrong").status_code == 403
    assert unlock(client, carol).status_code == 200
    assert client.get(f"/api/people/{carol}").json()["name"] == "Carol"


@pytest.mark.parametrize("body", [{"name": "Dan", "password": {"password": ""}}, {"name": "", "password": {"password": PASSWORD}}])
def test_a_refused_profile_leaves_nothing_behind(client, body):
    before = client.get("/api/people").json()
    assert client.post("/api/people", json=body).status_code == 422
    assert client.get("/api/people").json() == before


def test_removing_the_password_opens_the_profile(client, app_and_ids):
    _, alice, *_ = app_and_ids
    unlock(client, alice)
    assert client.delete(f"/api/people/{alice}/password").status_code == 204
    client.cookies.clear()
    assert client.get(f"/api/people/{alice}").json()["has_password"] is False


def test_an_ordinary_edit_cannot_touch_the_password(client, app_and_ids):
    _, alice, *_ = app_and_ids
    unlock(client, alice)
    client.patch(f"/api/people/{alice}", json={"name": "Alice", "profile_password_enabled": 0, "profile_password_hash": None})
    client.cookies.clear()
    assert is_locked(client, alice)


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"origin": "https://evil.example"}, 403),
        ({"origin": "null"}, 403),
        ({"host": "evil.example"}, 400),
        ({"origin": LOCAL}, 201),
    ],
)
def test_other_sites_cannot_write_or_borrow_the_address(client, headers, status):
    assert client.post("/api/people", json={"name": "New"}, headers=headers).status_code == status


def test_a_forgotten_check_fails_closed_in_every_helper(tmp_path):
    db_path, alice, bob, _ = _two_profiles_with_allergies(tmp_path)
    record = services.list_items("allergies", alice, db_path=db_path)[0]["id"]
    helpers = [
        lambda: ai_chat.records_of(alice, db_path),
        lambda: insights.collect_health_context(alice, None, db_path=db_path),
        lambda: visit_services.home(alice, db_path),
        lambda: doctor_summary.write(alice, db_path=db_path),
        lambda: services.generate_emergency_snapshot(alice, db_path=db_path),
        lambda: services.list_items("allergies", alice, db_path=db_path),
        lambda: services.create_item("allergies", alice, {"allergen": "Dust"}, db_path=db_path),
        lambda: services.update_item("allergies", person_id=alice, record_id=record, data={"allergen": "Dust"}, db_path=db_path),
        lambda: services.delete_item("allergies", person_id=alice, record_id=record, db_path=db_path),
        lambda: services.update_person(alice, {"name": "X"}, db_path=db_path),
        lambda: services.delete_person(alice, db_path=db_path),
        lambda: json.loads(fhir.export_bundle(person_id=alice, db_path=db_path)).get("entry", []),
        lambda: fhir.export_bundle(db_path=db_path),
        lambda: imports_exports.export_json_backup(db_path=db_path),
        lambda: db.export_all_tables(db_path=db_path),
        lambda: db.import_all_tables({"people": []}, clear_existing=True, db_path=db_path),
        lambda: db.list_people(db_path=db_path),
    ]
    before = db.export_all_tables(db_path=db_path)
    for limit in ((), {bob}):
        with db.limit_access(limit):
            for helper in helpers:
                try:
                    answer = str(helper())
                except (db.AccessDenied, LookupError, ValueError) as refusal:
                    answer = str(refusal)
                else:
                    assert answer in NO_SUCH_PROFILE
                assert "Alice" not in answer and "Penicillin" not in answer
            assert db.get_record("people", alice, db_path=db_path) is None
    assert db.export_all_tables(db_path=db_path) == before


def test_every_answer_tells_the_browser_to_load_nothing_from_elsewhere(client):
    hosted = json.loads((Path(__file__).parent.parent / "vercel.json").read_text(encoding="utf-8"))["headers"][0]
    assert {header["key"]: header["value"] for header in hosted["headers"]} == SECURITY_HEADERS
    for path, status in [("/api/people", 200), ("/api/people/999999", 404), ("/api/docs", 404)]:
        response = client.get(path)
        assert response.status_code == status
        assert all(response.headers[name] == value for name, value in SECURITY_HEADERS.items())
    refused = client.post("/api/people", json={"name": "X"}, headers={"origin": "https://evil.example"})
    assert refused.status_code == 403
    assert refused.headers["x-frame-options"] == "DENY"


def _needs(dependant, wanted):
    return dependant.call is wanted or any(_needs(part, wanted) for part in dependant.dependencies)


OPEN_WITHOUT_A_PROFILE = {
    "health",
    "list_people",
    "create_person",
    "unlock_person",
    "lock_person",
    "list_record_types",
    "ai_settings",
    "export_backup",
    "export_fhir",
    "sample_csv",
    "restore_backup",
    "import_fhir",
}


def test_a_new_route_must_check_access_or_be_listed_here():
    routes = [route for part in (main, records, reports, transfer) for route in part.router.routes]
    assert {route.endpoint.__name__ for route in routes if not _needs(route.dependant, access.open_person)} == OPEN_WITHOUT_A_PROFILE


def test_a_profile_is_open_the_moment_it_is_unlocked_and_shut_at_the_limit(client, app_and_ids):
    _, alice, _, clock = app_and_ids
    unlock(client, alice)
    assert not is_locked(client, alice)
    clock.now += access.IDLE_SECONDS
    assert is_locked(client, alice)


def test_a_busy_session_ends_exactly_at_its_limit(client, app_and_ids):
    _, alice, _, clock = app_and_ids
    unlock(client, alice)
    started = clock.now
    while clock.now + access.IDLE_SECONDS - 1 < started + access.LIFETIME_SECONDS - 1:
        clock.now += access.IDLE_SECONDS - 1
        assert not is_locked(client, alice)
    clock.now = started + access.LIFETIME_SECONDS - 1
    assert not is_locked(client, alice)
    clock.now += 1
    assert is_locked(client, alice)


@pytest.mark.parametrize("kept", [None, "", "h", "$$$", "md5$1$AAAA$AAAA", "pbkdf2_sha256$many$AAAA$AAAA", "pbkdf2_sha256$0$AAAA$AAAA", "pbkdf2_sha256$1$A$A"])
def test_a_password_that_was_kept_badly_opens_nothing(client, app_and_ids, kept):
    app, alice, *_ = app_and_ids
    db.update_record("people", alice, {"profile_password_hash": kept}, db_path=app.state.settings.db_path)
    for password in (PASSWORD, kept or "h"):
        assert unlock(client, alice, password).status_code == 403
        assert is_locked(client, alice)


def test_unlocking_someone_else_counts_as_using_the_app(client, app_and_ids):
    _, alice, bob, clock = app_and_ids
    client.put(f"/api/people/{bob}/password", json={"password": "another"})
    unlock(client, alice)
    clock.now += access.IDLE_SECONDS - 1
    unlock(client, bob, "another")
    clock.now += access.IDLE_SECONDS - 1
    assert not is_locked(client, bob)
    assert not is_locked(client, alice)
