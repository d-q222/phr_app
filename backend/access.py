"""Who is asking, and whose records they may see.

A profile password is a lock on a shared family computer, not an account. Unlocking puts the profile in
this browser's session, held in memory: it ends after a quiet spell, when the password changes, and when
the app stops. ``OpenPerson`` is the only way a route reaches one person's records.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi import Path as InPath

import db
import security
import services

COOKIE = "phr_session"
IDLE_SECONDS = 15 * 60
LIFETIME_SECONDS = 8 * 60 * 60
MAX_TRIES = 5
WAIT_SECONDS = 30


@dataclass
class _Session:
    started: float
    seen: float
    # Profile id to the password hash it was unlocked with, so a new password locks it everywhere.
    unlocked: dict[int, str] = field(default_factory=dict)


class Sessions:
    """Unlocked profiles per browser. The wall clock is used because others stop while a laptop sleeps."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._guard = threading.Lock()
        self._sessions: dict[str, _Session] = {}
        self._tries: dict[int, list[float]] = {}

    def _live(self, token: str | None, in_use: bool = True) -> _Session | None:
        now = self._clock()
        self._sessions = {
            key: session
            for key, session in self._sessions.items()
            if 0 <= now - session.seen < IDLE_SECONDS and 0 <= now - session.started < LIFETIME_SECONDS
        }
        session = self._sessions.get(token or "")
        if session and in_use:
            session.seen = now
        return session

    def is_unlocked(self, token: str | None, person: dict, in_use: bool = True) -> bool:
        with self._guard:
            session = self._live(token, in_use)
            unlocked_with = session.unlocked.get(int(person["id"])) if session else None
        return unlocked_with is not None and unlocked_with == person.get("profile_password_hash")

    def unlock(self, token: str | None, person: dict) -> str:
        """Record the unlock under a new token, so one planted or seen earlier gains nothing."""
        with self._guard:
            session = self._live(token) or _Session(self._clock(), self._clock())
            self._sessions.pop(token or "", None)
            session.unlocked[int(person["id"])] = person["profile_password_hash"]
            token = secrets.token_urlsafe(32)
            self._sessions[token] = session
            self._tries.pop(int(person["id"]), None)
        return token

    def lock(self, token: str | None, person_id: int) -> None:
        with self._guard:
            session = self._live(token)
            if session:
                session.unlocked.pop(person_id, None)

    def may_try(self, person_id: int) -> bool:
        """Count a password attempt before it is checked, so parallel guesses cannot slip past."""
        with self._guard:
            now = self._clock()
            recent = [tried for tried in self._tries.get(person_id, []) if 0 <= now - tried < WAIT_SECONDS]
            if len(recent) >= MAX_TRIES:
                return False
            self._tries[person_id] = [*recent, now]
            return True


def db_path(request: Request) -> Path | str:
    return request.app.state.settings.db_path


DbPath = Annotated[Path | str, Depends(db_path)]


def is_locked(request: Request, person: dict, in_use: bool = True) -> bool:
    if not person.get("profile_password_enabled"):
        return False
    return not request.app.state.sessions.is_unlocked(request.cookies.get(COOKIE), person, in_use)


def everyone(path: Path | str) -> list[dict]:
    with db.limit_access(None):
        return services.list_people(db_path=path)


def find_person(person_id: Annotated[int, InPath(ge=1, le=2**31 - 1)], path: DbPath) -> dict:
    """The profile row whether or not it is locked. Only for deciding access, never for returning."""
    with db.limit_access(None):
        person = services.get_person(person_id, db_path=path)
    if person is None:
        raise HTTPException(404, "Not found")
    return person


FoundPerson = Annotated[dict, Depends(find_person)]


async def open_person(request: Request, person: FoundPerson) -> AsyncIterator[dict]:
    """Allow this request one profile's records, if this browser has it unlocked."""
    if is_locked(request, person):
        raise HTTPException(423, "This profile is locked")
    # Async, so that the limit is set in the request's own context, where the route will see it.
    with db.limit_access({int(person["id"])}):
        yield person


OpenPerson = Annotated[dict, Depends(open_person)]


async def open_everyone(request: Request, path: DbPath) -> AsyncIterator[None]:
    """Allow records of every profile at once, which a single locked profile rules out."""
    if any(is_locked(request, person) for person in everyone(path)):
        raise HTTPException(423, "Unlock every protected profile first")
    with db.limit_access(None):
        yield


def try_password(request: Request, response: Response, person: dict, password: str) -> None:
    sessions = request.app.state.sessions
    if not sessions.may_try(int(person["id"])):
        raise HTTPException(429, "Too many attempts. Wait 30 seconds and try again.")
    if not security.verify_password(password, person.get("profile_password_hash") or ""):
        raise HTTPException(403, "Incorrect password")
    token = sessions.unlock(request.cookies.get(COOKIE), person)
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/api")
