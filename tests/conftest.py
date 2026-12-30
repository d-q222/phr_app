from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from tests.test_api import LOCAL
from tests.test_basic import _two_profiles_with_allergies


@pytest.fixture
def home(tmp_path):
    db_path, alice, bob, _ = _two_profiles_with_allergies(tmp_path)
    with TestClient(create_app(Settings(demo=False, db_path=db_path)), base_url=LOCAL) as client:
        yield client, alice, bob, db_path
