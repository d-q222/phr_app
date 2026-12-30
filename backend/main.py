from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import db
import services
from backend.config import Settings, load_settings
from backend.schemas import PersonCreate, PersonOut


def _db_path(request: Request) -> Path | str:
    return request.app.state.settings.db_path


DbPath = Annotated[Path | str, Depends(_db_path)]
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
DEMO_READ_ONLY = "This public demo uses fictional records and is read-only."

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "demo": request.app.state.settings.demo}


@router.get("/people", response_model=list[PersonOut])
def list_people(db_path: DbPath):
    return services.list_people(db_path=db_path)


@router.get("/people/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db_path: DbPath):
    person = services.get_person(person_id, db_path=db_path)
    if person is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return person


@router.post("/people", response_model=PersonOut, status_code=201)
def create_person(body: PersonCreate, db_path: DbPath):
    person_id = services.create_person(body.model_dump(), db_path=db_path)
    return services.get_person(person_id, db_path=db_path)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Family Health Record API", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.settings = settings
    if not settings.demo:
        db.init_db(settings.db_path)

    @app.middleware("http")
    async def keep_demo_read_only(request: Request, call_next):
        if settings.demo and request.method not in READ_METHODS:
            return JSONResponse({"detail": DEMO_READ_ONLY}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    return app
