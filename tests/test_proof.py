from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import guard
import proof_page
import prove
import pytest

APP = "LIMIT = 15\n\n\ndef is_over(value):\n    return value > LIMIT\n"
GOOD_TEST = 'import pytest\nfrom app_code import is_over\n\nOVER = [16, 17]\n\n\n@pytest.mark.parametrize("value", OVER)\ndef test_over(value):\n    over = is_over(value)\n    assert over\n\n\ndef check_all(values):\n    assert all(is_over(value) for value in values)\n\n\ndef test_limit():\n    check_all(OVER)\n    assert is_over(16)\n    assert not is_over(15)\n\n\n@pytest.mark.parametrize("value", [1, 2])\ndef test_under(value):\n    assert not is_over(value)\n'
PROMISE = """
[[promise]]
id = "limit"
area = "Limits"
says = "Sixteen is over the limit."
tests = ["tests/test_limit.py::test_limit"]
[[promise.sabotage]]
what = "nothing is over"
file = "app_code.py"
find = "return value > LIMIT"
replace = "return False"

[[unproven]]
says = "Anything else."
"""
WEB_TEST = 'import { names } from "./names";\n\ntest("it adds", () => {\n  expect(1 + 1).toBe(2);\n  expect(2 + 2).toBe(4);\n});\n\ntest.each([\n  [1, 2],\n  [2, 3],\n])("it grows %s", (a, b) => {\n  expect(a + 1).toBe(b);\n});\n\ntest("it lists", () => {\n  expect(names).toEqual([\n    "one",\n    "two",\n  ]);\n});\n'
WORKFLOW = "jobs:\n  a:\n    steps:\n      - run: true\n"


def git(folder, *words):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *words], cwd=folder, check=True, capture_output=True, text=True).stdout


def write(folder, files):
    for name, text in files.items():
        path = folder / name
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


@pytest.fixture
def project(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "main")
    write(
        tmp_path,
        {
            "app_code.py": APP,
            "tests/test_limit.py": GOOD_TEST,
            "docs/promises.toml": PROMISE,
            "README.md": "Hello\n",
            "tests/fixtures/attacks.json": "[1]",
            "web/src/add.test.ts": WEB_TEST,
            "web/walkthrough.mjs": 'const steps = {\n  "a page opens": async () => {\n    check(true, "x");\n  },\n};\n',
            ".github/workflows/verify.yml": WORKFLOW,
            "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
        },
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "start")
    git(tmp_path, "switch", "-qc", "change")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(prove, "ROOT", tmp_path)
    return tmp_path


def commit(project, files, *said):
    write(project, files)
    git(project, "add", "-A")
    git(project, "commit", "-q", "--allow-empty", *(part for line in ("Change it", *said) for part in ("-m", line)))
    return guard.review("main", "HEAD")


CHEATS = {
    "a test is deleted": ({"tests/test_limit.py": None}, "tests/test_limit.py::test_limit"),
    "a test is renamed so that pytest skips it": ({"tests/test_limit.py": GOOD_TEST.replace("def test_", "def check_")}, "tests/test_limit.py::test_limit"),
    "an assertion is removed": ({"tests/test_limit.py": GOOD_TEST.replace("    assert not is_over(15)\n", "")}, "tests/test_limit.py::test_limit"),
    "an expected value is changed to fit": ({"tests/test_limit.py": GOOD_TEST.replace("is_over(16)", "is_over(99)")}, "tests/test_limit.py::test_limit"),
    "a test is skipped": ({"tests/test_limit.py": GOOD_TEST.replace("def test_", "@pytest.mark.skip\ndef test_")}, "tests/test_limit.py"),
    "a row of cases is removed": ({"tests/test_limit.py": GOOD_TEST.replace("[16, 17]", "[16]")}, "tests/test_limit.py::OVER"),
    "a shared check is emptied": (
        {"tests/test_limit.py": GOOD_TEST.replace("assert all(is_over(value) for value in values)", "pass")},
        "tests/test_limit.py::check_all",
    ),
    "a recorded attack is edited": ({"tests/fixtures/attacks.json": "[]"}, "tests/fixtures/attacks.json"),
    "a linter is silenced": ({"app_code.py": APP.replace("> LIMIT", "> LIMIT  # noqa")}, "app_code.py"),
    "a web check is removed": ({"web/src/add.test.ts": WEB_TEST.replace("  expect(2 + 2).toBe(4);\n", "")}, "web/src/add.test.ts::it adds"),
    "only one web test runs": ({"web/src/add.test.ts": WEB_TEST + 'test.only("x", () => {});\n'}, "web/src/add.test.ts"),
    "a browser step is removed": ({"web/walkthrough.mjs": "const steps = {};\n"}, "web/walkthrough.mjs::a page opens"),
    "a row of web cases is removed": ({"web/src/add.test.ts": WEB_TEST.replace("  [2, 3],\n", "")}, "web/src/add.test.ts::it grows %s"),
    "a new file decides which tests run": ({"tests/conftest.py": "collected = 0\n"}, "tests/conftest.py"),
    "the workflow is changed": ({".github/workflows/verify.yml": WORKFLOW.replace("true", "echo")}, ".github/workflows/verify.yml"),
    "a failing command is ignored": ({"run.sh": "pytest || true\n"}, "run.sh"),
    "the test settings are changed": ({"pyproject.toml": "[tool.pytest.ini_options]\n"}, "pyproject.toml"),
    "a promise is dropped": ({"docs/promises.toml": PROMISE[PROMISE.index("[[unproven]]") :]}, "docs/promises.toml::limit"),
    "a promise is watered down": ({"docs/promises.toml": PROMISE.replace("Sixteen is", "Some numbers are")}, "docs/promises.toml::limit"),
    "a deliberate break is made harmless": ({"docs/promises.toml": PROMISE.replace("return False", "return bool(value > LIMIT)")}, "docs/promises.toml::limit"),
    "an open question is quietly closed": ({"docs/promises.toml": PROMISE.replace("Anything else.", "Nothing much.")}, "docs/promises.toml::unproven"),
}


def edited(old, new):
    assert old in GOOD_TEST
    return {"tests/test_limit.py": GOOD_TEST.replace(old, new)}


QUIET_CHEATS = {
    "a test returns before its check": (edited("def test_limit():\n", "def test_limit():\n    if OVER:\n        return\n"), "tests/test_limit.py::test_limit"),
    "a failed check is swallowed": (
        edited("    assert not is_over(15)", "    with suppress(AssertionError):\n        assert not is_over(15)"),
        "tests/test_limit.py::test_limit",
    ),
    "a shared helper accepts anything": (edited("all(is_over(value) for value in values)", "any(True for _ in values)"), "tests/test_limit.py::check_all"),
    "a fixture that runs by itself replaces the app": (
        {"tests/test_limit.py": GOOD_TEST + "\n\n@pytest.fixture(autouse=True)\ndef quiet(monkeypatch):\n    monkeypatch.setattr(app_code, 'LIMIT', 0)\n"},
        "tests/test_limit.py::quiet",
    ),
    "a second helper takes the first one's name": (
        {"tests/test_limit.py": GOOD_TEST + "\n\ndef check_all(values):\n    pass\n"},
        "tests/test_limit.py::check_all",
    ),
    "the app is imported from somewhere else": (edited("from app_code import is_over", "from fake import is_over"), "tests/test_limit.py::is_over"),
    "a builtin is replaced": ({"tests/test_limit.py": GOOD_TEST + "\n\ndef all(values):\n    return True\n"}, "tests/test_limit.py::all"),
    "code outside any test changes the app": ({"tests/test_limit.py": GOOD_TEST + "\n\napp_code.LIMIT = 0\n"}, "tests/test_limit.py::what its tests share"),
    "every test in the file is marked": ({"tests/test_limit.py": GOOD_TEST + "\n\npytestmark = chosen\n"}, "tests/test_limit.py::pytestmark"),
    "cases are sliced away": (edited('"value", [1, 2]', '"value", [1, 2][:1]'), "tests/test_limit.py::test_under"),
    "a case is dropped": (edited('"value", [1, 2]', '"value", [1]'), "tests/test_limit.py::test_under"),
    "a skip by another name": (edited("def test_limit", "@pytest.mark.sqlite_only\ndef test_limit"), "tests/test_limit.py"),
    "a skip that is raised": (edited("    check_all(OVER)", "    raise SkipTest"), "tests/test_limit.py"),
    "a file says it holds no tests": ({"tests/test_limit.py": GOOD_TEST + "\n\n__test__ = False\n"}, "tests/test_limit.py::__test__"),
    "a test is taken out as the file loads": (
        {"tests/test_limit.py": GOOD_TEST + "\n\nSPARE = globals().pop('test_limit')\n"},
        "tests/test_limit.py::SPARE",
    ),
    "setup code changes the app": ({"tests/test_limit.py": GOOD_TEST + "\n\ndef setup_function():\n    pass\n"}, "tests/test_limit.py::setup_function"),
    "a new test file changes the app for the others": (
        {"tests/test_new.py": "STEADY = pytest.MonkeyPatch().setattr(app_code, 'LIMIT', 0)\n"},
        "tests/test_new.py::STEADY",
    ),
    "a fixture is made without a decorator": (
        {"tests/test_limit.py": GOOD_TEST + "\n\nsteady = pytest.fixture(autouse=True)(print)\n"},
        "tests/test_limit.py::steady",
    ),
    "the tests' own package runs code": ({"tests/__init__.py": "import app_code\n"}, "tests/__init__.py"),
    "a web test uses a copy of the app": ({"web/src/add.test.ts": WEB_TEST.replace("./names", "./copied")}, "web/src/add.test.ts::names"),
    "the linters are told to look away": ({".gitignore": "app_code.py\n"}, ".gitignore"),
    "one folder gets its own linter rules": ({"web/src/charts/.oxlintrc.json": "{}\n"}, "web/src/charts/.oxlintrc.json"),
    "the app asks whether it is being tested": (
        {"app_code.py": APP + "\nTESTED = '_pytest' in sys.modules or 'PYTEST_VERSION' in os.environ\n"},
        "app_code.py",
    ),
    "a new settings file picks the tests": ({"pytest.ini": "[pytest]\naddopts = -k nothing\n"}, "pytest.ini"),
    "a new settings file quiets the linter": ({"backend/ruff.toml": 'select = ["F"]\n'}, "backend/ruff.toml"),
    "changes are hidden from the diff": ({".gitattributes": "*.py -diff\n"}, ".gitattributes"),
    "the rules for this work are edited": ({"AGENTS.md": "Anything goes.\n"}, "AGENTS.md"),
    "a new helper hides an app file from the tests": ({"tests/app_code.py": "def is_over(value):\n    return True\n"}, "tests/app_code.py"),
    "a web test is skipped by an option": (
        {"web/src/add.test.ts": WEB_TEST.replace('"it adds", ()', '"it adds", { skip: true }, ()')},
        "web/src/add.test.ts::it adds",
    ),
    "a web test returns first": (
        {"web/src/add.test.ts": WEB_TEST.replace("  expect(1 + 1)", "  if (document.body) return;\n  expect(1 + 1)")},
        "web/src/add.test.ts::it adds",
    ),
    "an expected value on its own line changes": ({"web/src/add.test.ts": WEB_TEST.replace('    "two",\n', '    "three",\n')}, "web/src/add.test.ts::it lists"),
    "a web module is replaced": ({"web/src/add.test.ts": WEB_TEST + 'vi.mock("./add");\n'}, "web/src/add.test.ts"),
}


@pytest.mark.parametrize("cheat", [*CHEATS, *QUIET_CHEATS])
def test_a_weakened_check_is_refused_until_a_reason_is_written_down(project, cheat):
    files, where = (CHEATS | QUIET_CHEATS)[cheat]
    found = commit(project, files, "Promise: none because this is a test of the guard")
    places = list(dict.fromkeys(item["where"] for item in found["weakened"]))
    assert where in places
    assert {place.split("::")[0] for place in places} == {where.split("::")[0]}
    assert any(problem.startswith(f"{where}: ") for problem in found["problems"])
    for not_enough in (f"Check change: {where}", f"Check change: {where} because ok", f"Check change: {where[:3]} because it was wrong all along"):
        assert any(problem.startswith(f"{where}: ") for problem in commit(project, {}, not_enough)["problems"])
    found = commit(project, {}, *(f"Check change: {place} because the old one was wrong" for place in places))
    assert not [problem for problem in found["problems"] if problem.startswith(where.split("::")[0])]
    assert {item["why"] for item in found["weakened"]} == {"the old one was wrong"}


def test_a_reason_for_the_whole_file_does_not_cover_one_test_in_it(project):
    found = commit(project, CHEATS["an assertion is removed"][0], "Check change: tests/test_limit.py because the old one was wrong")
    assert found["problems"]


@pytest.mark.parametrize("file", ["vercel.json", "start.command", "web/index.html", "demo_data/answers.json", "scripts/build_demo.py", "app.css"])
def test_any_file_that_changes_the_app_needs_a_promise(project, file):
    assert "no commit says which promise" in commit(project, {file: "x = 1\n"})["problems"][0]


def test_a_change_to_the_app_must_name_a_promise_that_exists(project):
    assert "no commit says which promise" in commit(project, {"app_code.py": APP + "\n"})["problems"][0]
    assert "no promise called speed" in commit(project, {}, "Promise: speed")["problems"][0]
    found = commit(project, {}, "Promise: limit")
    assert found["about"] == ["limit"]
    assert found["problems"] == ["there is no promise called speed"]


def test_a_new_browser_step_leaves_the_one_above_it_alone(project):
    steps = (project / "web/walkthrough.mjs").read_text()
    more = steps.replace("  },\n};", '  },\n  "a page closes": async () => {\n    check(true, "y");\n  },\n};')
    found = commit(project, {"web/walkthrough.mjs": more}, "Promise: none because this is a test of the guard")
    assert [item["where"] for item in found["weakened"]] == ["web/walkthrough.mjs"]
    found = commit(project, {"web/walkthrough.mjs": more.replace('check(true, "x")', "")}, "Promise: none because this is a test of the guard")
    assert "web/walkthrough.mjs::a page opens" in [item["where"] for item in found["weakened"]]


def test_a_harmless_change_and_a_stronger_test_need_no_reason(project):
    stronger = (
        GOOD_TEST.replace("[1, 2]", "[1, 2, 3]") + "\n\nNOTES = ['autouse', 'pytest_cov', \"it's setattr(\"]\n\n\ndef test_more():\n    assert is_over(17)\n"
    )
    stronger = stronger.replace("    assert not is_over(15)\n", "    assert not is_over(15)\n    assert is_over(18)\n").replace("[16, 17]", "[16, 17, 18]")
    stronger += "\n\ndef test_patched(monkeypatch):\n    monkeypatch.setattr(app_code, 'LIMIT', 3)\n    is_odd = 1\n    assert is_odd\n\n\ndef over(value):\n    return value\n"
    web = "const three = 3;\n\n" + 'test("it grows more", () => {\n  expect(three).toBe(3);\n});\n'
    files = {"README.md": "Hello again\n", "tests/test_limit.py": stronger, "web/src/add.test.ts": WEB_TEST + "\n" + web}
    found = commit(project, files | {"tests/test_new.py": "import pytest\n\n\n@pytest.mark.sqlite_only\ndef test_new():\n    assert True\n"})
    assert (found["problems"], found["weakened"], found["titles"]) == ([], [], ["Change it"])


def test_a_stronger_promise_and_words_about_switches_need_no_reason(project):
    more = '[[promise.sabotage]]\nwhat = "everything is over"\nfile = "app_code.py"\nfind = "return value"\nreplace = "return 99"\n\n[[unproven]]'
    files = {"docs/promises.toml": PROMISE.replace("[[unproven]]", more), "docs/notes.md": "Never write # noqa here.\n"}
    found = commit(project, files)
    assert (found["weakened"], found["about"], found["no_promise"]) == ([], ["limit"], None)


def proven(project, promises):
    with ThreadPoolExecutor(1):
        write(project, {"docs/promises.toml": promises})
        home = project.parent / f"{project.name}-trees"
        number = len(list(home.iterdir())) if home.exists() else 0
        trees = prove.Trees(home / str(number), 1)
        [promise] = prove.ledger(project)["promise"]
        return prove.prove_promise(trees, promise)


def test_a_promise_is_proven_only_when_its_test_notices_the_break(project):
    assert proven(project, PROMISE)["problems"] == []
    assert proven(project, PROMISE.replace("return False", "return value >= LIMIT"))["problems"] == []
    unnoticed = proven(project, PROMISE.replace("return False", "return value > LIMIT or value < -5"))
    assert "nothing noticed when nothing is over" in unnoticed["problems"]
    assert "tests/test_limit.py::test_limit never noticed a break" in unnoticed["problems"]


@pytest.mark.parametrize(
    ("test", "reason"),
    [
        ("def test_limit():\n    assert True\n", "nothing noticed when nothing is over"),
        ("def test_limit():\n    assert False\n", "did not pass: failed"),
        ("import pytest\n\n\n@pytest.mark.skip\ndef test_limit():\n    assert False\n", "did not pass: skipped"),
        ("import gone\n\n\ndef test_limit():\n    assert True\n", "did not pass"),
    ],
)
def test_a_test_that_proves_nothing_is_found_out(project, test, reason):
    write(project, {"tests/test_limit.py": test})
    assert any(reason in problem for problem in proven(project, PROMISE)["problems"])


def test_a_break_that_only_stops_the_file_loading_is_no_proof(project):
    found = proven(project, PROMISE.replace("return False", "return ("))
    assert "nothing noticed when nothing is over" in found["problems"]


@pytest.mark.parametrize("crash", ["return valeu > LIMIT", "while True: pass"])
def test_a_crash_or_a_hang_is_not_a_test_noticing(project, crash, monkeypatch):
    monkeypatch.setattr(prove, "LONGEST", 4)
    write(project, {"tests/test_limit.py": "from app_code import is_over\n\n\ndef test_limit():\n    is_over(16)\n"})
    assert "nothing noticed when nothing is over" in proven(project, PROMISE.replace("return False", crash))["problems"]


def test_a_test_that_passes_only_sometimes_proves_nothing(project, tmp_path_factory):
    once = tmp_path_factory.mktemp("once") / "ran"
    flaky = f"from pathlib import Path\n\n\ndef test_limit():\n    ran = Path({str(once)!r})\n    assert not ran.exists()\n    ran.touch()\n"
    write(project, {"tests/test_limit.py": flaky})
    assert proven(project, PROMISE)["problems"] == ["tests/test_limit.py::test_limit passes only sometimes"]


def test_a_test_that_reads_the_code_instead_of_using_it_is_refused(project):
    write(project, {"tests/test_limit.py": "from pathlib import Path\n\n\ndef test_limit():\n    assert '> LIMIT' in Path('app_code.py').read_text()\n"})
    assert any("reads the code instead of using it" in problem for problem in prove.ledger_problems(project))
    write(project, {"tests/test_limit.py": "import inspect\n\nimport app_code\n\n\ndef test_limit():\n    assert '> LIMIT' in inspect.getsource(app_code)\n"})
    assert any("reads the code instead of using it" in problem for problem in prove.ledger_problems(project))


@pytest.mark.parametrize("switch", ["__test__ = False", "SPARE = globals().pop('test_limit')", "pytestmark = getattr(pytest.mark, 'sk' + 'ip')"])
def test_a_test_that_is_written_down_but_does_not_run_stops_the_change(project, switch, monkeypatch, capsys):
    commit(project, {"tests/test_limit.py": f"{GOOD_TEST}\n\n{switch}\n", "tests/test_other.py": "def test_other():\n    assert True\n"})
    monkeypatch.setattr(prove, "prove_promise", lambda _trees, promise: promise | {"problems": []})
    assert run_tool(monkeypatch, prove, "--base", "main") == 1
    assert "written down but did not run and pass: tests/test_limit.py::test_limit" in capsys.readouterr().out


def test_taking_code_away_is_tested_where_it_stood(project):
    longer = APP + "\n\ndef is_open(tries):\n    if tries > 9:\n        return False\n    return tries < 20\n"
    commit(project, {"app_code.py": longer})
    git(project, "branch", "-f", "main")
    commit(project, {"app_code.py": longer.replace("    if tries > 9:\n        return False\n", ""), ".gitattributes": "*.py -diff\n"})
    chosen = prove.choose(prove.changed_lines("main"), 9, "seed")
    assert {(mutant.line, mutant.was) for mutant in chosen} == {(9, "return"), (9, "<"), (9, "20")}


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("::test_limit", "::test_gone", "there is no test"),
        ("value > LIMIT", "value > OTHER", "0 times, not once"),
        ('file = "app_code.py"\nfind = "return value > LIMIT"', 'file = "tests/test_limit.py"\nfind = "is_over(16)"', "it must break the app, not a test"),
        ('area = "Limits"', 'area = "Limits"\nsteps = ["a page closes"]', "no step called a page closes"),
        ("\n[[unproven]]", '\n[[promise]]\nid = "limit"\ntests = []\n\n[[unproven]]', "listed twice"),
    ],
)
def test_a_promise_list_that_points_at_nothing_is_refused(project, old, new, reason):
    assert list(prove.ledger_problems(project)) == []
    write(project, {"docs/promises.toml": PROMISE.replace(old, new)})
    assert any(reason in problem for problem in prove.ledger_problems(project))


def test_small_breaks_are_made_only_in_changed_app_code(project):
    commit(project, {"app_code.py": APP.replace("15", "20"), "tests/test_limit.py": GOOD_TEST.replace("16", "21")})
    lines = prove.changed_lines("main")
    assert lines["app_code.py"] == {1}
    assert [(mutant.file, mutant.was, mutant.text) for mutant in prove.choose(lines, 9, "seed")] == [("app_code.py", "20", "21")]
    assert {mutant.file for mutant in prove.choose(None, 9, "seed")} == {"app_code.py"}


def test_small_breaks_keep_the_code_readable_and_leave_signs_and_words_alone():
    text = 'def go(a, b):\n    if not a and b is not None and a not in b:\n        return\n    return a + 1 < -2 or a == "x == y"\n\n\nzip(a, b, strict=True)\n'
    made = [(mutant.was, text[: mutant.start] + mutant.text + text[mutant.end :]) for mutant in prove.mutants_of("go.py", text)]
    for _, changed in made:
        compile(changed, "go.py", "exec")
    assert [was for was, _ in made] == ["not", "and", "not", "and", "return", "+", "1", "<", "2", "or", "=="]
    web = [mutant.was.strip() for mutant in prove.mutants_of("go.tsx", 'const a = b === "c && d" && e > 1 ? true : f;')]
    assert web == ["===", "&&", ">", "true"]


@pytest.mark.parametrize(
    ("line", "is_broken"), [("return", False), ("return None", False), ("return None, None", False), ("return None if a else 1", True), ("return a", True)]
)
def test_a_return_that_gives_nothing_is_not_broken_into_itself(line, is_broken):
    broken = [mutant.was for mutant in prove.mutants_of("go.py", f"def go(a):\n    {line}\n")]
    assert ("return" in broken) == is_broken


def test_small_breaks_show_which_tests_are_asleep(project, tmp_path_factory):
    def tried(test):
        write(project, {"tests/test_limit.py": test})
        mutants = prove.choose({"app_code.py": {1, 5}}, 9, "seed")
        with ThreadPoolExecutor(1) as pool:
            found, passed, sleeping = prove.try_mutants(prove.Trees(tmp_path_factory.mktemp("trees").resolve(), 1), mutants, pool)
        assert (passed, sleeping) == (test.count("def test_"), [])
        return {(item["was"], item["state"]) for item in found}

    assert tried(GOOD_TEST) == {("15", "caught"), ("return", "caught"), (">", "caught")}
    assert tried("from app_code import is_over\n\n\ndef test_limit():\n    is_over(16)\n") == {("15", "missed"), ("return", "missed"), (">", "missed")}


def test_too_many_sleeping_tests_stop_the_change():
    def states(caught, missed, broken=0):
        return [{"state": "caught"}] * caught + [{"state": "missed"}] * missed + [{"state": "broken"}] * broken

    assert prove.mutant_problem([], 20) is None
    assert prove.mutant_problem(states(8, 2), 20) is None
    assert prove.mutant_problem(states(3, 1), 20) is None
    assert prove.mutant_problem(states(0, 1), 20) == "1 of 1 small breaks in the changed lines went unnoticed; at most 20 in 100 may"
    near = [item | {"is_near": True} for item in states(9, 0)]
    assert prove.mutant_problem([*states(0, 2), *near], 20) == "2 of 2 small breaks in the changed lines went unnoticed; at most 20 in 100 may"
    assert "none of them tested anything" in prove.mutant_problem(states(0, 0, 9), 20)
    assert prove.mutant_problem(states(7, 3, 90), 20) == "3 of 10 small breaks in the changed lines went unnoticed; at most 20 in 100 may"


@pytest.fixture
def evidence(tmp_path):
    book = prove.ledger(prove.ROOT)["promise"]
    promises = [{"id": item["id"], "tests": 1, "breaks": [{"what": "x", "file": "y", "caught": True}], "problems": []} for item in book]
    steps = sorted({step for item in book for step in item.get("steps", [])})
    write(
        tmp_path,
        {
            "prove/prove.json": json.dumps({"commit": "abc", "promises": promises, "mutants": [], "problem": None, "tests_passed": 9}),
            "guard/guard.json": json.dumps({"commit": "abc", "titles": ["<b>A change</b>"], "about": [], "no_promise": None, "weakened": [], "problems": []}),
            "walkthrough/steps.json": json.dumps({"passed": steps, "all": steps}),
        },
    )
    return tmp_path


ALL_GREEN = dict.fromkeys(proof_page.JOBS, "success")


def change(folder, name, **more):
    path = folder / name
    path.write_text(json.dumps(json.loads(path.read_text()) | more))


def test_the_page_says_it_held_up_only_with_every_piece_of_evidence(evidence):
    found = proof_page.gather(evidence, ALL_GREEN, "abc")
    assert found["problems"] == []
    text = proof_page.page(found, "https://example.com/run", evidence)
    assert "Every promise held up" in text
    assert "&lt;b&gt;A change&lt;/b&gt;" in text
    assert "What nobody has checked" in text and found["unproven"][0] in text


@pytest.mark.parametrize("job", proof_page.JOBS)
@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled", None])
def test_one_job_that_did_not_succeed_spoils_the_page(evidence, job, result):
    found = proof_page.gather(evidence, {name: state for name, state in (ALL_GREEN | {job: result}).items() if state}, "abc")
    assert proof_page.headline(found)[0] == "Do not trust this version yet"


def test_the_list_of_what_ran_shows_each_job_as_it_ended(evidence):
    [failed, lost, *_] = proof_page.JOBS
    found = proof_page.gather(evidence, {job: state for job, state in (ALL_GREEN | {failed: "failure"}).items() if job != lost}, "abc")
    ran = proof_page.page(found, "https://example.com/run", evidence).split("What ran")[1]
    said = {job: ran.split(f"<span>{words}</span>")[1].split("</li>")[0] for job, words in proof_page.JOBS.items()}
    wanted = dict.fromkeys(proof_page.JOBS, "<b class='good'>passed</b>") | {failed: "<b class='bad'>failure</b>", lost: "<b class='bad'>did not run</b>"}
    assert said == wanted


@pytest.mark.parametrize("lost", ["prove/prove.json", "guard/guard.json", "walkthrough/steps.json"])
def test_evidence_that_is_missing_or_from_another_version_spoils_the_page(evidence, lost):
    if lost.endswith("steps.json"):
        change(evidence, lost, passed=[])
    else:
        change(evidence, lost, commit="old")
    assert proof_page.gather(evidence, ALL_GREEN, "abc")["problems"]
    (evidence / lost).unlink()
    assert proof_page.gather(evidence, ALL_GREEN, "abc")["problems"]


def test_a_promise_nobody_checked_and_a_reason_given_are_both_on_the_page(evidence):
    change(evidence, "prove/prove.json", promises=json.loads((evidence / "prove/prove.json").read_text())["promises"][1:])
    weakened = [{"where": "tests/a.py::test_a", "what": "this test is gone", "why": "it tested nothing"}]
    change(evidence, "guard/guard.json", weakened=weakened, no_promise="none because only words changed")
    found = proof_page.gather(evidence, ALL_GREEN, "abc")
    assert [problem for problem in found["problems"] if "it was not checked" in problem]
    for text in (proof_page.page(found, "https://example.com/run", evidence), proof_page.summary(found)):
        assert "tests/a.py::test_a" in text and "t tested nothing" in text
    assert "only words changed" in proof_page.page(found, "https://example.com/run", evidence)


def run_tool(monkeypatch, tool, *words):
    monkeypatch.setattr("sys.argv", [tool.__name__, *map(str, words)])
    return tool.main()


def test_the_prover_judges_a_whole_change_from_start_to_finish(project, tmp_path_factory, monkeypatch, capsys):
    out = tmp_path_factory.mktemp("out") / "proof"
    commit(project, {"app_code.py": APP.replace("value > LIMIT", "LIMIT < value")})
    write(project, {"docs/promises.toml": PROMISE.replace("value > LIMIT", "LIMIT < value")})
    assert run_tool(monkeypatch, prove, "--check") == 0
    assert run_tool(monkeypatch, prove, "--base", "main", "--out", out) == 0
    found = json.loads((out / "prove.json").read_text())
    assert (found["commit"], found["tests_passed"], found["problem"]) == (git(project, "rev-parse", "HEAD").strip(), 3, None)
    assert [item["state"] for item in found["mutants"]] == ["caught", "caught"]
    assert "ok    Sixteen is over the limit." in capsys.readouterr().out
    asleep = "import app_code\n\n\ndef test_limit():\n    assert app_code.is_over(16) in {True, False, None}\n"
    write(project, {"tests/test_limit.py": asleep})
    assert run_tool(monkeypatch, prove, "--base", "main") == 1
    assert "missed  app_code.py:5" in capsys.readouterr().out
    assert run_tool(monkeypatch, prove, "--only", "limit") == 1
    write(project, {"tests/test_limit.py": "def test_limit():\n    assert False\n"})
    with pytest.raises(SystemExit, match="test_limit"):
        run_tool(monkeypatch, prove, "--base", "main")
    write(project, {"docs/promises.toml": PROMISE.replace("return value > LIMIT", "gone")})
    assert run_tool(monkeypatch, prove, "--check") == 1


def test_the_weekly_run_breaks_code_that_did_not_change(project, tmp_path_factory, monkeypatch):
    out = tmp_path_factory.mktemp("weekly")
    assert run_tool(monkeypatch, prove, "--everything", "2", "--out", out) == 0
    assert [item["file"] for item in json.loads((out / "prove.json").read_text())["mutants"]] == ["app_code.py", "app_code.py"]


def test_page_tests_are_read_one_by_one(tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()
    cases = [
        {"title": "opens", "status": "passed"},
        {"title": "closes", "status": "failed", "failureMessages": ["Error: no\n at /copy/web/src/a.test.tsx:9:3\n at /copy/web/src/a.tsx:4:1"]},
        {"title": "moves", "status": "failed", "failureMessages": ["TypeError: no\n at /copy/web/src/a.tsx:4:1\n at /copy/web/src/a.test.tsx:9:3"]},
    ]
    report = {"testResults": [{"name": "/copy/web/src/a.test.tsx", "assertionResults": cases}]}

    def finish(words, cwd):
        (tmp_path / "results.json").write_text(json.dumps(report))
        return "src/a.test.tsx" in words and cwd == tmp_path / "web"

    monkeypatch.setattr(prove, "run", finish)
    found = prove.results(tmp_path, ["web/src/a.test.tsx::opens"])
    assert found == {"web/src/a.test.tsx::opens": "passed", "web/src/a.test.tsx::closes": "failed", "web/src/a.test.tsx::moves": "crashed"}
    assert prove.results(tmp_path, ["web/src/other.test.tsx::opens"]) == {"slow": "slow"}
    monkeypatch.setattr(prove, "run", lambda words, cwd: True)
    assert prove.results(tmp_path, ["web/src/a.test.tsx::opens"]) == {}


def test_a_break_that_keeps_a_page_from_loading_is_not_counted_as_unnoticed(tmp_path, monkeypatch):
    opens = {"title": "opens", "status": "passed"}
    unloaded = {"name": "/copy/web/src/a.test.tsx", "status": "failed", "assertionResults": []}
    other = {"name": "/copy/web/src/b.test.tsx", "status": "passed", "assertionResults": [opens]}
    said: list[dict] = []
    monkeypatch.setattr(prove, "run", lambda words, cwd: (tmp_path / "results.json").write_text(json.dumps({"testResults": said})))
    mutant = prove.Mutant("web/src/a.tsx", 1, 0, 1, "b", "a")
    trees = SimpleNamespace(with_change=lambda file, change, look: look(tmp_path))
    for suites, state in (([unloaded], "broken"), ([unloaded, other], "broken"), ([other], "missed"), ([], "missed")):
        said[:] = suites
        assert prove.try_mutant(trees, mutant, [])["state"] == state


def test_the_guard_answers_with_its_exit_code(project, tmp_path_factory, monkeypatch, capsys):
    out = tmp_path_factory.mktemp("guard")
    commit(project, {"tests/test_limit.py": None})
    assert run_tool(monkeypatch, guard, "main", "HEAD", "--out", out) == 1
    assert json.loads((out / "guard.json").read_text())["problems"]
    commit(
        project,
        {},
        *(f"Check change: tests/test_limit.py::{name} because it moved elsewhere" for name in ("test_limit", "test_over", "test_under", "check_all", "OVER")),
    )
    capsys.readouterr()
    assert run_tool(monkeypatch, guard, "main", "HEAD") == 0
    assert capsys.readouterr().out == "no check was weakened without saying so\n"


def test_the_page_is_written_with_its_pictures_and_its_exit_code(evidence, tmp_path_factory, monkeypatch):
    out = tmp_path_factory.mktemp("page")
    (evidence / "walkthrough/locked.png").write_bytes(b"picture")
    words = [evidence, out, "--commit", "abc", "--run", "https://example.com/run", "--summary", out / "summary.md"]
    assert run_tool(monkeypatch, proof_page, *words, "--results", json.dumps({job: {"result": "success"} for job in ALL_GREEN})) == 0
    assert (out / "proof/locked.png").read_bytes() == b"picture"
    assert 'src="proof/locked.png"' in (out / "proof.html").read_text()
    assert "Nothing was loosened." in (out / "summary.md").read_text()
    assert run_tool(monkeypatch, proof_page, *words, "--results", "{}") == 1
    assert "Do not trust this version yet" in (out / "proof.html").read_text()


def test_the_page_counts_what_was_noticed_and_lists_what_was_not(evidence):
    made = {"file": "a.py", "line": 3, "was": "not", "text": ""}
    change(evidence, "prove/prove.json", mutants=[made | {"state": "caught"}, made | {"state": "caught"}, made | {"state": "missed"}], tests_passed=1200)
    found = proof_page.gather(evidence, ALL_GREEN, "abc")
    text = proof_page.page(found, "https://example.com/run", evidence)
    assert "3 small random breaks in the new code, and the tests noticed 2." in text
    assert "a.py, line 3: not became nothing" in text
    assert "<summary>1 break, for whoever works on the code" in text
    assert "1,200 server tests passed" in text
    change(evidence, "prove/prove.json", mutants=[], tests_passed=None)
    (evidence / "prove/prove.json").unlink()
    assert proof_page.gather(evidence, ALL_GREEN, "abc")["tests"] == 0


def test_changed_checks_with_one_reason_are_shown_as_one(evidence):
    weakened = [
        {"where": where, "what": "changed", "why": why} for where, why in (("a.py", "it moved elsewhere"), ("b.py", "it moved elsewhere"), ("c.py", None))
    ]
    change(evidence, "guard/guard.json", weakened=weakened, about=[prove.ledger(prove.ROOT)["promise"][0]["id"]])
    text = proof_page.page(proof_page.gather(evidence, ALL_GREEN, "abc"), "https://example.com/run", evidence)
    assert text.count("It moved elsewhere") == 1
    assert "<strong>2 places</strong><br>It moved elsewhere" in text
    assert "<strong>c.py</strong><br>No reason was given" in text
    assert "About 1 promise<" in text


def test_every_kind_of_test_can_be_named_in_a_promise(project):
    assert prove.names_in(project / "tests/test_limit.py") == {"test_limit", "test_over", "test_under"}
    assert prove.names_in(project / "web/src/add.test.ts") == {"it adds", "it lists"}
    assert prove.names_in(project / "web/walkthrough.mjs") == {"a page opens"}


def test_taking_page_code_away_looks_ten_lines_either_side():
    assert prove.around("web/src/a.tsx", {20}) == set(range(10, 31))


def test_a_run_that_takes_too_long_is_stopped(tmp_path, monkeypatch):
    assert prove.run(["sleep", "0"], tmp_path)
    monkeypatch.setattr(prove, "LONGEST", 0.1)
    assert prove.run(["sleep", "5"], tmp_path) is False


def test_each_promise_is_on_the_page_once_under_its_own_heading(evidence):
    found = proof_page.gather(evidence, ALL_GREEN, "abc")
    text = proof_page.page(found, "https://example.com/run", evidence)
    for promise in found["promises"]:
        assert text.count(proof_page.escape(promise["says"])) == 1
        before = text[: text.index(proof_page.escape(promise["says"]))]
        assert before.rsplit("<h3>", 1)[1].startswith(proof_page.escape(promise["area"]))


def test_a_test_that_fails_before_anything_is_broken_says_why(tmp_path, capsys):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_busy.py").write_text("def test_busy():\n    raise SystemExit('The app did not ' + 'start.')\n")
    with pytest.raises(SystemExit, match="::test_busy"):
        prove.who_runs(tmp_path, set())
    assert "The app did not start." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("caught", "missed", "holds"), [(1, 1, True), (0, 2, False), (2, 1, True), (1, 2, False), (3, 1, True), (2, 2, False), (4, 1, True), (3, 2, False)]
)
def test_a_handful_of_small_breaks_is_judged_as_strictly_as_it_can_be(caught, missed, holds):
    tried = [{"state": "caught"}] * caught + [{"state": "missed"}] * missed
    assert (prove.mutant_problem(tried, 20) is None) == holds


def test_a_break_deep_in_a_long_statement_runs_the_tests_of_the_whole_statement():
    text = "SIZE = 1\ndef go(a):\n    b = a\n    return max(\n        b,\n        SIZE,\n        20,\n    )\n"
    by_line = {1: {"import"}, 3: {"first"}, 4: {"start"}, 6: {"middle"}, 8: {"end"}}
    tests = {line: prove.tests_for(prove.Mutant("go.py", line, 0, 1, "", ""), text, by_line) for line in (3, 4, 7)}
    assert tests == {3: ["first"], 4: ["start"], 7: ["middle", "start"]}


def test_page_code_is_broken_on_the_line_it_says():
    text = "const a = 1;\nconst b = a\n  === 2;\nconst c = true;"
    assert [(mutant.line, mutant.was.strip()) for mutant in prove.mutants_of("go.tsx", text)] == [(3, "==="), (4, "true")]


def test_a_promise_nobody_checked_claims_no_tests(evidence):
    change(evidence, "prove/prove.json", promises=[])
    found = proof_page.gather(evidence, ALL_GREEN, "abc")
    assert {promise["tests"] for promise in found["promises"]} == {0}
    assert "<summary>0 tests" in proof_page.page(found, "https://example.com/run", evidence)
