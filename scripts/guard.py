from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import symtable
import sys
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

LEDGER = "docs/promises.toml"
JUDGES = re.compile(
    r"^(\.github/|scripts/(guard|prove|proof_page|explore|check_\w+|verify|lock|deploy_demo)\.|tests/fixtures/|docs/promises\.toml$"
    r"|web/(walkthrough\.mjs|explore\.ts|readable\.js|tsconfig[\w.]*|vite\.config\.\w+|vitest[\w.]*|knip\.json|package\.json)$|web/src/test-[\w.]+$)"
    r"|(^|/)(conftest\.py|(AGENTS|CLAUDE)\.md|pyproject\.toml|\.?pytest\.(ini|toml)|tox\.ini|setup\.cfg|\.?ruff\.toml|ty\.toml|\.coveragerc|\.gitattributes|\.gitignore|\.ignore|\.shellcheckrc|\.?oxlintrc\.json)$"
)
TESTS = re.compile(r"^(tests/.*\.py|web/src/.*\.test\.tsx?|web/walkthrough\.mjs)$")
NOT_APP = re.compile(
    r"^(tests/|docs/|\.claude/|\.codex/|uv\.lock$|requirements[\w-]*\.txt$|web/package-lock\.json$|web/src/.*\.test\.tsx?$)|\.md$|(^|/)LICENSE"
)
OFF_SWITCH = re.compile(
    r"(?i:# ?(?:ruff: ?)?noqa)|type: ?ignore|ty: ?ignore|pragma: ?no cover|pytest\.(?:skip|xfail|importorskip|exit)|mark\.(?:skip|xfail)\w*|sqlite_only|SkipTest|unittest\.skip"
    r"|getattr\(pytest|PYTEST_\w+|sys\.modules|\b(?:test|it|describe)\.(?:skip|only|todo|fails)|\bskip: ?true"
    r"|^(?:vi\.|before(?:Each|All)|after(?:Each|All))|oxlint-disable|eslint-disable|@ts-(?:ignore|expect-error|nocheck)|\|\| true\b|continue-on-error|collect_ignore|--deselect",
    re.MULTILINE,
)
QUOTED = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"")
A_FUNCTION = re.compile(r"@|(?:async )?def |class ")
RUNS_BY_ITSELF = re.compile(r"^@.*autouse|^(?:async )?def (?:pytest_|setup_|teardown_|setUpModule|tearDownModule)", re.MULTILINE)
REACHES_OUT = re.compile(r"^(?:__test__|pytestmark|pytest_plugins|collect_ignore\w*)\b|MonkeyPatch|setattr\(|globals\(|vars\(|fixture\(")
WEB_TEST = re.compile(r'^(?:test(?:\.each\(.*?\]\))?\("((?:\\.|[^"\\])+)"|  "([^"]+)": async)', re.MULTILINE | re.DOTALL)
WEB_IMPORT = re.compile(r'^import\b([^;"]*?)(?:from )?("[^"]+");\n', re.MULTILINE)
WEB_SHARED = re.compile(r"^(?:export )?(?:async )?(?:const|let|function|type|class) (\w+)", re.MULTILINE)
SHARED = "what its tests share"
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


@dataclass(frozen=True)
class Part:
    text: str
    rows: tuple[str, ...] = ()
    is_import: bool = False


def _names(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Tuple | ast.List):
        return [name for item in target.elts for name in _names(item)]
    return [target.id] if isinstance(target, ast.Name) else [SHARED]


def _without_rows(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> Part:
    rows: list[str] = []
    for mark in node.decorator_list:
        if isinstance(mark, ast.Call) and ast.unparse(mark.func) == "pytest.mark.parametrize" and len(mark.args) > 1:
            cases = mark.args[1]
            if isinstance(cases, ast.List | ast.Tuple):
                rows += [ast.unparse(case) for case in cases.elts]
                cases.elts = []
    while node.body and isinstance(node.body[-1], ast.Assert):
        rows.append(ast.unparse(node.body.pop()))
    return Part(ast.unparse(node), tuple(rows))


def _value(node: ast.stmt, names: list[str], chosen: set[str]) -> Part:
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.List) and set(names) <= chosen:
        rows = tuple(ast.unparse(item) for item in node.value.elts)
        node.value.elts = []
        return Part(ast.unparse(node), rows)
    return Part(ast.unparse(node))


def python_parts(text: str) -> dict[str, list[Part]]:
    found: dict[str, list[Part]] = defaultdict(list)
    chosen = set(re.findall(r'parametrize\((?:"[^"]*"|\([^)]*\)), (\w+)[,)]', text))
    for node in ast.parse(text).body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            start = f"from {'.' * node.level}{node.module or ''} " if isinstance(node, ast.ImportFrom) else ""
            for item in node.names:
                found[item.asname or item.name.split(".")[0]].append(Part(f"{start}import {item.name}", is_import=True))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found[node.name].append(_without_rows(node))
        else:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            names = [name for target in targets for name in _names(target)] or [SHARED]
            part = _value(node, names, chosen)
            for name in names:
                found[name].append(part)
    return found


def _up_to_next(starts: list[re.Match[str]], text: str) -> Iterator[tuple[re.Match[str], int]]:
    marks = [*(start.start() for start in starts), len(text)]
    return zip(starts, marks[1:], strict=True)


def _share(found: dict[str, list[Part]], text: str) -> None:
    for names, module in WEB_IMPORT.findall(text):
        for name in re.findall(r"[^,{}]+", names):
            if words := name.split():
                found[words[-1]].append(Part(f"{' '.join(words)} from {module}", is_import=True))
        if not names.strip():
            found[SHARED].append(Part(module))
    text = WEB_IMPORT.sub("", text)
    starts = [*WEB_SHARED.finditer(text)]
    if loose := text[: starts[0].start() if starts else len(text)].split():
        found[SHARED].append(Part(" ".join(loose)))
    for start, end in _up_to_next(starts, text):
        found[start[1]].append(Part(" ".join(text[start.start() : end].split())))


def web_parts(text: str) -> dict[str, list[Part]]:
    found: dict[str, list[Part]] = defaultdict(list)
    starts = [*WEB_TEST.finditer(text)]
    between = [text[: starts[0].start() if starts else len(text)]]
    for start, end in _up_to_next(starts, text):
        whole = text[start.start() : end]
        last = "\n  },\n" if start[2] else "\n});\n"
        close = whole.find(last)
        stop = close + len(last) if close >= 0 else len(whole)
        found[start[1] or start[2]].append(Part(" ".join(whole[:stop].split())))
        between.append(whole[stop:])
    _share(found, "".join(between))
    return found


def names_used(text: str) -> set[str]:
    used = {item.arg for node in ast.walk(ast.parse(text)) if isinstance(node, ast.arguments) for item in (*node.args, *node.kwonlyargs)}
    tables = [symtable.symtable(text, "tests", "exec")]
    while tables:
        table = tables.pop()
        tables += table.get_children()
        used |= {symbol.get_name() for symbol in table.get_symbols() if symbol.is_global() or (table.get_type() == "module" and symbol.is_referenced())}
    return used


def _is_kept(before: list[Part], after: list[Part]) -> bool:
    return [part.text for part in before] == [part.text for part in after] and all(
        not Counter(old.rows) - Counter(new.rows) for old, new in zip(before, after, strict=True)
    )


def _acts_alone(text: str) -> bool:
    return bool(RUNS_BY_ITSELF.search(text) if A_FUNCTION.match(text) else REACHES_OUT.search(QUOTED.sub("''", text)))


def weakened_tests(file: str, before: str, after: str) -> Iterator[Finding]:
    parts = python_parts if file.endswith(".py") else web_parts
    old, new = parts(before), parts(after) if after else {}
    used = names_used(before) if before and file.endswith(".py") else set()
    for name, was in old.items():
        if name not in new:
            if not all(part.is_import for part in was):
                yield Finding(f"{file}::{name}", "this test, or something tests share, is gone")
        elif not _is_kept(was, new[name]):
            yield Finding(f"{file}::{name}", "this test, or something tests share, was edited")
    for name in new.keys() - old.keys():
        if name == SHARED or any(_acts_alone(part.text) for part in new[name]):
            yield Finding(f"{file}::{name}", "this is new and acts on tests that were already here")
        elif name in used and not all(part.is_import for part in new[name]):
            yield Finding(f"{file}::{name}", "this is new and takes the place of something tests already used")
    if not before and file.endswith(".py") and not re.search(r"(^|/)test_\w+\.py$", file):
        yield Finding(file, "this is new code that tests share")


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
    files = git("-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", start, head).splitlines()
    said = git("log", "--format=%B", f"{start}..{head}")
    found: list[Finding] = []
    for file in files:
        before, after = text_at(start, file), text_at(head, file)
        if file == LEDGER:
            found += changed_promises(before, after)
        elif JUDGES.search(file) and (before or not file.startswith("tests/fixtures/")):
            found.append(Finding(file, f"this file decides what passes, and it {'changed' if before else 'is new'}"))
        if TESTS.search(file) and not (JUDGES.search(file) and not before):
            found += weakened_tests(file, before, after)
        if file != "scripts/guard.py" and not file.startswith("docs/") and (before or not TESTS.search(file)):
            found += new_off_switches(file, before, after)
    reasons = {match["where"]: match["why"] for match in REASON.finditer(said)}
    old, book = ({promise["id"]: promise for promise in tomllib.loads(text_at(commit, LEDGER)).get("promise", [])} for commit in (start, head))
    claims = [match["name"] for match in CLAIM.finditer(said)]
    about = sorted({name for name in claims if name in book} | {name for name, promise in book.items() if old.get(name) != promise})
    problems = [f"there is no promise called {name}" for name in claims if name not in book and not name.startswith("none because ")]
    nothing = next((name for name in claims if name.startswith("none because ")), None)
    if any(not NOT_APP.search(file) and not JUDGES.search(file) for file in files) and not about and not nothing:
        problems.append("the app changed, but no commit says which promise it is about. Add a line: Promise: <id>")
    shown = [asdict(item) | {"why": next((why for where, why in reasons.items() if where == item.where), None)} for item in found]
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
