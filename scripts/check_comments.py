from __future__ import annotations

import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HASH_FILES = {".sh", ".command", ".yml", ".yaml", ".toml", ".ini", ".mako"}
IGNORE_FILES = {".gitignore", ".vercelignore", "requirements.txt"}
SCRIPT_FILES = {".ts", ".tsx", ".js", ".mjs", ".css", ".html"}
GENERATED = {"web/src/api/schema.ts"}
HASH = re.compile(r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|\$\{?#|[^#"'\s]\S*|\s(?!\#)|["'])|(?P<comment>\#[^\n]*)""")
SLASH = re.compile(
    r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|(?<=[(=,:&|!?\s])/(?![/*\s])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*|https?://)"""
    r"""|(?P<comment>//[^\n]*|/\*.*?\*/|<!--.*?-->)""",
    re.DOTALL,
)

Span = tuple[int, int]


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


def main() -> int:
    found = 0
    for name in tracked():
        path = ROOT / name
        if path.suffix not in {".py", *HASH_FILES, *SCRIPT_FILES} and path.name not in IGNORE_FILES:
            continue
        text = path.read_text(encoding="utf-8")
        for start, end in find(name, text):
            found += 1
            print(f"{name}:{text.count(chr(10), 0, start) + 1}: {text[start:end].splitlines()[0][:90]}")
    if found:
        print(f"{found} comments. Make the code say it, or put it in docs/.")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main())
