from __future__ import annotations

import asyncio
import json
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import replace
from typing import Annotated, Any, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ValidationError
from pydantic import Field as Limit

from backend.config import Settings

PATH = "/api/try"
A_RECORD = re.compile(r"/api/people/\d+/records/[a-z_]+(/\d+)?")
MOST_CHANGES = 30
MOST_BYTES = 200_000
TOO_MANY = f"The demo keeps {MOST_CHANGES} changes. Reload the page to start again."
TOO_LONG = "That is too much text for the demo."
NO_LONGER_FIT = "Your changes no longer fit the demo. Reload the page to start again."
PASSED_ON = ("content-type", "content-disposition")

router = APIRouter()


class Step(BaseModel):
    method: Literal["GET", "POST", "PATCH", "DELETE"]
    path: Annotated[str, Limit(pattern=r"^/api/", max_length=2_000)]
    body: dict[str, Any] | None = None

    def changes_a_record(self) -> bool:
        return self.method != "GET" and bool(A_RECORD.fullmatch(self.path))


class Tryout(BaseModel):
    changes: list[Step]
    then: Step


async def _ask(app: FastAPI, step: Step) -> Response:
    path, _, query = step.path.partition("?")
    parts = [{"type": "http.request", "body": json.dumps(step.body).encode() if step.body is not None else b"", "more_body": False}]
    sent: list[Any] = []

    async def receive() -> Any:
        return parts.pop() if parts else await asyncio.Event().wait()

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": step.method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")],
        "client": None,
        "server": None,
    }
    await app(scope, receive, send)
    headers = {name.decode(): value.decode("latin-1") for name, value in sent[0]["headers"] if name.decode() in PASSED_ON}
    return Response(b"".join(message.get("body", b"") for message in sent[1:]), sent[0]["status"], headers)


async def _read(request: Request) -> Tryout:
    if len(raw := await request.body()) > MOST_BYTES:
        raise HTTPException(413, TOO_LONG)
    try:
        asked = Tryout.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, NO_LONGER_FIT) from None
    if not all(step.changes_a_record() for step in asked.changes):
        raise HTTPException(403, NO_LONGER_FIT)
    if len(asked.changes) + asked.then.changes_a_record() > MOST_CHANGES:
        raise HTTPException(422, TOO_MANY)
    return asked


@router.post(PATH, include_in_schema=False)
async def try_changes(request: Request) -> Response:
    from backend.main import create_app

    asked = await _read(request)
    settings: Settings = request.app.state.settings
    own_copy = f"file:try-{secrets.token_hex(16)}?mode=memory&cache=shared"
    with closing(sqlite3.connect(own_copy, uri=True)) as kept_open:
        with closing(sqlite3.connect(settings.db_path, uri=True)) as shared:
            shared.backup(kept_open)
        app = create_app(replace(settings, db_path=own_copy, is_own_copy=True, launch_token=None, web_dir=None))
        for step in asked.changes:
            if (await _ask(app, step)).status_code >= 300:
                raise HTTPException(409, NO_LONGER_FIT)
        return await _ask(app, asked.then)
