from __future__ import annotations

import shutil
import subprocess
import tomllib
from pathlib import Path

import check_project
import pytest

ROOT = Path(__file__).resolve().parent.parent
MISTAKES = {
    "comments": ("tool.py", "count = 1  # a note\n", "comment"),
    "docstrings": ("tool.py", 'def go():\n    """Goes."""\n', "comment"),
    "web comments": ("page.tsx", "const count = 1; // a note\n", "comment"),
    "later": ("tool.py", 'name = "TO' + 'DO"\n', "later"),
    "secret": ("notes.md", "ghp" + "_" + "a1B2" * 9, "secret"),
    "private path": ("notes.md", "/Us" + "ers/someone/files", "private"),
    "online AI": ("tool.py", 'provider = "open' + 'ai"\n', "online AI"),
    "unknown host": ("tool.py", 'where = "https://records.example.net/x"\n', "unknown host"),
    "database left open": ("tool.py", "with sqlite3.connect" + "(path) as file:\n    pass\n", "never closes"),
    "committed records": ("family.db", "x", "never be committed"),
    "doc about a missing file": ("README.md", "See `gone/away.py`.\n", "not here"),
    "action that can change": (".github/verify.yml", "- uses: someone/tool@v4\n", "pinned"),
    "package left out": ("web/package-lock.json", '{"packages": {"": {}, "node_modules/a": {"peerDependencies": {"b": "1"}}}}', "needs b"),
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(check_project, "ROOT", tmp_path)
    (tmp_path / "clean.py").write_text("count = 1\n")
    return tmp_path


def test_a_clean_project_passes(project):
    (project / "page.html").write_text('<style>a { src: url("data:font/woff2;base64,ab//cd/*ef") }</style>')
    assert list(check_project.problems()) == []


@pytest.mark.parametrize("mistake", MISTAKES)
def test_each_project_rule_catches_its_mistake(project, mistake):
    name, text, reason = MISTAKES[mistake]
    (project / name).parent.mkdir(exist_ok=True)
    (project / name).write_text(text)
    found = list(check_project.problems())
    assert found
    assert all(reason in problem for problem in found)


@pytest.mark.parametrize(
    ("name", "text", "line"),
    [
        ("tool.py", "count = 1\n\nsize = 2  # a note\n", 3),
        ("tool.py", 'def go():\n    name = "é"\n    return name\n\n\ndef stop():\n    """Stops."""\n', 7),
        ("page.tsx", "const a = 1;\nconst b = 2; // a note\n", 2),
        ("notes.md", "one\ntwo\n/Us" + "ers/someone/files\n", 3),
        ("tool.py", 'a = 1\nwhere = "https://records.example.net/x"\n', 2),
        ("README.md", "See\n\n`gone/away.py`.\n", 3),
        ("README.md", "See\n`clean.py::test_gone`.\n", 2),
    ],
)
def test_a_broken_rule_names_its_line(project, name, text, line):
    (project / name).write_text(text)
    [problem] = check_project.problems()
    assert problem.startswith(f"{name}:{line}: ")


def test_a_script_that_cannot_run_and_a_loose_color_are_found(project):
    (project / "web/src").mkdir(parents=True)
    (project / "web/src/styles.css").write_text("a { color: #fff }\n")
    (project / "web/src/page.css").write_text("a { color: red }\n")
    (project / "start.sh").write_text("true\n")
    (project / "start.sh").chmod(0o755)
    assert list(check_project.problems()) == []
    (project / "web/src/page.css").write_text("a { color: #fff }\n")
    (project / "start.sh").chmod(0o644)
    assert {problem.split(":")[0] for problem in check_project.problems()} == {"web/src/page.css", "start.sh"}


def test_only_the_app_itself_is_held_to_known_hosts(project):
    for name in ("tests/test_tool.py", "web/src/page.test.ts", "web/src/page.ts", "scripts/tool.py"):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text('where = "https://records.example.net/x"\n')
    assert {problem.split(":")[0] for problem in check_project.problems()} == {"web/src/page.ts", "scripts/tool.py"}


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("planted.py", "import os\n"),
        ("planted.py", "def go( ):\n  return 1\n"),
        ("planted.py", 'def go() -> int:\n    return "a"\n\n\ngo()\n'),
        ("planted.py", "def never_called():\n    return 1\n"),
        ("planted.py", "import sqlite3\n\nwith sqlite3.conn" + 'ect("a") as file:\n    file.close()\n'),
        ("planted.sh", "#!/usr/bin/env bash\nrm $1\n"),
    ],
    ids=["lint", "format", "types", "unused code", "project rules", "shell"],
)
def test_the_lint_step_is_really_looking(tmp_path, name, text):
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    for path in listed:
        if not (ROOT / path).is_file():
            continue
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, tmp_path / path)
    script = tmp_path / name
    script.write_text(text)
    script.chmod(0o755)
    subprocess.run("git init -q && git add -A", cwd=tmp_path, shell=True, check=True)
    assert name in _lint(tmp_path)


def _lint(folder):
    import sys

    result = subprocess.run(
        ["bash", "scripts/verify.sh", "--lint"],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
        env={"PHR_VERIFY_PYTHON_BIN": sys.executable, "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode, result.stdout
    return result.stdout


def test_the_older_demo_keeps_streamlit_when_packages_change_and_the_app_never_needs_it():
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    [app] = [package for package in packages if package["name"] == "phr-app"]
    assert "streamlit" in {package["name"] for package in app["dev-dependencies"]["dev"]}
    assert "streamlit" not in {package["name"] for package in app["dependencies"]}
    assert "streamlit" not in (ROOT / "requirements.txt").read_text()
