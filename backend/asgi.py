"""Server entry point: ``uvicorn backend.asgi:app``. Kept apart so importing the app factory opens nothing."""

from backend.main import create_app

app = create_app()
