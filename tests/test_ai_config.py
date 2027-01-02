from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import ai_config

LOCAL = {"name": "gemma4:12b"}


class FakeOllama:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}"
        self.models = [LOCAL]
        self.reply = json.dumps({"message": {"content": "Hello."}}).encode()
        self.status = 200
        self.headers = {}
        self.asked = []


@pytest.fixture
def ollama(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            fake.asked.append((self.path, json.loads(body) if body else None))
            is_list = self.path == "/api/tags"
            self.send_response(200 if is_list else fake.status)
            for name, value in ({} if is_list else fake.headers).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(json.dumps({"models": fake.models}).encode() if is_list else fake.reply)

        do_GET = _answer
        do_POST = _answer

        def log_message(self, *_args):
            return

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        fake = FakeOllama(server.server_port)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        monkeypatch.setattr(ai_config, "OLLAMA_URL", fake.url)
        monkeypatch.setattr(ai_config, "AI_MODEL", "")
        yield fake
        server.shutdown()
        thread.join()


def test_the_local_model_is_asked_with_the_messages_given(ollama):
    assert ai_config.complete([{"role": "user", "content": "Hi"}]) == "Hello."
    path, body = ollama.asked[-1]
    assert path == "/api/chat"
    assert body["model"] == "gemma4:12b"
    assert body["messages"] == [{"role": "user", "content": "Hi"}]
    assert body["options"]["temperature"] == 0


@pytest.mark.parametrize(
    "address",
    [
        "https://example.com",
        "http://example.com:11434",
        "http://192.168.1.20:11434",
        "http://127.0.0.1.example.com:11434",
        "http://127.0.0.1@example.com:11434",
        "http://localhost.example.com",
        "http://0.0.0.0:11434",
        "file:///etc/hosts",
        "",
    ],
)
def test_no_other_computer_is_ever_asked(monkeypatch, address):
    def fail(*_args, **_kwargs):
        raise AssertionError("a connection was opened")

    monkeypatch.setattr(ai_config, "OLLAMA_URL", address)
    monkeypatch.setattr(ai_config._direct, "open", fail)
    with pytest.raises(ai_config.AIUnavailable, match="on this computer"):
        ai_config.complete([{"role": "user", "content": "Hi"}])


def test_a_proxy_setting_is_ignored(ollama, monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    assert ai_config.complete([]) == "Hello."


def test_a_redirect_is_not_followed(ollama):
    ollama.status = 307
    ollama.headers = {"Location": f"{ollama.url}/elsewhere"}
    with pytest.raises(ai_config.AIUnavailable):
        ai_config.complete([])
    assert "/elsewhere" not in [path for path, _ in ollama.asked]


@pytest.mark.parametrize("remote", [{"remote_host": "https://ollama.com"}, {"remote_model": "gemma4"}, {"name": "gemma4:12b-cloud"}, {"name": "gemma4:cloud"}])
def test_a_model_that_runs_elsewhere_is_never_chosen(ollama, monkeypatch, remote):
    ollama.models = [LOCAL | remote]
    monkeypatch.setattr(ai_config, "AI_MODEL", ollama.models[0]["name"])
    with pytest.raises(ai_config.AIUnavailable, match="ollama pull"):
        ai_config.complete([{"role": "user", "content": "Hi"}])
    assert [path for path, _ in ollama.asked] == ["/api/tags"]


def test_a_chosen_model_wins_and_a_missing_one_is_named(ollama, monkeypatch):
    ollama.models = [LOCAL, {"name": "other:1b"}]
    monkeypatch.setattr(ai_config, "AI_MODEL", "other:1b")
    assert ai_config.choose_model() == "other:1b"
    monkeypatch.setattr(ai_config, "AI_MODEL", "absent:1b")
    with pytest.raises(ai_config.AIUnavailable, match="ollama pull absent:1b"):
        ai_config.choose_model()


@pytest.mark.parametrize(
    "reply", [b"", b"not json", b"[]", b"[" * 100_000, b"{}", b'{"message": "text"}', b'{"message": {"content": "  "}}', b'{"message": {"content": 5}}']
)
def test_a_broken_reply_is_a_plain_problem(ollama, reply):
    ollama.reply = reply
    with pytest.raises(ai_config.AIUnavailable):
        ai_config.complete([])


def test_an_endless_reply_is_cut_off(ollama, monkeypatch):
    monkeypatch.setattr(ai_config, "RESPONSE_BYTE_LIMIT", 100)
    ollama.reply = b" " * 101
    with pytest.raises(ai_config.AIUnavailable, match="too much"):
        ai_config._ask_ollama("/api/chat", {}, 5)


def test_a_failure_or_no_server_is_a_plain_problem(ollama, monkeypatch):
    ollama.status = 500
    with pytest.raises(ai_config.AIUnavailable, match="did not answer"):
        ai_config.complete([])
    monkeypatch.setattr(ai_config, "OLLAMA_URL", "http://127.0.0.1:9")
    with pytest.raises(ai_config.AIUnavailable, match="did not answer"):
        ai_config.complete([])


def test_the_whole_answer_is_asked_for_at_once_and_without_the_thinking(ollama):
    ai_config.complete([{"role": "user", "content": "Hi"}])
    body = ollama.asked[-1][1]
    assert (body["stream"], body["think"]) == (False, False)
