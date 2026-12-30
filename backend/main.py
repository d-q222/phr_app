from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend.config import Settings, load_settings
from backend.database import get_db, make_session_factory
from backend.models import People
from backend.schemas import PersonCreate, PersonOut

DbSession = Annotated[Session, Depends(get_db)]
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
DEMO_READ_ONLY = "This public demo uses fictional records and is read-only."

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "demo": request.app.state.settings.demo}


@router.get("/people/count")
def get_people_count(db: DbSession) -> dict:
    return {"people_count": db.query(People).count()}


@router.get("/people", response_model=list[PersonOut])
def list_people(db: DbSession):
    return db.query(People).order_by(People.id).all()


@router.get("/people/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db: DbSession):
    person = db.get(People, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return person


@router.post("/people", response_model=PersonOut, status_code=201)
def create_person(body: PersonCreate, db: DbSession):
    new_person = People(**body.model_dump())
    db.add(new_person)
    db.commit()
    db.refresh(new_person)
    return new_person


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Family Health Record API", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.session_factory = make_session_factory(settings)

    @app.middleware("http")
    async def keep_demo_read_only(request: Request, call_next):
        if settings.demo and request.method not in READ_METHODS:
            return JSONResponse({"detail": DEMO_READ_ONLY}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    return app
