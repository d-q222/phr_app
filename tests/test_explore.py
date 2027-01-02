from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import warnings
from contextlib import closing, nullcontext
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

import explore
import pytest


def _state(index: int, where: str, action: object, *broken: str) -> str:
    snapshots = [{"name": "window", "value": {"inner": {"width": 390}}}, {"name": "page", "value": {"tooWide": 60}}]
    about = {"state": {"url": f"http://127.0.0.1:1/#{where}"}, "action": action, "snapshots": snapshots, "violations": [{"name": name} for name in broken]}
    return json.dumps({"index": index, "metadata": about})


def _clicked(name: str) -> dict:
    return {"Click": {"fingerprint": {"accessibleName": name}}}


def test_a_broken_rule_is_told_once_with_the_page_and_what_led_there():
    lines = [
        _state(0, "/1/visits", None),
        _state(1, "/1/visits/7", _clicked("Visits"), "everyPageFitsTheScreen"),
        _state(2, "/2/visits", "Back", "everyPageFitsTheScreen"),
        json.dumps({"action": None, "error": {"kind": "time_limit"}}),
    ]
    found, steps, places = explore.read_trace(lines)
    assert list(found) == ["everyPageFitsTheScreen"]
    assert "/1/visits/7, 390px wide, step 1" in found["everyPageFitsTheScreen"]
    assert "Click Visits" in found["everyPageFitsTheScreen"]
    assert (steps, places) == (3, {"/1/visits", "/2/visits"})


def test_a_broken_rule_shows_the_last_five_actions():
    clicks = [_state(number, "/1/visits", _clicked(f"button {number}")) for number in range(6)]
    found, *_ = explore.read_trace([*clicks, _state(6, "/1/visits", _clicked("button 6"), "noBrokenWords")])
    assert found["noBrokenWords"].endswith("did  " + " > ".join(f"Click button {number}" for number in range(2, 7)))


def test_a_run_that_dies_is_not_a_clean_run():
    found, steps, _ = explore.read_trace([_state(0, "/1/visits", None), json.dumps({"action": None, "error": {"kind": "browser_crashed"}})])
    assert "browser_crashed" in found[explore.FINISHES]
    assert steps == 1


def test_a_planted_fault_that_goes_unnoticed_fails_the_run():
    clean = ({}, 900, {str(number) for number in range(explore.FEWEST_PLACES)})
    everything = dict.fromkeys(explore.RULES, "seen")
    assert explore.problems(everything, *clean) == []
    for rule in explore.RULES:
        assert explore.problems({name: "seen" for name in everything if name != rule}, *clean) == [f"a planted fault went unnoticed: {rule}"]


def test_a_run_that_reaches_too_few_pages_fails():
    everything = dict.fromkeys(explore.RULES, "seen")
    [problem] = explore.problems(everything, {}, 900, {str(number) for number in range(explore.FEWEST_PLACES - 1)})
    assert "proves too little" in problem


two_copies_share_their_warning_settings = pytest.mark.filterwarnings("ignore::pydantic.warnings.UnsupportedFieldAttributeWarning")
PLACES = [f"/1/page{number}" for number in range(explore.FEWEST_PLACES)]


def _clicker(monkeypatch, tmp_path, *, notices: bool = True, breaks: bool = False, code: int = 0) -> list[str]:
    pages = tmp_path / "pages"
    (pages / "assets").mkdir(parents=True)
    (pages / "index.html").write_text("<html><head></head><body></body></html>")
    monkeypatch.setattr(explore, "PAGES", pages)
    monkeypatch.setenv("PHR_OLLAMA_URL", "")
    seen = []

    def clicker(*words: str) -> subprocess.CompletedProcess[str]:
        if words[0] == "trace":
            return subprocess.CompletedProcess(words, 0, Path(words[1]).read_text())
        served = HTTPConnection(urlsplit(words[-2]).netloc)

        def get(path: str) -> tuple[int, str]:
            served.request("GET", path)
            answer = served.getresponse()
            return answer.status, answer.read().decode()

        has_faults = "planted.js" in get("/")[1]
        names = {row["name"] for person in (1, 2) for row in json.loads(get(f"/api/people/{person}/records/medications")[1])}
        answer, _ = get("/api/planted")
        served.close()
        seen.append((has_faults, explore.LONG_WORD in names, answer))
        broken = sorted(explore.RULES - {explore.SERVER_RULE}) if has_faults and notices else ["noBrokenWords"] if breaks and not has_faults else []
        trace = Path(words[words.index("--output-path") + 1])
        trace.write_text("\n".join(_state(number, where, None, *broken) for number, where in enumerate(PLACES)))
        return subprocess.CompletedProcess(words, 0 if has_faults else code, "what the clicker printed")

    monkeypatch.setattr(explore, "_bombadil", clicker)
    monkeypatch.setattr(sys, "argv", ["explore.py", "--out", str(tmp_path / "out")])
    return seen


@pytest.mark.sqlite_only
@two_copies_share_their_warning_settings
def test_a_clean_run_passes_only_beside_a_copy_with_planted_faults(monkeypatch, tmp_path, capsys):
    seen = _clicker(monkeypatch, tmp_path)
    assert explore.main() == 0
    assert sorted(seen) == [(False, True, 404), (True, True, 500)]
    assert f"{len(PLACES)} random actions on {len(PLACES)} pages" in capsys.readouterr().out
    assert explore.PLANTED in (tmp_path / "out/planted/log.txt").read_text()
    assert explore.PLANTED not in (tmp_path / "out/real/log.txt").read_text()


@pytest.mark.sqlite_only
@two_copies_share_their_warning_settings
@pytest.mark.parametrize(
    ("how", "says"),
    [
        ({"notices": False}, "a planted fault went unnoticed: everyPageFitsTheScreen"),
        ({"breaks": True}, "noBrokenWords"),
        ({"code": 3}, "what the clicker printed"),
    ],
)
def test_a_blind_clicker_a_broken_rule_or_a_crash_fails_the_run(monkeypatch, tmp_path, capsys, how, says):
    _clicker(monkeypatch, tmp_path, **how)
    assert explore.main() == 1
    assert says in capsys.readouterr().out


@pytest.mark.sqlite_only
@two_copies_share_their_warning_settings
def test_a_copy_still_answers_when_the_other_one_turns_its_warnings_back_on(monkeypatch, tmp_path):
    _clicker(monkeypatch, tmp_path)
    monkeypatch.setattr(warnings, "catch_warnings", nullcontext)
    monkeypatch.setattr(warnings, "simplefilter", lambda *_, **__: None)
    assert explore.main() == 0


@pytest.mark.sqlite_only
def test_a_run_that_stops_shows_what_the_server_said(monkeypatch, tmp_path):
    _clicker(monkeypatch, tmp_path)
    path = explore.create_demo_database(tmp_path)
    with (
        pytest.raises(json.JSONDecodeError) as stopped,
        explore.running_app(path, explore.PAGES, has_faults=True) as (address, _),
        closing(HTTPConnection(urlsplit(address).netloc)) as served,
    ):
        served.request("GET", "/api/planted")
        json.loads(served.getresponse().read())
    assert explore.PLANTED in "".join(stopped.value.__notes__)


@pytest.mark.sqlite_only
def test_the_copy_being_clicked_saves_changes_like_the_real_app(monkeypatch, tmp_path):
    _clicker(monkeypatch, tmp_path)
    path = explore.create_demo_database(tmp_path)
    with explore.running_app(path, explore.PAGES, has_faults=False) as (address, _), closing(HTTPConnection(urlsplit(address).netloc)) as served:
        served.request("POST", "/api/people/1/records/medications", json.dumps({"name": "Saved here"}), {"Content-Type": "application/json"})
        answer = served.getresponse()
        assert (answer.status, answer.read() != b"") == (201, True)
    assert "Saved here" in {row["name"] for row in explore.services.list_items("medications", 1, db_path=path)}


def test_nothing_runs_before_the_pages_are_built(monkeypatch, tmp_path):
    monkeypatch.setattr(explore, "PAGES", tmp_path)
    monkeypatch.setattr(sys, "argv", ["explore.py"])
    with pytest.raises(SystemExit, match="Build the pages first"):
        explore.main()


def test_what_was_clicked_is_named_by_its_words_then_its_tag():
    assert explore._said("Back") == "Back"
    assert explore._said({"Click": {"fingerprint": {"textContent": "Save", "tag": "BUTTON"}}}) == "Click Save"
    assert explore._said({"Click": {"fingerprint": {"tag": "BUTTON"}}}) == "Click BUTTON"
    assert explore._said({"Wait": None}) == "Wait null"
    assert len(explore._said(_clicked("x" * 200))) == 90


@pytest.mark.parametrize(("seconds", "stuck_for"), [(0, 0.5), (20, 0)])
def test_an_app_that_hangs_or_dies_while_starting_stops_the_run(monkeypatch, tmp_path, seconds, stuck_for):
    monkeypatch.setattr(explore, "START_SECONDS", seconds)
    monkeypatch.setattr(explore.uvicorn.Server, "run", lambda _: time.sleep(stuck_for))
    began = time.monotonic()
    with pytest.raises(SystemExit, match="did not start"), explore.running_app(tmp_path / "phr.db", tmp_path, has_faults=False):
        pass
    assert time.monotonic() - began < 15


def test_the_clicker_is_called_in_the_web_folder_and_heard(monkeypatch, tmp_path):
    stand_in = tmp_path / "npx"
    stand_in.write_text('#!/bin/sh\necho "$PWD $*"\necho trouble >&2\nexit 3\n')
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    ran = explore._bombadil("trace", "here")
    assert ran.stdout.splitlines() == [f"{explore.ROOT / 'web'} --no-install bombadil trace here", "trouble"]
    assert ran.returncode == 3


def test_an_app_that_hangs_does_not_keep_the_run_open(monkeypatch, tmp_path):
    monkeypatch.setattr(explore, "START_SECONDS", 0)
    monkeypatch.setattr(explore.uvicorn.Server, "run", lambda _: time.sleep(0.5))
    before = set(threading.enumerate())
    with pytest.raises(SystemExit, match="did not start"), explore.running_app(tmp_path / "phr.db", tmp_path, has_faults=False):
        pass
    assert [thread.daemon for thread in set(threading.enumerate()) - before] == [True]


def test_every_copy_gets_an_address_of_its_own(monkeypatch, tmp_path):
    _clicker(monkeypatch, tmp_path)
    with (
        explore.running_app(tmp_path / "one.db", explore.PAGES, has_faults=False) as (one, _),
        explore.running_app(tmp_path / "two.db", explore.PAGES, has_faults=False) as (two, _),
    ):
        assert one != two
