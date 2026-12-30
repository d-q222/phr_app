"""Serve the whole app to one desktop window: ``python -m backend.desktop``, started by ``desktop/main.js``.

Any program on this computer can reach a local port, so the launcher makes up a token, sends it on
standard input, and adds it to each request its own window makes. Nothing else can read a record.
The server answers with its port on standard output and stops when standard input closes, so it
never outlives the window, even one that crashed.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from dataclasses import replace
from pathlib import Path

import uvicorn

from backend.config import load_settings
from backend.main import create_app

SHORTEST_TOKEN = 32
WEB_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


def main() -> None:
    token = sys.stdin.readline().strip()
    if len(token) < SHORTEST_TOKEN:
        raise SystemExit("Start this from the desktop app: it needs a launch token on standard input.")
    web_dir = Path(os.getenv("PHR_WEB_DIR") or WEB_DIR)
    app = create_app(replace(load_settings(), launch_token=token, web_dir=web_dir))
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))

        def stop_with_the_window() -> None:
            sys.stdin.read()
            server.should_exit = True

        threading.Thread(target=stop_with_the_window, daemon=True).start()
        print(json.dumps({"port": listener.getsockname()[1]}), flush=True)
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
