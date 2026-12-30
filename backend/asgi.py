"""Server entry point: ``uvicorn backend.asgi:app``. Kept apart so importing the app factory opens nothing."""

import os

from backend.main import create_app

app = create_app()
if app.state.settings.demo:
    os.environ["AI_REPLAY"] = "1"  # the demo shows recorded AI text and never calls a provider
