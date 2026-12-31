from __future__ import annotations

import os
import re
import select
import signal
import subprocess
import sys
from pathlib import Path

import httpx2 as httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
PATHS = ("/", "/api/health", "/api/people", "/api/openapi.json")


@pytest.fixture
def address(tmp_path):
    (tmp_path / "index.html").write_text("<title>Family Health Record</title>")
    code = f"import pathlib, backend.local as local; local.WEB_DIR = pathlib.Path({str(tmp_path)!r}); local.main()"
    env = {**os.environ, "PHR_DB_PATH": str(tmp_path / "phr.db"), "PHR_OPEN_BROWSER": "0"}
    with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True) as process:
        try:
            assert select.select([process.stdout], [], [], 20)[0], "the app did not say it was open"
            process.stdout.readline()
            yield re.search(r"http://\S+", process.stdout.readline())[0]
            process.send_signal(signal.SIGINT)
            process.wait(timeout=20)
        finally:
            process.kill()


def test_only_the_browser_it_opened_is_answered(address):
    base = address.split("/api/")[0]
    with httpx.Client(base_url=base) as stranger, httpx.Client(base_url=base, follow_redirects=True) as browser:
        assert {stranger.get(path).status_code for path in PATHS} == {403}
        assert stranger.get("/api/open?token=guess").status_code == 403
        assert "Family Health Record" in browser.get(address).text
        assert {browser.get(path).status_code for path in PATHS} == {200}
        assert stranger.get(address).status_code == 403
        assert {stranger.get(path).status_code for path in PATHS} == {403}


def test_the_opening_cookie_stays_in_this_browser_and_site(address):
    cookie = httpx.get(address).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
