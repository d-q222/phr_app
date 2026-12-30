import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from backend.config import Settings, load_settings
from backend.main import create_app
from tests.test_basic import _two_profiles_with_allergies


@pytest.fixture
def client(tmp_path):
    db_path, alice, bob, _bob_record = _two_profiles_with_allergies(tmp_path)

    with TestClient(create_app(Settings(demo=False, db_path=db_path))) as test_client:
        yield test_client, alice, bob


def test_listing_people(client):
    client, alice, bob = client
    response = client.get("/api/people")
    assert response.status_code == 200
    assert [p["name"] for p in response.json()] == ["Alice", "Bob"]
    assert [p["id"] for p in response.json()] == [alice, bob]

def test_getting_people(client):
    client, alice, bob = client
    response = client.get(f"/api/people/{alice}")
    assert response.status_code == 200
    assert response.json()["name"] == "Alice"

def test_missing_id(client):
    client, alice, bob = client
    response = client.get("/api/people/999")
    assert response.status_code == 404

def test_creating_person(client):
    client, alice, bob = client
    new_person_data = {
        "name": "Charlie",
        "date_of_birth": "1990-01-01",
        "sex": "Female",
        "relationship": "Child",
        "emergency_contact": "Alice",
        "notes": "New family member"
    }
    response = client.post("/api/people", json = new_person_data)
    data = response.json()
    assert response.status_code == 201
    assert data['id'] != alice and data['id'] != bob
    assert data['name'] == "Charlie"
    assert data['date_of_birth'] == "1990-01-01"
    assert data['sex'] == "Female"
    assert data['relationship'] == "Child"
    assert data['emergency_contact'] == "Alice"
    assert data['notes'] == "New family member"
    assert client.get("/api/people/count").json()['people_count'] == 3

def test_create_with_name_only(client):
    client, alice, bob = client
    new_person_data = {'name': 'X'}
    response = client.post("/api/people", json = new_person_data)
    assert response.status_code == 201

def test_create_with_empty_data(client):
    client, alice, bob = client
    new_person_data = {}
    response = client.post("/api/people", json = new_person_data)
    assert response.status_code == 422


@pytest.fixture
def demo_client(monkeypatch):
    monkeypatch.setenv("PHR_DEMO", "1")
    with TestClient(create_app(load_settings())) as test_client:
        yield test_client


def test_demo_serves_the_fictional_family(demo_client):
    assert demo_client.get("/api/health").json() == {"status": "ok", "demo": True}
    assert "Alex Rivera" in [person["name"] for person in demo_client.get("/api/people").json()]


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_demo_refuses_every_write(demo_client, method):
    before = demo_client.get("/api/people").json()
    assert getattr(demo_client, method)("/api/people").status_code == 403
    assert demo_client.get("/api/people").json() == before


def test_demo_database_file_is_opened_read_only(demo_client):
    with demo_client.app.state.session_factory() as session, pytest.raises(OperationalError, match="readonly"):
        session.execute(text("DELETE FROM people"))


@pytest.mark.parametrize("flag", ["", "0"])
def test_a_public_host_is_always_the_demo(monkeypatch, tmp_path, flag):
    """A forgotten or wrong flag on the host must not expose a configured real database."""
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PHR_DEMO", flag)
    monkeypatch.setenv("PHR_DB_PATH", str(tmp_path / "private.db"))
    settings = load_settings()
    assert settings.demo is True
    assert settings.db_path != tmp_path / "private.db"


def test_password_fields_never_leave_the_api(client):
    client, *_ = client
    assert not any("password" in key for person in client.get("/api/people").json() for key in person)
