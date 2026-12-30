from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "web" / "openapi.json"


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        schema = create_app(Settings(demo=False, db_path=Path(folder) / "unused.db")).openapi()
    text = json.dumps(schema, indent=2) + "\n"
    if "--check" not in sys.argv:
        TARGET.write_text(text, encoding="utf-8")
    elif TARGET.read_text(encoding="utf-8") != text:
        raise SystemExit("web/openapi.json is out of date. Run: npm run --prefix web api:types")


if __name__ == "__main__":
    main()
