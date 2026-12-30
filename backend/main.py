from __future__ import annotations

import hmac
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import db
import security
import services
import validation
from backend import records, reports, transfer
from backend.access import (
    COOKIE,
    DbPath,
    FoundPerson,
    OpenPerson,
    Sessions,
    everyone,
    is_locked,
    try_password,
)
from backend.config import Settings, load_settings
from backend.records import PERSON_LABELS, new_problems, refuse
from backend.schemas import NewPassword, Password, PersonEdit, PersonIn, PersonOut

READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# These compute an answer from the fictional records and store nothing.
DEMO_REPORTS = ("/insights", "/chat")
OPEN_PATH = "/api/open"
DEMO_READ_ONLY = "This public demo uses fictional records and is read-only."

router = APIRouter(prefix="/api")


def _person_out(person: dict, locked: bool) -> PersonOut:
    if locked:
        hint = person.get("profile_password_hint")
        return PersonOut(id=person["id"], name="Protected profile", has_password=True, locked=True, password_hint=hint)
    return PersonOut(**person, has_password=bool(person.get("profile_password_enabled")))


@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "demo": request.app.state.settings.demo}


@router.get("/people")
def list_people(request: Request, db_path: DbPath, in_use: bool = True) -> list[PersonOut]:
    """Every profile. ``in_use=false`` only looks, so a page nobody is using does not hold a profile open."""
    people = [_person_out(person, is_locked(request, person, in_use)) for person in everyone(db_path)]
    # By name, but a locked profile's place in that order would give its name away.
    return sorted(people, key=lambda person: (person.locked, person.id if person.locked else 0))


@router.post("/people", status_code=201)
def create_person(body: PersonIn, db_path: DbPath) -> PersonOut:
    data = body.model_dump()
    refuse(validation.validate_person(data), PERSON_LABELS)
    person_id = services.create_person(data, db_path=db_path)
    with db.limit_access({person_id}):
        return _person_out(services.get_person(person_id, db_path=db_path), locked=False)


@router.get("/people/{person_id}")
def get_person(person: OpenPerson) -> PersonOut:
    return _person_out(person, locked=False)


@router.patch("/people/{person_id}")
def update_person(body: PersonEdit, person: OpenPerson, db_path: DbPath) -> PersonOut:
    data = body.model_dump(exclude_unset=True)
    refuse(new_problems(validation.validate_person, person, data, PERSON_LABELS), PERSON_LABELS)
    services.update_person(person["id"], data, db_path=db_path)
    return _person_out(services.get_person(person["id"], db_path=db_path), locked=False)


@router.delete("/people/{person_id}", status_code=204)
def delete_person(person: OpenPerson, db_path: DbPath) -> None:
    services.delete_person(person["id"], db_path=db_path)


@router.post("/people/{person_id}/unlock")
def unlock_person(body: Password, request: Request, response: Response, person: FoundPerson) -> PersonOut:
    if person.get("profile_password_enabled"):
        try_password(request, response, person, body.password)
    return _person_out(person, locked=False)


@router.post("/people/{person_id}/lock", status_code=204)
def lock_person(request: Request, person: FoundPerson) -> None:
    request.app.state.sessions.lock(request.cookies.get(COOKIE), person["id"])


@router.put("/people/{person_id}/password", status_code=204)
def set_password(body: NewPassword, person: OpenPerson, db_path: DbPath) -> None:
    """Set or change the password. The profile is then locked in every browser, this one included."""
    protection = {
        "profile_password_enabled": 1,
        "profile_password_hash": security.hash_password(body.password),
        "profile_password_hint": body.hint,
    }
    services.update_person(person["id"], protection, db_path=db_path)


@router.delete("/people/{person_id}/password", status_code=204)
def remove_password(person: OpenPerson, db_path: DbPath) -> None:
    protection = {"profile_password_enabled": 0, "profile_password_hash": None, "profile_password_hint": None}
    services.update_person(person["id"], protection, db_path=db_path)


def _answer(status: int, message: str):
    return lambda _request, _error: JSONResponse({"detail": message}, status_code=status)


async def _refuse_malformed(_request: Request, error: RequestValidationError) -> JSONResponse:
    """The same shape as a refused form. The default answer repeats the input, which may not be valid JSON."""
    problems = [{"field": str(item["loc"][-1]), "message": item["msg"]} for item in error.errors()]
    return JSONResponse({"detail": problems}, status_code=422)


def _is_from_another_site(request: Request) -> bool:
    """Another web page can send a form here, but the browser says which site it came from."""
    origin = request.headers.get("origin")
    return origin is not None and urlsplit(origin).netloc != request.headers.get("host")


class Opened:
    def __init__(self, token: str) -> None:
        self._token: str | None = token
        self._cookie = secrets.token_urlsafe(32)

    @staticmethod
    def _name(request: Request) -> str:
        return f"phr_opened_{request.url.port}"

    def holds(self, request: Request) -> bool:
        return hmac.compare_digest(request.cookies.get(self._name(request), "").encode(), self._cookie.encode())

    def enter(self, request: Request, token: str = "") -> Response:
        if self._token is None or not hmac.compare_digest(token.encode(), self._token.encode()):
            return JSONResponse({"detail": "This address works once. Start the app again."}, status_code=403)
        self._token = None
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(self._name(request), self._cookie, httponly=True, samesite="strict", path="/")
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Family Health Record API", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.sessions = Sessions()
    if settings.launch_token:
        opened = Opened(settings.launch_token)
        app.add_api_route(OPEN_PATH, opened.enter, include_in_schema=False)
    if not settings.demo:
        db.init_db(settings.db_path)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if settings.launch_token and request.url.path != OPEN_PATH and not opened.holds(request):
            return JSONResponse({"detail": "Open this from the Family Health Record app"}, status_code=403)
        if request.method not in READ_METHODS:
            if settings.demo and not request.url.path.endswith(DEMO_REPORTS):
                return JSONResponse({"detail": DEMO_READ_ONLY}, status_code=403)
            if _is_from_another_site(request):
                return JSONResponse({"detail": "Requests from other sites are refused"}, status_code=403)
        with db.limit_access(()):  # nobody's records, until a route asks through backend.access
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    if not settings.demo:
        # A web page can point its own name at this machine. Its requests still carry that name.
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_exception_handler(db.RecordNotFound, _answer(404, "Not found"))
    app.add_exception_handler(db.RecordRejected, _answer(422, "The database refused this record"))
    app.add_exception_handler(db.DatabaseBusyError, _answer(503, "The database is busy. Try again."))
    app.add_exception_handler(RequestValidationError, _refuse_malformed)
    for error in (OverflowError, UnicodeEncodeError):
        app.add_exception_handler(error, _answer(422, "This text or number cannot be stored. Nothing was changed."))
    for part in (router, records.router, reports.router, transfer.router):
        app.include_router(part)
    if settings.web_dir:
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True))
    return app
