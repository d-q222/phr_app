from __future__ import annotations

import argparse
import json
import shutil
import sys
import tomllib
from datetime import UTC, datetime
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "docs/promises.toml"
JOBS = {
    "python": "Lint and every server test",
    "postgres": "Every server test on PostgreSQL",
    "web": "Every page test and the build",
    "start": "A fresh install, used in a real browser",
    "dependencies": "Known security holes in packages",
    "prove": "Breaking the app on purpose",
    "guard": "Whether this change weakened a check",
}
PICTURES = {
    "alex-dashboard": "Home",
    "body-1280": "The body",
    "alex-results": "Results",
    "alex-healthy": "Stay healthy",
    "folder": "A visit's folder",
    "emergency-card": "Emergency card",
    "phone-dashboard": "Home on a phone",
    "locked": "A locked profile",
}
STYLE = """
:root { color-scheme: light dark; --ink: light-dark(#1a2233, #edf0f5); --quiet: light-dark(#59637a, #a7b1c2); --ground: light-dark(#fff, #161b26);
  --line: light-dark(#dfe3eb, #343e51); --good: light-dark(#17663c, #93dcb0); --bad: light-dark(#b3201c, #ffaaa2); --tint: light-dark(#e6f3ff, #20324a); }
* { box-sizing: border-box; }
body { max-width: 62rem; margin: 0 auto; padding: 2.5rem 1.25rem 5rem; color: var(--ink); background: var(--ground); font: 1.0625rem/1.5 system-ui, sans-serif; }
h1 { max-width: 20ch; margin: 0 0 .75rem; font-size: clamp(2rem, 6vw, 3.25rem); line-height: 1.08; letter-spacing: -.02em; text-wrap: balance; }
h2 { margin: 3rem 0 .75rem; font-size: 1.375rem; } h3 { margin: 1.75rem 0 .25rem; font-size: 1.0625rem; }
p { max-width: 42rem; margin: .5rem 0; } a { color: inherit; } .quiet, small { color: var(--quiet); } .bad { color: var(--bad); } .good { color: var(--good); }
ul { margin: 0; padding: 0; list-style: none; } li { padding: .75rem 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.verdict { padding: 2rem; border-radius: 14px; background: var(--tint); } .verdict.is-bad { border: 2px solid var(--bad); background: none; }
.promise { display: grid; grid-template-columns: minmax(0, 1fr) max-content; gap: .125rem 1.5rem; } .promise small { grid-column: 1; } .promise b { grid-area: 1 / 2; }
.pictures { display: grid; grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr)); gap: 1.25rem; } .pictures li { padding: 0; border: 0; }
.pictures img { display: block; width: 100%; height: 11rem; border: 1px solid var(--line); border-radius: 8px; object-fit: cover; object-position: top; }
summary { cursor: pointer; }
"""


def read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gather(folder: Path, results: dict[str, str], commit: str) -> dict:
    prove, guard, walk = read(folder / "prove/prove.json"), read(folder / "guard/guard.json"), read(folder / "walkthrough/steps.json")
    book = tomllib.loads(LEDGER.read_text(encoding="utf-8"))
    shown = {promise["id"]: promise for promise in prove.get("promises", [])}
    problems = [f"{words}: {results.get(job, 'did not run')}" for job, words in JOBS.items() if results.get(job) != "success"]
    problems += [
        f"The {name} results are not about this version"
        for name, found in (("deliberate breaks", prove), ("weakened checks", guard))
        if found.get("commit") != commit
    ]
    problems += [item for item in (prove.get("problem"), *guard.get("problems", [])) if item]
    promises = []
    for promise in book["promise"]:
        found = shown.get(promise["id"], {"breaks": [], "tests": 0, "problems": ["it was not checked"]})
        wrong = [*found["problems"], *(f"not seen in the browser: {step}" for step in promise.get("steps", []) if step not in walk.get("passed", []))]
        promises.append(
            {**found, "id": promise["id"], "area": promise["area"], "says": promise["says"], "steps": len(promise.get("steps", [])), "problems": wrong}
        )
        problems += [f"Did not hold up: {promise['says']} ({reason})" for reason in wrong]
    return {
        "commit": commit,
        "problems": problems,
        "promises": promises,
        "results": results,
        "steps": len(walk.get("passed", [])),
        "tests": prove.get("tests_passed", 0),
        "mutants": prove.get("mutants", []),
        "guard": guard,
        "unproven": [item["says"] for item in book["unproven"]],
    }


def count(number: int, one: str, many: str | None = None) -> str:
    return f"{number:,} {one if number == 1 else many or f'{one}s'}"


def headline(found: dict) -> tuple[str, str]:
    if found["problems"]:
        return "Do not trust this version yet", f"{count(len(found['problems']), 'check')} did not pass."
    breaks = [item for promise in found["promises"] for item in promise["breaks"]]
    caught = sum(item["state"] == "caught" for item in found["mutants"])
    random = (
        f" It also made {count(len(found['mutants']), 'small random break')} in the new code, and the tests noticed {caught}."
        if found["mutants"]
        else " No small random break was possible in what changed."
    )
    return (
        "Every promise held up on this version",
        f"{count(len(breaks), 'time')}, GitHub broke the app on purpose to see whether the checks would notice. They noticed every time.{random}",
    )


def _promise(promise: dict) -> str:
    ways = count(promise["tests"], "test") + (f" and {count(promise['steps'], 'browser step')}" if promise["steps"] else "")
    breaks = "".join(f"<li>{'Noticed' if item['caught'] else 'MISSED'}: {escape(item['what'])}</li>" for item in promise["breaks"])
    reasons = "".join(f'<small class="bad">{escape(reason)}</small>' for reason in promise["problems"])
    mark = '<b class="bad">Did not hold up</b>' if promise["problems"] else '<b class="good">Held up</b>'
    return f'<li class="promise"><span>{escape(promise["says"])}</span>{mark}{reasons}<small><details><summary>{ways}</summary><ul>{breaks}</ul></details></small></li>'


def _by_reason(weakened: list[dict]) -> dict[str, dict[str, list[str]]]:
    grouped: dict[str, dict[str, list[str]]] = {}
    for item in weakened:
        grouped.setdefault(item["why"] or "no reason was given", {}).setdefault(item["where"], []).append(item["what"])
    return grouped


def _eye(found: dict) -> list[str]:
    lines = []
    for why, places in _by_reason(found["guard"].get("weakened", [])).items():
        rows = "".join(f"<li>{escape(where)}<br><small>{escape('; '.join(what))}</small></li>" for where, what in places.items())
        named = escape(next(iter(places))) if len(places) == 1 else count(len(places), "place")
        lines.append(
            f"<strong>{named}</strong><br>{escape(why[:1].upper() + why[1:])}<details><summary><small>What changed</small></summary><ul>{rows}</ul></details>"
        )
    if nothing := found["guard"].get("no_promise"):
        lines.append(f"The app changed without touching a promise: {escape(nothing)}")
    return lines


def _about(found: dict) -> str:
    says = [promise["says"] for promise in found["promises"] if promise["id"] in found["guard"].get("about", [])]
    rows = f"<ul>{''.join(f'<li>{escape(line)}</li>' for line in says)}</ul>"
    return f"<details><summary>About {count(len(says), 'promise')}</summary>{rows}</details>" if says else ""


def page(found: dict, run: str, folder: Path) -> str:
    title, words = headline(found)
    listed = "".join(f"<li class='bad'>{escape(problem)}</li>" for problem in found["problems"])
    areas = list(dict.fromkeys(promise["area"] for promise in found["promises"]))
    promises = "".join(f"<h3>{escape(area)}</h3><ul>{''.join(_promise(item) for item in found['promises'] if item['area'] == area)}</ul>" for area in areas)
    eye = _eye(found)
    jobs = "".join(
        f"<li class='promise'><span>{words}</span><b class='{'good' if found['results'].get(job) == 'success' else 'bad'}'>{'passed' if found['results'].get(job) == 'success' else escape(found['results'].get(job, 'did not run'))}</b></li>"
        for job, words in JOBS.items()
    )
    missed = [item for item in found["mutants"] if item["state"] != "caught"]
    pictures = "".join(
        f'<li><a href="proof/{name}.png"><img src="proof/{name}.png" alt="{words}" loading="lazy">{words}</a></li>'
        for name, words in PICTURES.items()
        if (folder / f"{name}.png").is_file()
    )
    sections = [
        (
            "What changed",
            f"<ul>{''.join(f'<li>{escape(title)}</li>' for title in found['guard'].get('titles', [])) or '<li>Not known</li>'}</ul>" + _about(found),
        ),
        (
            "Worth your eye",
            f"<p>This version changed what counts as passing. These are the reasons given.</p><ul>{''.join(f'<li>{line}</li>' for line in eye)}</ul>"
            if eye
            else "<p>Nothing. No check was loosened, removed or switched off.</p>",
        ),
        ("What the app promises", promises),
        ("What nobody has checked", f"<ul>{''.join(f'<li>{escape(says)}</li>' for says in found['unproven'])}</ul>"),
        ("How it looks", f'<ul class="pictures">{pictures}</ul>' if pictures else "<p>No pictures were taken.</p>"),
        ("What ran", f"<ul>{jobs}</ul><p>{count(found['tests'], 'server test')} passed, and {count(found['steps'], 'step')} in a real browser.</p>"),
    ]
    if missed:
        rows = "".join(
            f"<li>{escape(item['file'])}, line {item['line']}: {escape(item['was'].strip())} became {escape(item['text'].strip() or 'nothing')}</li>"
            for item in missed
        )
        sections.append(
            (
                "Random breaks the tests did not notice",
                f"<details><summary>{count(len(missed), 'break')}, for whoever works on the code</summary><ul>{rows}</ul></details>",
            )
        )
    body = "".join(f"<section><h2>{heading}</h2>{content}</section>" for heading, content in sections)
    when = datetime.now(UTC).strftime("%B %-d, %Y at %H:%M UTC")
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><link rel="icon" href="/favicon.svg"><title>{title}</title><style>{STYLE}</style>'
        f'<header class="verdict{" is-bad" if found["problems"] else ""}"><h1>{title}</h1><p>{escape(words)}</p>{f"<ul>{listed}</ul>" if listed else ""}'
        f'<p class="quiet">Version <code data-version="{escape(found["commit"])}">{escape(found["commit"][:7])}</code>, checked {when}. '
        f'GitHub wrote this page after running everything itself. <a href="{escape(run)}">See the run</a></p></header>{body}</html>\n'
    )


def summary(found: dict) -> str:
    title, words = headline(found)
    eye = [f"- `{item['where']}`: {item['what']}. Reason given: {item['why'] or 'none'}" for item in found["guard"].get("weakened", [])]
    lines = [f"# {title}", words, *(f"- {problem}" for problem in found["problems"]), "## Worth your eye", *(eye or ["Nothing was loosened."]), "## Promises"]
    return "\n".join([*lines, *(f"- {'Did not hold up' if promise['problems'] else 'Held up'}: {promise['says']}" for promise in found["promises"])]) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--results", type=json.loads, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--summary", type=Path)
    options = parser.parse_args()
    found = gather(options.folder, {job: outcome["result"] for job, outcome in options.results.items()}, options.commit)
    (options.out / "proof").mkdir(parents=True, exist_ok=True)
    for name in PICTURES:
        if (picture := options.folder / f"walkthrough/{name}.png").is_file():
            shutil.copy2(picture, options.out / f"proof/{name}.png")
    (options.out / "proof.html").write_text(page(found, options.run, options.out / "proof"), encoding="utf-8")
    if options.summary:
        with options.summary.open("a", encoding="utf-8") as file:
            file.write(summary(found))
    print(headline(found)[0], *found["problems"], sep="\n")
    return bool(found["problems"])


if __name__ == "__main__":
    sys.exit(main())
