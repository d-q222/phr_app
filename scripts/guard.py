from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

LEDGER = "docs/promises.toml"
JUDGES = re.compile(
    r"^(\.github/|scripts/(guard|prove|proof_page|check_\w+|verify|lock|deploy_demo)\.|pyproject\.toml$|conftest\.py$|tests/(conftest\.py|AGENTS\.md|fixtures/.*)$|docs/promises\.toml$"
    r"|web/(walkthrough\.mjs|readable\.js|tsconfig[\w.]*|vite\.config\.\w+|vitest[\w.]*|knip\.json|\.oxlintrc\.json|package\.json)$|web/src/test-[\w.]+$)"
)
TESTS = re.compile(r"^(tests/.*\.py|web/src/.*\.test\.tsx?|web/walkthrough\.mjs)$")
APP = re.compile(r"^(?!tests/|scripts/|docs/|conftest)(.*\.py|web/src/(?!.*\.test\.)(?!test-).*\.(tsx?|css))$")
OFF_SWITCH = re.compile(
    r"# ?noqa|type: ?ignore|ty: ?ignore|pragma: ?no cover|pytest\.(?:skip|xfail|importorskip)|mark\.(?:skip|xfail)\w*|unittest\.skip|\b(?:test|it|describe)\.(?:skip|only|todo|fails)"
    r"|oxlint-disable|eslint-disable|@ts-(?:ignore|expect-error|nocheck)|\|\| true\b|continue-on-error|collect_ignore|--deselect"
)
WEB_CHECK = re.compile(r"\bexpect\(|\bcheck\(")
WEB_TEST = re.compile(r'^(?:test(?:\.each\(.*?\]\))?\("((?:\\.|[^"\\])+)"|  "([^"]+)": async)', re.MULTILINE | re.DOTALL)
REASON = re.compile(r"^Check change: (?P<where>\S.*?) because (?P<why>\S.{14,})$", re.MULTILINE)
CLAIM = re.compile(r"^Promise: (?P<name>none because \S.{14,}|[a-z0-9-]+)$", re.MULTILINE)


@dataclass(frozen=True)
class Finding:
    where: str
    what: str


def git(*words: str) -> str:
    return subprocess.run(["git", *words], capture_output=True, text=True, check=True).stdout


def text_at(commit: str, file: str) -> str:
    done = subprocess.run(["git", "show", f"{commit}:{file}"], capture_output=True, check=False)
    return done.stdout.decode(errors="replace") if done.returncode == 0 else ""


def _is_check(node: ast.AST) -> bool:
    if isinstance(node, ast.Assert):
        return True
    return isinstance(node, ast.withitem) and "raises" in ast.unparse(node.context_expr)


def checks_in(file: str, text: str) -> dict[str, Counter[str]]:
    if not text:
        return {}
    if file.endswith(".py"):
        found: dict[str, Counter[str]] = {}
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(node.value, ast.Dict | ast.List | ast.Tuple | ast.Set):
                rows = zip(node.value.keys, node.value.values, strict=True) if isinstance(node.value, ast.Dict) else ((None, item) for item in node.value.elts)
                name = ast.unparse(node.target if isinstance(node, ast.AnnAssign) else node.targets[0])
                found.setdefault(name, Counter()).update(f"row {ast.unparse(key) if key else ''} {ast.unparse(item)}" for key, item in rows)
            if isinstance(node, ast.FunctionDef):
                cases = Counter(f"case {ast.unparse(item)}" for mark in node.decorator_list for item in _cases(mark))
                checks = Counter(ast.unparse(part) for part in ast.walk(node) if _is_check(part)) + cases
                if checks or node.name.startswith("test_"):
                    found.setdefault(node.name, Counter()).update(checks)
        return found
    starts = [*WEB_TEST.finditer(text)]
    ends = [start.start() for start in starts[1:]] + [len(text)] * bool(starts)
    return {
        start[1] or start[2]: Counter(start[0].splitlines()) + Counter(line.strip() for line in text[start.end() : end].splitlines() if WEB_CHECK.search(line))
        for start, end in zip(starts, ends, strict=True)
    }


def _cases(mark: ast.expr) -> list[ast.expr]:
    if isinstance(mark, ast.Call) and "parametrize" in ast.unparse(mark.func) and len(mark.args) > 1 and isinstance(mark.args[1], ast.List | ast.Tuple):
        return mark.args[1].elts
    return []


def weakened_tests(file: str, before: str, after: str) -> Iterator[Finding]:
    old, new = checks_in(file, before), checks_in(file, after)
    for name, checks in old.items():
        if name not in new:
            yield Finding(f"{file}::{name}", "this test, or what its tests share, is gone")
        elif lost := checks - new[name]:
            first = next(iter(lost))
            yield Finding(f"{file}::{name}", f"{lost.total()} of its checks went or changed, such as: {first[:110]}")


def new_off_switches(file: str, before: str, after: str) -> Iterator[Finding]:
    for switch, count in (Counter(OFF_SWITCH.findall(after)) - Counter(OFF_SWITCH.findall(before))).items():
        yield Finding(file, f"{count} new way to switch a check off: {switch}")


def changed_promises(before: str, after: str) -> Iterator[Finding]:
    old, new = (tomllib.loads(text) if text else {} for text in (before, after))
    now = {promise["id"]: promise for promise in new.get("promise", [])}
    for promise in old.get("promise", []):
        if promise["id"] not in now:
            yield Finding(f"{LEDGER}::{promise['id']}", "this promise is gone")
            continue
        for part in ("says", "tests", "steps", "sabotage"):
            had, has = promise.get(part, []), now[promise["id"]].get(part, [])
            if (had != has) if part == "says" else any(item not in has for item in had):
                yield Finding(f"{LEDGER}::{promise['id']}", f"its {part} changed")
    still = [item["says"] for item in new.get("unproven", [])]
    for item in old.get("unproven", []):
        if item["says"] not in still:
            yield Finding(f"{LEDGER}::unproven", f"no longer listed as unproven: {item['says'][:80]}")


def review(base: str, head: str) -> dict:
    start = git("merge-base", base, head).strip()
    files = git("diff", "--name-only", "--no-renames", start, head).splitlines()
    said = git("log", "--format=%B", f"{start}..{head}")
    found: list[Finding] = []
    for file in files:
        before, after = text_at(start, file), text_at(head, file)
        if file == LEDGER:
            found += changed_promises(before, after)
        elif JUDGES.search(file) and (before or not file.startswith("tests/fixtures/")):
            found.append(Finding(file, f"this file decides what passes, and it {'changed' if before else 'is new'}"))
        if TESTS.search(file):
            found += weakened_tests(file, before, after)
        if file != "scripts/guard.py" and not file.startswith("docs/"):
            found += new_off_switches(file, before, after)
    reasons = {match["where"]: match["why"] for match in REASON.finditer(said)}
    old, book = ({promise["id"]: promise for promise in tomllib.loads(text_at(commit, LEDGER)).get("promise", [])} for commit in (start, head))
    claims = [match["name"] for match in CLAIM.finditer(said)]
    about = sorted({name for name in claims if name in book} | {name for name, promise in book.items() if old.get(name) != promise})
    problems = [f"there is no promise called {name}" for name in claims if name not in book and not name.startswith("none because ")]
    nothing = next((name for name in claims if name.startswith("none because ")), None)
    if any(APP.search(file) for file in files) and not about and not nothing:
        problems.append("the app changed, but no commit says which promise it is about. Add a line: Promise: <id>")
    shown = [asdict(item) | {"why": next((why for where, why in reasons.items() if where in {item.where, item.where.split("::")[0]}), None)} for item in found]
    problems += [
        f"{item['where']}: {item['what']}. Undo it, or add a line to a commit: Check change: {item['where']} because <reason>"
        for item in shown
        if not item["why"]
    ]
    titles = git("log", "--no-merges", "--format=%s", f"{start}..{head}").splitlines()
    return {"commit": git("rev-parse", head).strip(), "titles": titles, "about": about, "no_promise": nothing, "weakened": shown, "problems": problems}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    found = review(options.base, options.head)
    if options.out:
        options.out.mkdir(parents=True, exist_ok=True)
        (options.out / "guard.json").write_text(json.dumps(found, indent=1))
    print("\n".join(found["problems"]) or "no check was weakened without saying so")
    return bool(found["problems"])


if __name__ == "__main__":
    sys.exit(main())
