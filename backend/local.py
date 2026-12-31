from __future__ import annotations

import os
import secrets
import socket
import webbrowser
from dataclasses import replace
from pathlib import Path

import uvicorn

from backend.config import load_settings
from backend.main import OPEN_PATH, create_app

WEB_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


def main() -> None:
    if not (WEB_DIR / "index.html").is_file():
        raise SystemExit("The pages are not built yet. Start the app with ./start.command instead.")
    token = secrets.token_urlsafe(32)
    app = create_app(replace(load_settings(), launch_token=token, web_dir=WEB_DIR))
    with socket.create_server(("127.0.0.1", 0)) as listener:
        address = f"http://127.0.0.1:{listener.getsockname()[1]}{OPEN_PATH}?token={token}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        is_open = os.getenv("PHR_OPEN_BROWSER", "1") != "0" and webbrowser.open(address)
        print("Family Health Record is open in your browser." if is_open else f"Open this address once: {address}", flush=True)
        print("Press Ctrl+C here to close it.", flush=True)
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
