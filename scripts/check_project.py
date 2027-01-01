from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from collections.abc import Callable, Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HASH_FILES = {".sh", ".command", ".yml", ".yaml", ".toml", ".ini", ".mako"}
IGNORE_FILES = {".gitignore", ".vercelignore", "requirements.txt", "requirements-dev.txt"}
SCRIPT_FILES = {".ts", ".tsx", ".js", ".mjs", ".css", ".html"}
GENERATED = {"web/src/api/schema.ts"}
HASH = re.compile(r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|\$\{?#|[^#"'\s]\S*|\s(?!\#)|["'])|(?P<comment>\#[^\n]*)""")
SLASH = re.compile(
    r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|(?<=[(=,:&|!?\s])/(?![/*\s])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*|https?://)"""
    r"""|(?P<comment>//[^\n]*|/\*.*?\*/|<!--.*?-->)""",
    re.DOTALL,
)

KNOWN_HOSTS = {
    "127.0.0.1",
    "localhost",
    "snomed.info",
    "terminology.hl7.org",
    "loinc.org",
    "hl7.org",
    "unitsofmeasure.org",
    "openapi.vercel.sh",
    "phr-app.local",
    "phr-demo-alpha.vercel.app",
    "archmerephr.streamlit.app",
    "github.com",
    "medlineplus.gov",
    "www.cdc.gov",
    "odphp.health.gov",
    "www.realfood.gov",
    "smokefree.gov",
    "988lifeline.org",
}
MADE_LATER = {".vercel/project.json"}
LIVE_DOCS = {
    "README.md",
    "AGENTS.md",
    "HANDOFF.md",
    "backend/README.md",
    "tests/AGENTS.md",
    "docs/current_system.md",
    "docs/api-spec-v1.md",
    "docs/domain_invariants.md",
    "docs/target_architecture.md",
}
MOST_BYTES = 1_000_000

Span = tuple[int, int]
Problem = tuple[int, str]
Check = Callable[[str, str], Iterator[Problem]]


def _python(text: str) -> list[Span]:
    lines = [0]
    for line in text.splitlines(keepends=True):
        lines.append(lines[-1] + len(line))
    spans = [
        (lines[token.start[0] - 1] + token.start[1], lines[token.end[0] - 1] + token.end[1])
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT and not token.string.startswith("#!")
    ]
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None:
            words = node.body[0]
            before = text[: lines[words.lineno]].splitlines()[-1].encode()[: words.col_offset].decode()
            last = text[: lines[words.end_lineno or 0]].splitlines()[-1].encode()[: words.end_col_offset].decode()
            spans.append((lines[words.lineno - 1] + len(before), lines[(words.end_lineno or 0) - 1] + len(last)))
    return sorted(spans)


def find(name: str, text: str) -> list[Span]:
    path = Path(name)
    if path.suffix == ".py":
        return _python(text)
    pattern = HASH if path.suffix in HASH_FILES or path.name in IGNORE_FILES else SLASH if path.suffix in SCRIPT_FILES else None
    spans = [match.span("comment") for match in pattern.finditer(text) if match["comment"]] if pattern else []
    return [span for span in spans if not text[slice(*span)].startswith("#!")]


def tracked() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [name for name in listed.splitlines() if name not in GENERATED and (ROOT / name).is_file()]


def comments(name: str, text: str) -> Iterator[Problem]:
    text = re.sub(r"data:[\w/;+.-]+,[\w+/=]+", lambda match: "x" * len(match[0]), text)
    for start, end in find(name, text):
        yield text.count("\n", 0, start) + 1, f"comment: {text[start:end].splitlines()[0][:80]}. Make the code say it, or put it in docs/"


def by_pattern(pattern: str, reason: str) -> Check:
    compiled = re.compile(pattern)

    def check(_name: str, text: str) -> Iterator[Problem]:
        for match in compiled.finditer(text):
            yield text.count("\n", 0, match.start()) + 1, f"{reason}: {match[0][:12]}"

    return check


def hosts(name: str, text: str) -> Iterator[Problem]:
    if name.startswith(("tests/", "docs/", "web/src/")) and (".test." in name or name.startswith(("tests/", "docs/"))):
        return
    for match in re.finditer(r"https?://([A-Za-z0-9-]+(?:\\?\.[A-Za-z0-9-]+)+)", text):
        if match[1] not in KNOWN_HOSTS:
            yield text.count("\n", 0, match.start()) + 1, f"unknown host {match[1]}: health records must not leave this computer"


CODE = {".py", *HASH_FILES, *SCRIPT_FILES}
SECRET = by_pattern(
    r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|\bvc[a-z]_[A-Za-z0-9]{20,}|\b[0-9a-f]{32}\.[A-Za-z0-9]{16}\b|AIza[0-9A-Za-z_-]{30,}",
    "looks like a secret",
)
PRIVATE = by_pattern(
    r"/Users/(?!me/|you/|name/)[a-z0-9]+|[A-Za-z0-9._%+-]+@(?!example\.|users\.noreply)[a-z0-9-]+\.(?:com|edu|org|net)\b", "private path or address"
)
LATER = by_pattern(r"\b(?:TODO|FIXME|XXX|HACK)\b", "put off until later")
PAID_AI = by_pattern(
    r"(?i)\b(?:openai|anthropic|zhipu|bigmodel|api\.z\.ai|generativelanguage|api[_-]?key)\b",
    "an online AI provider or key: this app uses only a model on this computer",
)
LEFT_OPEN = by_pattern(r"with sqlite3\.connect\(", "this saves but never closes the file; use closing(sqlite3.connect(...))")
LITERAL_COLOR = by_pattern(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(", "a color outside web/src/styles.css, so dark mode and contrast miss it; use a variable")
LOOSE_ACTION = by_pattern(r"uses: (?!\./)(?!\S+@[0-9a-f]{40}\b).*", "a borrowed action must be pinned to one exact version, by its 40-letter code")
LOCK = "web/package-lock.json"
FORBIDDEN_FILES = re.compile(r"\.(?:db|sqlite3?|pem|key|p12)$|(?:^|/)\.env|(?:^|/)secrets\.|^data/|(?:^|/)node_modules/|(?:^|/)dist/")


def missing_references(_name: str, text: str) -> Iterator[Problem]:
    names = [*tracked(), *GENERATED]
    for match in re.finditer(r"`(?:\./)?([\w./-]+\.(?:py|tsx?|sh|command|md|json|toml|yml))(?:::(\w+))?`", text):
        path, test = match.groups()
        places = [ROOT / name for name in names if name == path or name.endswith(f"/{path}")]
        if not places and path not in MADE_LATER:
            yield text.count("\n", 0, match.start()) + 1, f"names a file that is not here: {path}"
        elif test and not any(f"def {test}(" in place.read_text(encoding="utf-8") for place in places):
            yield text.count("\n", 0, match.start()) + 1, f"names a test that is not here: {test}"


def missing_packages(lock: str) -> Iterator[str]:
    packages = json.loads(lock)["packages"]
    for place, package in packages.items():
        optional = {name for name, about in package.get("peerDependenciesMeta", {}).items() if about.get("optional")}
        for name in (package.get("dependencies", {}) | package.get("peerDependencies", {})).keys() - optional:
            folders = [place[: found.start()] for found in re.finditer("node_modules/", place)] + ([f"{place}/"] if place else [""])
            if not any(f"{folder}node_modules/{name}" in packages for folder in folders):
                yield f"{LOCK}: {place} needs {name}, which is not listed, so `npm ci` fails. npm on a Mac drops it: copy its entry back"


def problems() -> Iterator[str]:
    hidden = subprocess.run(["git", "ls-files", "-ci", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    yield from (f"{name}: .gitignore hides this file from the linters" for name in hidden.splitlines())
    for name in tracked():
        path = ROOT / name
        if FORBIDDEN_FILES.search(name):
            yield f"{name}: must never be committed"
        if path.stat().st_size > MOST_BYTES:
            yield f"{name}: larger than {MOST_BYTES:,} bytes"
        if path.suffix in {".sh", ".command"} and not path.stat().st_mode & 0o100:
            yield f"{name}: not executable"
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if name == LOCK:
            yield from missing_packages(text)
        is_code = path.suffix in CODE or path.name in IGNORE_FILES
        is_app = is_code and not name.startswith("tests/") and name != "scripts/check_project.py"
        checks = [SECRET, PRIVATE, *([comments, LATER, LEFT_OPEN] if is_code else []), *([PAID_AI, hosts] if is_app else [])]
        if name == "scripts/check_project.py":
            checks = [comments]
        if name in LIVE_DOCS:
            checks.append(missing_references)
        if name.startswith(".github/"):
            checks.append(LOOSE_ACTION)
        if path.suffix == ".css" and name.startswith("web/src/") and name != "web/src/styles.css":
            checks.append(LITERAL_COLOR)
        for check in checks:
            yield from (f"{name}:{line}: {reason}" for line, reason in check(name, text))


def main() -> int:
    found = list(problems())
    print("\n".join(found) if found else "project rules hold")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main())
