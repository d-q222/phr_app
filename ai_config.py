from __future__ import annotations

import http.client
import json
import os
import re
import urllib.error
import urllib.request
from ipaddress import ip_address
from urllib.parse import urlsplit

OLLAMA_URL = os.getenv("PHR_OLLAMA_URL", "http://127.0.0.1:11434")
AI_MODEL = os.getenv("PHR_AI_MODEL", "").strip()
PREFERRED_MODELS = ("gemma4:12b", "qwen3:4b-instruct-2507-q4_K_M", "qwen3.5:4b", "gemma3:4b")
SUGGESTED_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
REPLY_TOKENS = 700
CONTEXT_TOKENS = 12_288
LOOK_SECONDS = 3
ANSWER_SECONDS = 180
RESPONSE_BYTE_LIMIT = 5_000_000


class AIUnavailable(Exception):
    pass


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs) -> None:
        return None


_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


def _is_this_computer(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        return parts.scheme == "http" and (host == "localhost" or ip_address(host).is_loopback)
    except ValueError:
        return False


def _ask_ollama(path: str, body: dict | None, seconds: float) -> dict:
    if not _is_this_computer(OLLAMA_URL):
        raise AIUnavailable("PHR_OLLAMA_URL must be an address on this computer, so records never leave it.")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{OLLAMA_URL.rstrip('/')}{path}", data, {"Content-Type": "application/json"})
    try:
        with _direct.open(request, timeout=seconds) as response:
            raw = response.read(RESPONSE_BYTE_LIMIT + 1)
        if len(raw) > RESPONSE_BYTE_LIMIT:
            raise AIUnavailable("The local model sent too much.")
        answer = json.loads(raw)
    except (OSError, http.client.HTTPException) as error:
        if isinstance(error, urllib.error.HTTPError):
            error.close()
        raise AIUnavailable("The local model did not answer. Check that Ollama is running.") from error
    except (ValueError, RecursionError) as error:
        raise AIUnavailable("The local model sent something unreadable.") from error
    if not isinstance(answer, dict):
        raise AIUnavailable("The local model sent something unreadable.")
    return answer


def _runs_here(model: dict) -> bool:
    is_remote = model.get("remote_host") or model.get("remote_model") or re.search(r"[:-]cloud$", str(model.get("name") or ""))
    return bool(model.get("name")) and not is_remote


def installed_models() -> list[str]:
    models = _ask_ollama("/api/tags", None, LOOK_SECONDS).get("models")
    return [model["name"] for model in models or [] if isinstance(model, dict) and _runs_here(model)]


def choose_model() -> str:
    installed = installed_models()
    wanted = (AI_MODEL,) if AI_MODEL else PREFERRED_MODELS
    chosen = next((name for name in wanted if name in installed), None)
    if chosen is None:
        raise AIUnavailable(f"No model is installed for this app. Run: ollama pull {AI_MODEL or SUGGESTED_MODEL}")
    return chosen


def complete(messages: list[dict]) -> str:
    options = {"temperature": 0, "num_ctx": CONTEXT_TOKENS, "num_predict": REPLY_TOKENS}
    body = {"model": choose_model(), "messages": messages, "stream": False, "think": False, "options": options}
    message = _ask_ollama("/api/chat", body, ANSWER_SECONDS).get("message")
    text = message.get("content") if isinstance(message, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise AIUnavailable("The local model sent an empty answer.")
    return text
