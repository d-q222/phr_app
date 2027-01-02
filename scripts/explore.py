from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import traceback
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from itertools import product
from pathlib import Path

import uvicorn
from fastapi.routing import APIRoute
from starlette.types import ASGIApp, Receive, Scope, Send

import services
from backend.config import Settings
from backend.demo import create_demo_database
from backend.main import create_app
from backend.records import RECORD_TYPES, Field

ROOT = Path(__file__).resolve().parent.parent
NO_MODEL = "http://127.0.0.1:9"
LONG_WORD = "Pneumonoultramicroscopicsilicovolcanoconiosis"
LONG_ADDRESS = f"https://phr-app.local/{LONG_WORD}/{LONG_WORD}"
ODD = f"{LONG_ADDRESS} **bold** <b>tag</b> | a | b | \u202e\u6f22\u5b57 \U0001fa7a"
START_SECONDS = 20
PLANTED_TIME = "40s"
PLANTED = "planted on purpose"
FEWEST_PLACES = 20
PAGES = ROOT / "web" / "dist"
SERVER_RULE = "the server never fails"
FINISHES = "the run finishes"
RULES = {
    "everyPageFitsTheScreen",
    "nobodySeesAnotherPersonsRecords",
    "noBrokenWords",
    "everyPageFinishesLoading",
    "noConsoleErrors",
    "noUncaughtExceptions",
    "noUnhandledPromiseRejections",
    SERVER_RULE,
}
FAULTS = """
setInterval(() => {
  const content = document.querySelector("#content");
  if (!content || document.querySelector("#planted")) return;
  const fault = document.createElement("div");
  fault.id = "planted";
  fault.style.width = "3000px";
  const other = location.hash.startsWith("#/1/") ? "Albuterol inhaler" : "Lisinopril";
  fault.append(`${other} undefined`, Object.assign(document.createElement("p"), { textContent: "Loading" }));
  content.append(fault);
  console.error("planted");
  fetch("/api/planted");
  Promise.reject(new Error("planted"));
  setTimeout(() => { throw new Error("planted"); });
}, 100);
"""


def _hard_value(field: Field) -> object:
    if field.options:
        return field.options[-1]
    return {"date": date.today().isoformat(), "timestamp": date.today().isoformat(), "number": 7, "textarea": ODD}.get(field.kind, LONG_WORD)


def add_hard_records(path: Path) -> None:
    for person in services.list_people(db_path=path):
        for kind in RECORD_TYPES:
            services.create_item(kind.table, person["id"], {field.name: _hard_value(field) for field in kind.fields}, db_path=path)


def _watched(app: ASGIApp, failures: list[str]) -> ASGIApp:
    async def watch(scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await app(scope, receive, send)
        except Exception:
            failures.append(traceback.format_exc())
            raise

    return watch


def _planted_failure() -> None:
    raise RuntimeError(PLANTED)


def _pages_with_faults(folder: Path) -> Path:
    pages = folder / "pages"
    shutil.copytree(PAGES, pages)
    (pages / "assets" / "planted.js").write_text(FAULTS, encoding="utf-8")
    index = pages / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("</head>", '<script defer src="/assets/planted.js"></script></head>'), encoding="utf-8")
    return pages


@contextmanager
def running_app(path: Path, pages: Path, *, has_faults: bool) -> Iterator[tuple[str, list[str]]]:
    failures: list[str] = []
    app = create_app(Settings(demo=False, db_path=path, web_dir=pages))
    if has_faults:
        app.router.routes.insert(0, APIRoute("/api/planted", _planted_failure))
    server = uvicorn.Server(uvicorn.Config(_watched(app, failures), host="127.0.0.1", port=0, log_config=None, log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + START_SECONDS
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise SystemExit("The app did not start.")
        time.sleep(0.05)
    stopped_by: list[Exception] = []
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/", failures
    except Exception as error:
        stopped_by.append(error)
        raise
    finally:
        server.handle_exit(signal.SIGTERM, None)
        thread.join(START_SECONDS)
        for error, failure in product(stopped_by, failures):
            error.add_note(f"The server said:\n{failure}")


def _bombadil(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["npx", "--no-install", "bombadil", *words], cwd=ROOT / "web", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False
    )


def _said(action: object) -> str:
    if not isinstance(action, dict):
        return str(action)
    [(kind, what)] = action.items()
    marks = what.get("fingerprint") or {} if isinstance(what, dict) else {}
    name = marks.get("accessibleName") or marks.get("textContent") or marks.get("tag")
    return f"{kind} {name or json.dumps(what, ensure_ascii=False)}"[:90]


def read_trace(lines: Iterable[str]) -> tuple[dict[str, str], int, set[str]]:
    found: dict[str, str] = {}
    places: set[str] = set()
    trail: list[str] = []
    for line in lines:
        state = json.loads(line)
        if stopped := state.get("error"):
            if stopped["kind"] != "time_limit":
                found[FINISHES] = json.dumps(stopped)
            continue
        about = state["metadata"]
        where = about["state"]["url"].partition("#")[2] or "/"
        places.add("/".join(where.split("/")[:3]))
        trail.append(_said(about["action"]))
        for broken in about["violations"]:
            values = {item["name"]: item["value"] for item in about["snapshots"]}
            width = values["window"]["inner"]["width"]
            found.setdefault(
                broken["name"], f"at {where}, {width}px wide, step {state['index']}\n      saw  {values['page']}\n      did  {' > '.join(trail[-5:])}"
            )
    return found, len(trail), places


def explore(out: Path, limit: str, *, has_faults: bool) -> tuple[dict[str, str], int, set[str]]:
    out.mkdir(parents=True)
    trace = out / "trace"
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        path = create_demo_database(folder)
        add_hard_records(path)
        pages = _pages_with_faults(folder) if has_faults else PAGES
        with running_app(path, pages, has_faults=has_faults) as (address, failures):
            size = ["--width", "390", "--height", "844"]
            ran = _bombadil("browser", "test", "--headless", "--no-sandbox", "--time-limit", limit, *size, "--output-path", str(trace), address, "explore.ts")
    (out / "log.txt").write_text("\n".join([ran.stdout, *failures]), encoding="utf-8")
    if not trace.is_file():
        raise SystemExit(f"The clicking did not start:\n{ran.stdout}")
    told = _bombadil("trace", str(trace), "--json").stdout
    found, steps, places = read_trace(told.splitlines())
    if failures:
        found[SERVER_RULE] = failures[0]
    if ran.returncode and not found:
        found[FINISHES] = ran.stdout
    return found, steps, places


def problems(planted: dict[str, str], found: dict[str, str], steps: int, places: set[str]) -> list[str]:
    told = [f"a planted fault went unnoticed: {rule}" for rule in sorted(RULES - set(planted))]
    told += [f"{rule}\n      {detail}" for rule, detail in found.items()]
    if len(places) < FEWEST_PLACES:
        told.append(f"{steps} actions reached only {len(places)} pages, fewer than {FEWEST_PLACES}, so this run proves too little")
    return told


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--time", default="1m")
    parser.add_argument("--out", type=Path, default=ROOT / "proof" / "explore")
    options = parser.parse_args()
    if not (PAGES / "index.html").is_file():
        raise SystemExit("Build the pages first: npm run --prefix web build")
    os.environ["PHR_OLLAMA_URL"] = NO_MODEL
    shutil.rmtree(options.out, ignore_errors=True)
    with ThreadPoolExecutor() as pool:
        planted = pool.submit(explore, options.out / "planted", PLANTED_TIME, has_faults=True)
        real = pool.submit(explore, options.out / "real", options.time, has_faults=False)
        found, steps, places = real.result()
        told = problems(planted.result()[0], found, steps, places)
    print(f"{steps} random actions on {len(places)} pages")
    for problem in told:
        print(f"FAIL  {problem}")
    if told:
        print(f"Look at it: npx --prefix web bombadil browser inspect {options.out / 'real' / 'trace'}")
        return 1
    print(f"every planted fault was noticed, and the app broke none of the {len(RULES)} rules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
