"""The desktop server answers only the window that started it, and stops with it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx2 as httpx
import pytest

from backend.main import LAUNCH_HEADER

TOKEN = "t" * 43
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def start(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<title>Family Health Record</title>")
    env = {**os.environ, "PHR_DB_PATH": str(tmp_path / "phr.db"), "PHR_WEB_DIR": str(tmp_path / "web")}
    started = []

    def run(token):
        pipe = subprocess.PIPE
        process = subprocess.Popen(
            [sys.executable, "-m", "backend.desktop"], cwd=ROOT, env=env, stdin=pipe, stdout=pipe, stderr=pipe, text=True
        )
        started.append(process)
        process.stdin.write(f"{token}\n")
        process.stdin.flush()
        return process

    yield run
    for process in started:
        process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


def test_only_the_window_that_started_it_is_answered(start):
    process = start(TOKEN)
    port = json.loads(process.stdout.readline())["port"]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
        for path in ("/", "/api/health", "/api/people", "/api/docs"):
            assert client.get(path).status_code == 403
            assert client.get(path, headers={LAUNCH_HEADER: "t" * 42}).status_code == 403
            assert client.get(path, headers={LAUNCH_HEADER: TOKEN}).status_code == 200
        assert "Family Health Record" in client.get("/", headers={LAUNCH_HEADER: TOKEN}).text
    process.stdin.close()
    assert process.wait(timeout=10) == 0


def test_it_will_not_start_without_a_token(start, tmp_path):
    process = start("")
    assert process.wait(timeout=20) != 0
    assert "launch token" in process.stderr.read()
    assert not (tmp_path / "phr.db").exists()
