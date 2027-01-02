from __future__ import annotations

import json

import explore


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
