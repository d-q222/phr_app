from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scripts import check_demo

PAGE = b'<meta name="version" content="new"><link href="/assets/app.css"><div id="root"></div><script src="/assets/app.js"></script>'


PROOF = check_demo.HELD_UP + b'<code data-version="new">'
FAMILY = json.dumps([{"id": 1, "name": name} for name in check_demo.FAMILY]).encode()


def _site(monkeypatch, lost=(), *, streamlit=True, proof=PROOF, shared=b"[]"):
    def call(path, body=None):
        if path in lost:
            return 404, b"", set()
        replies = {
            "/": PAGE,
            "/proof.html": proof,
            "/api/people": json.dumps([{"id": 1, "name": name} for name in check_demo.FAMILY]).encode(),
            "/api/health": b'{"demo": true}',
            "/api/try": json.dumps({"allergen": check_demo.TRIED}).encode(),
            "/api/people/1/records/allergies": shared,
            "/api/people/1/chat": b'{"text": "Lisinopril"}',
        }
        status = 403 if path == "/api/people" and body else 201 if path == "/api/try" else 200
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


def test_a_demo_where_changes_cannot_be_tried_or_reach_everyone_fails(monkeypatch):
    _site(monkeypatch, lost=("/api/try",))
    assert check_demo.problems("") == ["a visitor cannot try a change: 404"]
    _site(monkeypatch, shared=check_demo.TRIED.encode())
    assert check_demo.problems("") == ["a change one visitor tried is shown to everyone"]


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


@pytest.mark.parametrize(
    ("path", "answer", "says"),
    [
        ("/api/health", (200, b'{"demo": false}'), "it does not say it is a demo"),
        ("/api/health", (500, b'{"demo": true}'), "it does not say it is a demo"),
        ("/", (200, b"<p>Something else</p>"), "the page does not open: 200"),
        ("/", (500, PAGE), "the page does not open: 500"),
        ("/api/people", (500, b"[]"), "the fictional family is not shown: 500"),
        ("/api/people", (500, FAMILY), "the fictional family is not shown: 500"),
        ("/api/people", (200, b'[{"id": 1, "name": "Someone Real"}]'), "the fictional family is not shown: 200"),
        ("/api/people", (200, FAMILY), "it let a visitor add a person: 200"),
        ("/api/people/1/chat", (200, b'{"text": "I cannot tell."}'), "a question is not answered from the records: 200"),
        ("/api/people/1/chat", (500, b'{"text": "Lisinopril"}'), "a question is not answered from the records: 500"),
    ],
)
def test_a_demo_that_answers_wrongly_fails(monkeypatch, path, answer, says):
    _site(monkeypatch)
    right = check_demo.call
    monkeypatch.setattr(check_demo, "call", lambda asked, body=None: (*answer, check_demo.NEEDED_HEADERS) if asked == path else right(asked, body))
    assert says in check_demo.problems("")


@pytest.mark.parametrize(("bad_looks", "failed"), [(0, 0), (1, 0), (4, 0), (5, 1)])
def test_a_demo_gets_a_minute_to_come_up_and_then_fails_the_check(monkeypatch, capsys, bad_looks, failed):
    looks, waited = [], []

    def look(version):
        looks.append(version)
        return ["it is down"] if len(looks) <= bad_looks else []

    monkeypatch.setattr(check_demo, "problems", look)
    monkeypatch.setattr(check_demo.time, "sleep", waited.append)
    monkeypatch.setattr(check_demo.sys, "argv", ["check_demo.py", "abc"])
    assert check_demo.main() == failed
    assert set(looks) == {"abc"}
    assert (sum(waited) > 30) == (bad_looks >= 4)
    assert ("it is down" in capsys.readouterr().out) == bool(failed)


SAYS = {"/refused": (403, b"no"), "/health": (200, b"ok\n"), "/starting": (200, b"starting")}


class _Answers(BaseHTTPRequestHandler):
    def answer(self):
        sent = self.rfile.read(int(self.headers["Content-Length"] or 0))
        status, said = SAYS.get(self.path, (200, self.command.encode() + sent))
        self.send_response(status)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    do_GET = do_POST = answer

    def log_message(self, *_words):
        pass


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    with HTTPServer(("127.0.0.1", 0), _Answers) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(check_demo, "DEMO", address)
        yield address
        server.shutdown()


def test_a_page_a_change_and_a_refusal_are_each_read_as_they_came(site):
    assert check_demo.call("/page")[:2] == (200, b"GET")
    assert check_demo.call("/page", {"name": "Someone"})[:2] == (200, b'POST{"name": "Someone"}')
    assert check_demo.call("/refused")[:2] == (403, b"no")
    assert all("x-frame-options" in check_demo.call(path)[2] for path in ("/page", "/refused"))


@pytest.mark.parametrize(("address", "is_up"), [("{}/health", True), ("{}/starting", False), ("http://127.0.0.1:9/health", False)])
def test_the_older_demo_is_up_only_when_it_says_so(site, monkeypatch, address, is_up):
    monkeypatch.setattr(check_demo, "STREAMLIT_HEALTH", address.format(site))
    assert check_demo.is_streamlit_up() is is_up
