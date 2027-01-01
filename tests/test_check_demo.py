from __future__ import annotations

import json

import pytest

from scripts import check_demo

PAGE = b'<meta name="version" content="new"><link href="/assets/app.css"><div id="root"></div><script src="/assets/app.js"></script>'


PROOF = check_demo.HELD_UP + b'<code data-version="new">'


def _site(monkeypatch, lost=(), *, streamlit=True, proof=PROOF):
    def call(path, body=None):
        if path in lost:
            return 404, b"", set()
        replies = {
            "/": PAGE,
            "/proof.html": proof,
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


@pytest.mark.parametrize("proof", [b"", PROOF.replace(b"new", b"old"), PROOF.replace(check_demo.HELD_UP, b"Do not trust this version yet")])
def test_a_demo_without_proof_of_the_version_it_shows_fails(monkeypatch, proof):
    _site(monkeypatch, proof=proof)
    [problem] = check_demo.problems("")
    assert "held up" in problem
