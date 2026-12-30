"""Write the API's OpenAPI schema, the single source for the web client's types."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.main import create_app  # noqa: E402


def main() -> None:
    schema = create_app(Settings(demo=False, db_path=Path(tempfile.gettempdir()) / "unused.db")).openapi()
    (ROOT / "web" / "openapi.json").write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
