from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import db

TRUE_VALUES = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    demo: bool
    db_path: Path | str
    launch_token: str | None = None
    recorded_ai: dict[int, dict[str, str]] | None = None
    web_dir: Path | None = None
    is_own_copy: bool = False


def _is_public_host() -> bool:
    return bool(os.getenv("VERCEL"))


def load_settings() -> Settings:
    demo = _is_public_host() or os.getenv("PHR_DEMO", "").strip().lower() in TRUE_VALUES
    if demo:
        from backend.demo import create_demo_database, recorded_ai

        return Settings(demo=True, db_path=f"file:{create_demo_database()}?mode=ro", recorded_ai=recorded_ai())
    return Settings(demo=False, db_path=Path(os.getenv("PHR_DB_PATH") or db.DB_PATH))
