"""Local regression selection before push.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import check_move_tests as guard, ci_move_proof


def impact(changes, tests, changed=(), browser=None, production=None):
    required = set()
    selected = guard.select(changes, tests, changed, browser=browser or {},
                            production=production, required=required, local_helpers=True)
    paths = {p for p in selected if Path(p).name.startswith("test_")}
    return paths, guard.missing_evidence(selected, paths, tests, required)


@pytest.mark.parametrize("new", ["def install(app, store)", "def install(app, *, mode=False)",
                                 "async def install(app)", "def install(app=None)"])
def test_changed_contract_follows_callers_and_aliases(new):
    changes = {"src/ui.py": ("def install(app): pass", new + ": pass")}
    production = {"src/bootstrap.py": "from .ui import install as mount\ndef start(): mount(app)"}
    tests = {"tests/test_direct.py": "from src.ui import install as setup\nsetup(app)",
             "tests/test_alias.py": "import src.bootstrap as b\nb.start()",
             "tests/test_patch.py": "patch('src.ui.install')",
             "tests/test_other.py": "from src.ui import unrelated"}
    assert impact(changes, tests, production=production) == (set(tests) - {"tests/test_other.py"}, set())


def test_method_and_constructor():
    old = "class App:\n def __init__(self): pass\n def run(self): pass"
    changes = {"src/ui.py": (old, old.replace("self", "self, x"))}
    assert impact(changes, {"tests/test_app.py": "from src.ui import App\nApp().run()"}) == (
        {"tests/test_app.py"}, set())


def test_changed_route_body_and_renamed_route():
    handler = "@app.get('/edit')\ndef page(): return 1"
    tests = {"tests/test_editor.py": "client.get('/editor') # /edit",
             "tests/test_open.py": "client.get('/edit?q=a')",
             "tests/test_read.py": "client.get('/read')"}
    for new, expected in [(handler, set()), (handler.replace("1", "2"), {"tests/test_open.py"}),
                          (handler.replace("/edit", "/read"), {"tests/test_open.py", "tests/test_read.py"})]:
        assert impact({"src/ui.py": (handler, new)}, tests) == (expected, set())


def test_cjs_and_fixture_chain():
    browser = {"tests/shared.cjs": "page.goto('/docs/1'); require('./runner.cjs')",
               "tests/runner.cjs": "require('./shared.cjs')"}
    tests = {"tests/fixture.py": "script = 'runner.cjs'",
             "tests/test_page.py": "server = 'tests.fixture:app'"}
    changes = {"src/ui.py": ("", "@app.get('/docs/{id}')\ndef page(): pass")}
    assert impact(changes, tests, browser=browser) == ({"tests/test_page.py"}, set())
    assert impact({}, tests, ["tests/shared.cjs"], browser) == ({"tests/test_page.py"}, set())
    del tests["tests/test_page.py"]
    assert impact({}, tests, ["tests/shared.cjs"], browser) == (set(), {"tests/shared.cjs"})


@pytest.mark.parametrize("file", ["human_annotation_scripts.py", "human_annotation_editor.js"])
def test_cache_requires_its_own_suite(file):
    cache = "tests/test_annotation_script_cache.py"
    changed = ["src/vorming/" + file, "tests/test_other.py"]
    tests = {"tests/test_other.py": ""}
    assert impact({}, tests, changed)[1] == {cache}
    tests[cache] = ""
    assert impact({}, tests, changed) == (set(tests), set())


def test_characterization_matches_base_modules():
    baseline = '{"modules":{"src/app.py":{}}}'
    assert guard.characterization(["src/app.py", "src/other.py"], baseline) == ["src/app.py"]
    assert guard.characterization(["src/other.py"], baseline) == []
    assert guard.characterization([guard.BASELINE], baseline) == [guard.BASELINE]


def test_characterization_requires_ci_python(monkeypatch, tmp_path):
    monkeypatch.setenv("METIS_CHARACTERIZATION_PYTHON", str(tmp_path / "missing"))
    assert guard.check_characterization() == 1


def test_cli_blocks_missing_proof_even_with_another_changed_test(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        *args], check=True)

    git("init", "-q")
    Path("src").mkdir()
    Path("tests").mkdir()
    app = Path("src/ui.py")
    app.write_text("def install(app): pass")
    git("add", ".")
    git("commit", "-qm", "base")
    app.write_text("def install(app, store): pass\n@app.get('/view')\ndef show(): pass")
    Path("tests/test_other.py").write_text("def test_other(): assert '/admin/view'.startswith('/admin/')")
    git("add", ".")
    git("commit", "-qm", "change")
    monkeypatch.setattr(sys, "argv", ["check_move_tests.py", "--base", "HEAD^"])
    with pytest.raises(SystemExit) as error:
        guard.main()
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "src.ui.install" in message and "route /view" in message


def test_changed_fixture_cannot_hide_behind_unrelated_test():
    fixture = "tests/browser_ui_fixture.py"
    tests = {fixture: "app = None", "tests/test_other.py": ""}
    assert impact({}, tests, list(tests))[1] == {fixture}
    tests["tests/test_ui.py"] = "server = 'tests.browser_ui_fixture:app'"
    assert impact({}, tests, [fixture]) == ({"tests/test_ui.py"}, set())


def test_asset_reference_in_browser_runner():
    tests = {"tests/test_ui.py": "script = 'check.cjs'", "tests/test_other.py": ""}
    browser = {"tests/check.cjs": "page.goto('/assets/layout.css')"}
    assert impact({}, tests, ["assets/layout.css"], browser) == ({"tests/test_ui.py"}, set())
    assert impact({}, tests, ["tests/check.cjs"]) == ({"tests/test_ui.py"}, set())


@pytest.mark.parametrize("changed", [(), ("tests/test_app.py",)])
def test_method_only_change_follows_instance(changed):
    old = "class App:\n def run(self): pass"
    changes = {"src/ui.py": (old, old.replace("self", "self, mode=None"))}
    tests = {"tests/test_app.py": "from src.ui import App; app = App(); app.run()",
             "tests/test_alias.py": "import src.ui as ui\ndef test_run():\n app: ui.App = ui.App()\n app.run()",
             "tests/test_wrapper.py": "from src.entry import start\nstart()"}
    production = {"src/entry.py": "from .ui import App as UI\ndef start():\n app = UI()\n app.run()"}
    for path, code in tests.items():
        assert impact(changes, {path: code}, changed, production=production) == ({path}, set())


@pytest.mark.parametrize("body", [
    "def first(): app = App()\ndef second(app): app.run()",
    "app = App(); app = other(); app.run()",
    "app = App(); app.stop()",
    "if flag: app = App()\nelse: app.run()",
    "app = App(); del app; app.run()",
    "app = App(); run = lambda app: app.run()",
])
def test_unrelated_instance_is_not_method_evidence(body):
    old = "class App:\n def run(self): pass"
    changes = {"src/ui.py": (old, old.replace("self", "self, mode=None"))}
    tests = {"tests/test_app.py": "from src.ui import App\n" + body}
    assert impact(changes, tests) == (set(), {"src.ui.App.run"})


@pytest.mark.parametrize("url, matches", [
    ("/edit", True), ("/edit?q=1", True), ("/edit#form", True),
    ("https://localhost:8000/edit?next=/admin/edit", True),
    ("/admin/edit", False), ("https://example.org/admin/edit", False),
    ("/editor", False), ("/edit/extra", False), ("/edit/", False),
    ("/search?next=/edit", False), ("/other#/edit", False),
    ("https://example.org?redirect=/edit", False),
])
def test_route_evidence_matches_whole_path(url, matches):
    handler = "@app.get('/edit')\ndef page(): return 1"
    changes = {"src/ui.py": (handler, handler.replace("1", "2"))}
    test = "tests/test_open.py"
    for tests, browser in [
        ({test: f"client.get({url!r})"}, {}),
        ({test: "script = 'open.cjs'"}, {"tests/open.cjs": f"page.goto({url!r})"}),
    ]:
        expected = ({test}, set()) if matches else (set(), {"route /edit"})
        assert impact(changes, tests, browser=browser) == expected
        assert impact(changes, tests, [test], browser=browser)[1] == expected[1]


def test_parameterized_route_respects_path_boundaries():
    changes = {"src/ui.py": ("", "@app.get('/docs/{id}')\ndef page(): pass")}
    tests = {"tests/test_direct.py": "client.get(f'/docs/{doc_id}?view=1')",
             "tests/test_browser.py": "script = 'docs.cjs'",
             "tests/test_admin.py": "client.get('/admin/docs/1')",
             "tests/test_suffix.py": "client.get(f'/admin/{group}/docs/1')",
             "tests/test_nested.py": "client.get('/docs/1/edit')"}
    browser = {"tests/docs.cjs": "page.goto(`${base}/docs/${id}`)"}
    assert impact(changes, tests, browser=browser) == (
        {"tests/test_direct.py", "tests/test_browser.py"}, set())


SIGNATURE = {"src/selection.py": (
    "def select(value, *, legacy=True): pass", "def select(value): pass",
)}
HELPERS = """def build():
    from src.selection import select as choose
    return choose(1)

def bind(): pass
def reset(): pass
"""


def test_isolated_helper_does_not_activate_unrelated_conftest_paths():
    tests = {
        "tests/helpers.py": HELPERS,
        "tests/setup.py": "from .helpers import bind",
        "tests/conftest.py": "from tests.helpers import reset\nfrom .setup import bind",
        "tests/test_actual.py": "from .helpers import build\nbuild()",
        "tests/test_unrelated.py": "from .helpers import reset",
    }
    assert impact(SIGNATURE, tests) == ({"tests/test_actual.py"}, set())
    assert ci_move_proof.selection(SIGNATURE, tests) == {"tests/test_actual.py", "tests/test_unrelated.py"}


def test_helper_consumers_follow_aliases_and_real_conftest_dependencies():
    tests = {
        "tests/helpers.py": HELPERS,
        "tests/export.py": "from .helpers import build as prepare",
        "tests/test_alias.py": "from .export import prepare as run\nrun()",
        "tests/test_other.py": "",
        "tests/sub/conftest.py": "from ..helpers import build as setup",
        "tests/sub/test_subtree.py": "",
    }
    assert impact(SIGNATURE, tests) == ({"tests/test_alias.py", "tests/sub/test_subtree.py"}, set())
    tests["tests/conftest.py"] = "from tests.export import prepare"
    assert impact(SIGNATURE, tests) == (
        {"tests/test_alias.py", "tests/test_other.py", "tests/sub/test_subtree.py"}, set())


def test_uncertain_or_shared_helper_keeps_broad_selection():
    helper = "tests/helpers.py"
    # A directly selected test must not mask a second caller loaded through a fixture.
    for imports, lookup in [
        ("from importlib import import_module", "import_module(reset.__module__)"),
        ("import inspect", "inspect.getmodule(object=reset)"),
        ("from inspect import getmodule as lookup", "lookup(object=reset)"),
        ("import sys\nalias = reset", "sys.modules[alias.__module__]"),
    ]:
        tests = {
            helper: HELPERS,
            "tests/conftest.py": (
                f"import pytest\nfrom .helpers import reset\n{imports}\n"
                f"@pytest.fixture\ndef prepared(): return {lookup}.build()"
            ),
            "tests/test_direct.py": "from src.selection import select",
            "tests/test_real.py": "def test_real(prepared): assert prepared",
        }
        assert impact(SIGNATURE, tests) == ({"tests/test_direct.py", "tests/test_real.py"}, set()), lookup
    for source, consumer, changed in [
        ("@pytest.fixture\n" + HELPERS, "from .helpers import bind", []),
        ("from src.selection import select\n" + HELPERS, "from .helpers import reset", []),
        (HELPERS + "alias = build", "from .helpers import alias", []),
        (HELPERS + "def wrap(): return build()", "from .helpers import wrap", []),
        (HELPERS + "def wrap(): return globals()[name]()", "from .helpers import wrap", []),
        (HELPERS + "def wrap(): return getattr(sys.modules[__name__], key)()", "from .helpers import wrap", []),
        (HELPERS + "def wrap():\n from src.selection import select\n return select(2)",
         "from .helpers import wrap", []),
        (HELPERS, "from .helpers import reset", [helper]),
        (HELPERS, "from .helpers import *", []),
        (HELPERS, "from tests import helpers as h\ngetattr(h, name)()", []),
        (HELPERS, "import tests.helpers as h\nh.build()", []),
        (HELPERS, "import tests.helpers\ngetattr(tests.helpers, name)()", []),
        (HELPERS, "from .helpers import reset\nreset.__globals__[key]()", []),
        (HELPERS, "patch('tests.helpers.build')", []),
    ]:
        tests = {helper: source, "tests/conftest.py": consumer, "tests/test_suite.py": ""}
        assert impact(SIGNATURE, tests, changed) == ({"tests/test_suite.py"}, set()), consumer


def test_unrelated_import_cannot_supply_signature_evidence():
    tests = {"tests/helpers.py": HELPERS, "tests/test_other.py": "from .helpers import bind"}
    assert impact(SIGNATURE, tests) == (set(), {"src.selection.select"})


def test_signature_change_preserves_direct_and_indirect_consumers():
    production = {"src/formation.py": "from .selection import select\ndef prepare(): return select(1)"}
    tests = {
        "tests/helpers.py": HELPERS,
        "tests/test_direct.py": "from src.selection import select",
        "tests/test_indirect.py": "from src.formation import prepare",
        "tests/test_fixture.py": "from .helpers import build as make\nmake()",
        "tests/test_other.py": "from .helpers import reset",
        "tests/test_changed.py": "",
    }
    assert impact(SIGNATURE, tests, ["tests/test_changed.py"], production=production) == ({
        "tests/test_direct.py", "tests/test_indirect.py", "tests/test_fixture.py", "tests/test_changed.py",
    }, set())


def test_second_dependency_restores_whole_module_regardless_of_visit_order():
    tests = {
        "tests/common.py": "def value(): return 1",
        "tests/helpers.py": HELPERS + "from .common import value",
        "tests/test_other.py": "from .helpers import reset",
        "tests/test_actual.py": "from .helpers import build",
    }
    for order in [tests, dict(reversed(tests.items()))]:
        assert impact(SIGNATURE, order, ["tests/common.py"]) == (
            {"tests/test_actual.py", "tests/test_other.py"}, set())
