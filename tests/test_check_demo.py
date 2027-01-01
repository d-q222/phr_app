from __future__ import annotations

import json

import pytest

from scripts import check_demo

PAGE = b'<meta name="version" content="new"><link href="/assets/app.css"><div id="root"></div><script src="/assets/app.js"></script>'


def _site(monkeypatch, lost=(), *, streamlit=True):
    def call(path, body=None):
        if path in lost:
            return 404, b"", set()
        replies = {
            "/": PAGE,
            "/api/people": json.dumps([{"id": 1, "name": name} for name in check_demo.FAMILY]).encode(),
            "/api/health": b'{"demo": true}',
            "/api/people/1/chat": b'{"text": "Lisinopril"}',
        }
        status = 403 if path == "/api/people" and body else 200
        return status, replies.get(path, b""), check_demo.NEEDED_HEADERS

    monkeypatch.setattr(check_demo, "call", call)
    monkeypatch.setattr(check_demo, "is_streamlit_up", lambda: streamlit)


def test_a_whole_demo_passes(monkeypatch):
    _site(monkeypatch)
    assert check_demo.problems("") == []


@pytest.mark.parametrize("name", ["/assets/app.js", "/assets/app.css"])
def test_a_demo_whose_files_are_missing_fails(monkeypatch, name):
    _site(monkeypatch, lost=(name,))
    [problem] = check_demo.problems("")
    assert name in problem


def test_a_streamlit_demo_that_is_down_fails(monkeypatch):
    _site(monkeypatch, streamlit=False)
    assert check_demo.problems("") == ["the older Streamlit demo is down"]


def test_a_demo_that_still_serves_the_version_before_fails(monkeypatch):
    _site(monkeypatch)
    assert check_demo.problems("new") == []
    [problem] = check_demo.problems("newer")
    assert "newer" in problem
