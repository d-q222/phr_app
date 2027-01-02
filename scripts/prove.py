from __future__ import annotations

import argparse
import ast
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
import tomllib
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from queue import SimpleQueue

ROOT = Path(__file__).resolve().parent.parent
LEDGER = "docs/promises.toml"
WALKTHROUGH = "web/walkthrough.mjs"
SAMPLE = 48
MAY_MISS = 20
MAY_MISS_ANYWHERE = 25
GIVES_NOTHING = re.compile(r"return(?: None(?:, None)*)?\s*")
SETTING = re.compile(r"\b(?:strict|exist_ok|missing_ok|parents|check|frozen|capture_output|text|indent)=$")
WORKERS = 4
LONGEST = 240
WORDS_OF_A_FAILURE = 1500
FEW = 12
AROUND = 10
CAUGHT = {"failed", "crashed", "slow"}
WHERE = re.compile(r"^(\S+?):\d+: ", re.MULTILINE)
WEB_WHERE = re.compile(r"/src/(\S+?):\d+:\d+")
NOT_MUTATED = re.compile(
    r"^(tests/|conftest|app\.py|backend/migrations/|scripts/(build_|record_|export_))|\.test\.tsx?$|/test-|^web/(?!src/)|schema\.ts$|\.d\.ts$"
)
SWAPS = {
    "<": "<=",
    "<=": "<",
    ">": ">=",
    ">=": ">",
    "==": "!=",
    "!=": "==",
    "+": "-",
    "-": "+",
    "and": "or",
    "or": "and",
    "True": "False",
    "False": "True",
    "not": "",
    "return": "return None if True else",
}
WEB_SWAPS = {
    " === ": " !== ",
    " !== ": " === ",
    " && ": " || ",
    " || ": " && ",
    " ?? ": " && ",
    " < ": " <= ",
    " > ": " >= ",
    " <= ": " < ",
    " >= ": " > ",
    " + ": " - ",
    " - ": " + ",
    "true": "false",
    "false": "true",
}
WEB_TOKEN = re.compile(
    r"""(?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|(?P<swap> (?:===|!==|&&|\|\||\?\?|<=|>=|[<>+-]) |\b(?:true|false)\b)"""
)


@dataclass(frozen=True)
class Mutant:
    file: str
    line: int
    start: int
    end: int
    text: str
    was: str
    is_near: bool = False


def git(*words: str) -> str:
    return subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def ledger(root: Path) -> dict:
    return tomllib.loads((root / LEDGER).read_text(encoding="utf-8"))


def names_in(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        return {node.name for node in ast.walk(ast.parse(text)) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")}
    if path.suffix == ".mjs":
        return set(re.findall(r'^  "([^"]+)": async', text, re.MULTILINE))
    return set(re.findall(r'^test\("((?:\\.|[^"\\])+)"', text, re.MULTILINE))


def reads_code(path: Path, test: str, broken: list[str]) -> bool:
    text = path.read_text(encoding="utf-8")
    nodes = [node for node in ast.parse(text).body if not isinstance(node, ast.FunctionDef) or node.name == test]
    words = "\n".join(ast.get_source_segment(text, node) or "" for node in nodes)
    return "getsource" in words or any(Path(file).name in words for file in broken)


def ledger_problems(root: Path) -> Iterator[str]:
    book, seen = ledger(root), set()
    for promise in book["promise"]:
        name = promise["id"]
        if name in seen:
            yield f"{name}: listed twice"
        seen.add(name)
        if not promise.get("sabotage"):
            yield f"{name}: nothing breaks it on purpose, so nothing shows that its tests work"
        for test in promise["tests"]:
            file, _, title = test.partition("::")
            if not (root / file).is_file() or title not in names_in(root / file):
                yield f"{name}: there is no test {test}"
            elif file.endswith(".py") and reads_code(root / file, title, [item["file"] for item in promise.get("sabotage", [])]):
                yield f"{name}: {test} reads the code instead of using it"
        for step in promise.get("steps", []):
            if step not in names_in(root / WALKTHROUGH):
                yield f"{name}: the walkthrough has no step called {step}"
        for broken in promise.get("sabotage", []):
            found = (root / broken["file"]).read_text(encoding="utf-8").count(broken["find"]) if (root / broken["file"]).is_file() else 0
            if found != 1:
                yield f"{name}: {broken['file']} holds {broken['find'][:60]!r} {found} times, not once"
            if broken["file"].startswith("tests/") or ".test." in broken["file"]:
                yield f"{name}: it must break the app, not a test"


class Trees:
    def __init__(self, home: Path, count: int) -> None:
        self.free: SimpleQueue[Path] = SimpleQueue()
        names = [name for name in git("ls-files", "-co", "--exclude-standard").splitlines() if (ROOT / name).is_file()]
        for number in range(count):
            tree = home / str(number)
            for name in names:
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, tree / name)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
            if (ROOT / "web/node_modules").exists():
                (tree / "web/node_modules").symlink_to(ROOT / "web/node_modules")
            self.free.put(tree)

    def with_change[T](self, file: str, change: Callable[[str], str], look: Callable[[Path], T]) -> T:
        tree = self.free.get()
        try:
            path = tree / file
            before = path.read_bytes()
            try:
                path.write_text(change(before.decode()), encoding="utf-8")
                return look(tree)
            finally:
                path.write_bytes(before)
        finally:
            self.free.put(tree)


def run(words: list[str], cwd: Path) -> bool:
    env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "CI": "1"}
    try:
        subprocess.run(words, cwd=cwd, env=env, capture_output=True, timeout=LONGEST, check=False)
    except subprocess.TimeoutExpired:
        return False
    return True


def python_results(tree: Path, tests: list[str], *more: str) -> dict[str, str]:
    report = tree / "results.xml"
    report.unlink(missing_ok=True)
    words = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", f"--rootdir={tree}", *more, *tests]
    if not run(words, tree):
        return dict.fromkeys(tests, "slow")
    found: dict[str, str] = {}
    for case in ET.parse(report).iter("testcase") if report.exists() else ():
        name = f"{case.get('classname', '').replace('.', '/')}.py::{case.get('name', '').split('[')[0]}"
        failure = case.find("failure")
        if failure is not None:
            places = WHERE.findall(failure.text or "")
            state = "failed" if places and re.search(r"(^|/)tests/|conftest\.py$", places[-1]) else "crashed"
        else:
            state = "error" if case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
        found[name] = state if found.get(name, "passed") in {"passed", "skipped"} else found[name]
    return found


def web_results(tree: Path, files: list[str], *words: str) -> dict[str, str]:
    report = tree / "results.json"
    report.unlink(missing_ok=True)
    whole = ["node", "node_modules/vitest/vitest.mjs", *words, *(file.removeprefix("web/") for file in files), "--reporter=json", f"--outputFile={report}"]
    if not run(whole, tree / "web"):
        return {"slow": "slow"}
    found = {}
    for suite in json.loads(report.read_text())["testResults"] if report.exists() else ():
        file = suite["name"].rsplit("/web/", 1)[-1]
        if suite.get("status") == "failed" and not suite["assertionResults"]:
            found[f"web/{file}"] = "error"
        for case in suite["assertionResults"]:
            places = WEB_WHERE.findall(" ".join(case.get("failureMessages", [])))
            crashed = case["status"] == "failed" and places and not re.search(r"\.test\.|test-", places[0])
            found[f"web/{file}::{case['title']}"] = "crashed" if crashed else case["status"]
    return found


def results(tree: Path, tests: list[str]) -> dict[str, str]:
    python = [test for test in tests if test.endswith(".py") or ".py::" in test]
    web = sorted({test.split("::")[0] for test in tests if test not in python})
    return (python_results(tree, python) if python else {}) | (web_results(tree, web, "run") if web else {})


def prove_promise(trees: Trees, promise: dict) -> dict:
    tests = promise["tests"]
    plain = trees.with_change(tests[0].split("::")[0], lambda text: text, lambda tree: results(tree, tests))
    problems = [f"{test} did not pass: {plain.get(test, 'it did not run')}" for test in tests if plain.get(test) != "passed"]
    noticed: set[str] = set()
    breaks = []
    for broken in promise["sabotage"]:
        after = trees.with_change(
            broken["file"], lambda text, broken=broken: text.replace(broken["find"], broken["replace"]), lambda tree: results(tree, tests)
        )
        caught = {test for test in tests if after.get(test) == "failed"}
        noticed |= caught
        breaks.append({"what": broken["what"], "file": broken["file"], "caught": bool(caught)})
        if not caught:
            problems.append(f"nothing noticed when {broken['what']}")
    problems += [f"{test} never noticed a break" for test in tests if test not in noticed]
    again = trees.with_change(tests[0].split("::")[0], lambda text: text, lambda tree: results(tree, tests))
    problems += [f"{test} passes only sometimes" for test in tests if plain.get(test) == "passed" and again.get(test) != "passed"]
    return {
        "id": promise["id"],
        "area": promise["area"],
        "says": promise["says"],
        "tests": len(tests),
        "steps": promise.get("steps", []),
        "breaks": breaks,
        "problems": problems,
    }


def around(file: str, lines: set[int]) -> set[int]:
    path = ROOT / file
    if not file.endswith(".py") or not path.is_file():
        return {near for line in lines for near in range(line - AROUND, line + AROUND + 1)}
    functions = [node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    found: set[int] = set()
    for line in lines:
        inside = [range(node.lineno, (node.end_lineno or node.lineno) + 1) for node in functions if node.lineno <= line <= (node.end_lineno or node.lineno)]
        found.update(min(inside, key=len, default=()))
    return found


def changed_lines(base: str) -> dict[str, set[int]]:
    found: dict[str, set[int]] = defaultdict(set)
    file = ""
    for line in git("diff", "-U0", "--no-color", "--no-ext-diff", "--text", f"{base}...HEAD").splitlines():
        if line.startswith("+++ "):
            file = line[6:]
        elif place := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))?", line):
            first, count = int(place[1]), int(place[2] or 1)
            found[file].update(range(first, first + count) if count else around(file, {first}))
    return found


def _python_mutants(file: str, text: str) -> Iterator[Mutant]:
    lines = [0]
    for line in text.splitlines(keepends=True):
        lines.append(lines[-1] + len(line))
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    for before, token, after in zip([tokens[0], *tokens], tokens, tokens[1:], strict=False):
        word, start, end = token.string, lines[token.start[0] - 1] + token.start[1], lines[token.end[0] - 1] + token.end[1]
        swap = SWAPS.get(word) if token.type in {tokenize.OP, tokenize.NAME} else None
        if token.type == tokenize.NUMBER and word.isdigit():
            swap = str(int(word) + 1)
        is_sign = word in {"+", "-"} and ((before.type == tokenize.OP and before.string not in {")", "]", "}"}) or before.string in {"return", "in", "else"})
        is_bare = word == "return" and GIVES_NOTHING.fullmatch(token.line[token.start[1] :])
        is_setting = SETTING.search(token.line[: token.start[1]])
        if swap is not None and not is_setting and not is_sign and not is_bare and not (word == "not" and after.string == "in"):
            yield Mutant(file, token.start[0], start, end, swap, word)


def _web_mutants(file: str, text: str) -> Iterator[Mutant]:
    for found in WEB_TOKEN.finditer(text):
        if word := found["swap"]:
            yield Mutant(file, text.count("\n", 0, found.start()) + 1, *found.span(), WEB_SWAPS[word], word)


def mutants_of(file: str, text: str) -> list[Mutant]:
    return list(_python_mutants(file, text) if file.endswith(".py") else _web_mutants(file, text))


def choose(lines: dict[str, set[int]] | None, most: int, seed: str) -> list[Mutant]:
    names = list(lines) if lines is not None else git("ls-files", "*.py", "web/src/*.ts", "web/src/*.tsx").splitlines()
    names = [name for name in names if name.endswith((".py", ".ts", ".tsx")) and not NOT_MUTATED.search(name) and (ROOT / name).is_file()]
    every = {name: mutants_of(name, (ROOT / name).read_text(encoding="utf-8")) for name in names}
    possible = [mutant for name in names for mutant in every[name] if lines is None or mutant.line in lines[name]]
    picked = random.Random(seed).sample(possible, min(most, len(possible)))
    if lines is not None and len(picked) < FEW:
        near = [mutant for name in names for mutant in every[name] if mutant not in picked and mutant.line in around(name, lines[name])]
        picked += [replace(mutant, is_near=True) for mutant in random.Random(seed).sample(near, min(FEW - len(picked), len(near)))]
    return sorted(picked, key=lambda mutant: (mutant.file, mutant.start))


def why(report: Path) -> Iterator[str]:
    for case in ET.parse(report).iter("testcase") if report.exists() else ():
        for reason in [*case.findall("failure"), *case.findall("error")]:
            yield f"{case.get('name')}\n{(reason.text or '')[-WORDS_OF_A_FAILURE:]}"


def who_runs(tree: Path, files: set[str]) -> tuple[dict[str, dict[int, set[str]]], dict[str, str]]:
    data = tree / "lines.db"
    settings = tree / "lines.ini"
    settings.write_text(f"[run]\ncore = ctrace\ndata_file = {data}\nsource = .\nomit = tests/*\n")
    more = ["-n", str(WORKERS * 2), f"--cov-config={settings}", "--cov", "--cov-context=test", "--cov-report="]
    outcome = python_results(tree, ["tests"], *more)
    if not outcome or (bad := [name for name, state in outcome.items() if state not in {"passed", "skipped"}]):
        print(*why(tree / "results.xml"), sep="\n\n")
        raise SystemExit(f"These do not pass on the code as it is, so breaking it would prove nothing: {', '.join(bad) if outcome else 'every test'}")
    from coverage import CoverageData

    lines = CoverageData(str(data))
    lines.read()
    found = {}
    for file in files:
        by_line = lines.contexts_by_lineno(str(tree / file))
        found[file] = {line: {name.split("|")[0] for name in names if name} for line, names in by_line.items()}
    return found, outcome


def first_line(text: str, line: int) -> int:
    starts = [node.lineno for node in ast.walk(ast.parse(text)) if isinstance(node, ast.stmt) and node.lineno <= line <= (node.end_lineno or node.lineno)]
    return max(starts, default=line)


def tests_for(mutant: Mutant, text: str, by_line: dict[int, set[str]]) -> list[str]:
    found: set[str] = set()
    for line in range(first_line(text, mutant.line), mutant.line + 1):
        found |= by_line.get(line, set())
    if not found and mutant.line in by_line:
        found = set().union(*by_line.values())
    return sorted(found)


def try_mutant(trees: Trees, mutant: Mutant, tests: list[str]) -> dict:
    def look(tree: Path) -> dict[str, str]:
        if mutant.file.endswith(".py"):
            return python_results(tree, tests, "-x") if tests else {}
        return web_results(tree, [mutant.file], "related", "--run", "--bail=1")

    outcome = trees.with_change(mutant.file, lambda text: text[: mutant.start] + mutant.text + text[mutant.end :], look)
    state = "caught" if CAUGHT & set(outcome.values()) else "broken" if "error" in outcome.values() or (tests and not outcome) else "missed"
    return asdict(mutant) | {"state": state, "run_by": len(tests) if mutant.file.endswith(".py") else None}


def asleep(tree: Path, outcome: dict[str, str]) -> list[str]:
    files = [*(tree / "tests").rglob("test_*.py")]
    if (tree / "web/package.json").is_file():
        outcome = outcome | web_results(tree, [], "run")
        files += (tree / "web/src").rglob("*.test.*")
    written = {f"{path.relative_to(tree)}::{name}" for path in files for name in names_in(path)}
    return sorted(name for name in written if outcome.get(name) != "passed")


def try_mutants(trees: Trees, mutants: list[Mutant], pool: ThreadPoolExecutor) -> tuple[list[dict], int, list[str]]:
    python = {mutant.file for mutant in mutants if mutant.file.endswith(".py")}

    def look(tree: Path) -> tuple[dict[str, dict[int, set[str]]], int, list[str]]:
        by_line, outcome = who_runs(tree, python)
        return by_line, sum(state == "passed" for state in outcome.values()), asleep(tree, outcome)

    by_line, passed, sleeping = trees.with_change("README.md", lambda text: text, look)
    texts = {file: (ROOT / file).read_text(encoding="utf-8") for file in python}
    plans = [(mutant, tests_for(mutant, texts[mutant.file], by_line[mutant.file]) if mutant.file in python else []) for mutant in mutants]
    return list(pool.map(lambda plan: try_mutant(trees, *plan), plans)), passed, sleeping


def mutant_problem(tried: list[dict], limit: int) -> str | None:
    counted = [mutant for mutant in tried if mutant["state"] != "broken"]
    if tried and not counted:
        return "every small break stopped the code from loading, so none of them tested anything"
    for group, where in (([mutant for mutant in counted if not mutant.get("is_near")], " in the changed lines"), (counted, "")):
        missed = sum(mutant["state"] == "missed" for mutant in group)
        if missed > (len(group) // 2 if len(group) < 4 else max(1, len(group) * limit // 100)):
            return f"{missed} of {len(group)} small breaks{where} went unnoticed; at most {limit} in 100 may"
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--everything", type=int, metavar="COUNT")
    parser.add_argument("--only", nargs="*", help="promise ids, without the small breaks")
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    if problems := list(ledger_problems(ROOT)):
        print("\n".join(problems))
        return 1
    if options.check:
        return 0
    commit, seed = git("rev-parse", "HEAD", "HEAD^{tree}").split()
    with tempfile.TemporaryDirectory() as home, ThreadPoolExecutor(WORKERS) as pool:
        trees = Trees(Path(home).resolve(), WORKERS)
        chosen = [promise for promise in ledger(ROOT)["promise"] if options.only is None or promise["id"] in options.only]
        promises = list(pool.map(lambda promise: prove_promise(trees, promise), chosen))
        tried, passed, sleeping = [], 0, []
        if options.only is None:
            lines = None if options.everything else changed_lines(options.base)
            tried, passed, sleeping = try_mutants(
                trees, choose(lines, options.everything or SAMPLE, f"{seed} {date.today()}" if options.everything else seed), pool
            )
    for promise in promises:
        print(f"{'FAIL' if promise['problems'] else 'ok  '}  {promise['says']}")
        for problem in promise["problems"]:
            print(f"      {problem}")
    for mutant in tried:
        if mutant["state"] != "caught":
            print(
                f"{mutant['state']}  {mutant['file']}:{mutant['line']}  {mutant['was'].strip()} became {mutant['text'].strip() or 'nothing'}  run by {mutant['run_by']}"
            )
    problem = mutant_problem(tried, MAY_MISS_ANYWHERE if options.everything else MAY_MISS)
    if sleeping:
        problem = f"{len(sleeping)} tests are written down but did not run and pass: {', '.join(sleeping[:5])}"
    print(problem or f"{sum(mutant['state'] == 'caught' for mutant in tried)} of {len(tried)} small breaks were noticed")
    if options.out:
        options.out.mkdir(parents=True, exist_ok=True)
        (options.out / "prove.json").write_text(
            json.dumps({"commit": commit, "promises": promises, "mutants": tried, "problem": problem, "tests_passed": passed}, indent=1)
        )
    return bool(problem or any(promise["problems"] for promise in promises))


if __name__ == "__main__":
    sys.exit(main())
