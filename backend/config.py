"""Runtime settings, read once at startup.

``PHR_DEMO`` marks a public deployment. It serves the fictional sample family read-only and never
resolves the path of a real database, so a hosted copy has nothing private to leak and nowhere for
a visitor to type health information.
"""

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
    launch_token: str | None = None  # when set, every request must carry it (backend/desktop.py)
    recorded_ai: dict[int, dict[str, str]] | None = None  # the demo's AI answers; it never calls a provider
    web_dir: Path | None = None  # the built web client, when this server hands it out too


def _is_public_host() -> bool:
    """Vercel sets VERCEL on every build and function; a hosted copy is always the demo."""
    return bool(os.getenv("VERCEL"))


def load_settings() -> Settings:
    demo = _is_public_host() or os.getenv("PHR_DEMO", "").strip().lower() in TRUE_VALUES
    if demo:
        from backend.demo import create_demo_database, recorded_ai

        # SQLite itself refuses writes to a database opened this way.
        return Settings(demo=True, db_path=f"file:{create_demo_database()}?mode=ro", recorded_ai=recorded_ai())
    return Settings(demo=False, db_path=Path(os.getenv("PHR_DB_PATH") or db.DB_PATH))
