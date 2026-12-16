"""Regression cases for moved console imports and browser fixtures.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from types import SimpleNamespace
from pathlib import Path

import pytest

from scripts import check_move_tests as guard


def test_1506_eager_import_selects_browser_via_fixture():
    changes = {
        "src/operations_console_app.py": (
            "def home():\n    from src.review.review_workboard_v1 import dashboard_review", ""),
        "src/console/console_home_ui_v1.py": ("", "from src.review.review_workboard_v1 import dashboard_review"),
    }
    fixture = "tests/browser_deploy_check_fixture.py"
    browser = "tests/test_browser_deploy_check.py"
    tests = {
        fixture: "from src.review import review_workboard_v1 as board\nboard.dashboard_review = fake",
        browser: "server = 'tests.browser_deploy_check_fixture:app'",
        "tests/test_unrelated.py": "from src.review.review_workboard_v1 import dashboard_review",
    }
    assert guard.select(changes, tests) == {
        fixture: {"src.review.review_workboard_v1.dashboard_review"},
        browser: {fixture},
    }


@pytest.mark.parametrize("usage", [
    "monkeypatch.setattr(ui.uuid, 'uuid4', replacement)",
    "getattr(ui, 'uuid')",
    "patch('src.operations_console_app.uuid.uuid4')",
    "from src.operations_console_app import uuid as generator",
])
def test_1507_removed_module_alias_selects_review(usage):
    path = "tests/test_review_render_source_reuse.py"
    tests = {path: "import src.operations_console_app as ui\n" + usage}
    changes = {"src/operations_console_app.py": ("import uuid", "")}
    assert guard.select(changes, tests) == {path: {"src.operations_console_app.uuid"}}


def test_moved_handler_in_source_contract_and_changed_fixture_are_selected():
    tests = {
        "tests/test_source.py": "source.split('def ingest_get', 1)",
        "tests/support.py": "value = 1",
        "tests/test_wrapper.py": "from tests.support import value",
    }
    changes = {"src/app.py": ("def register():\n    def ingest_get(): pass", "")}
    assert set(guard.select(changes, tests, ["tests/support.py"])) == set(tests)
    assert guard.select({}, tests) == {}


@pytest.mark.parametrize("code, cases, expected", [
    (1, "", 1), (0, "", 1), (0, "<testcase><skipped/></testcase>", 1), (0, "<testcase/>", 0),
])
def test_required_run_needs_executed_tests(monkeypatch, code, cases, expected):
    def execute(args):
        assert args[-1] == "tests/test_browser.py"
        report = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--junitxml="))
        Path(report).write_text(f"<testsuite>{cases}</testsuite>")
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(guard.subprocess, "run", execute)
    assert guard.run_tests(["tests/test_browser.py"]) == expected


def test_relative_import_and_aliased_patch():
    changes = {
        "src/group/old.py": ("def run():\n    from .reader import lookup as read", ""),
        "src/group/new.py": ("", "from .reader import lookup as read"),
    }
    tests = {
        "tests/support.py": "from src.group import reader as source\npatch.object(source, 'lookup', fake)",
        "tests/test_client.py": "from .support import fake",
    }
    assert guard.select(changes, tests) == {
        "tests/support.py": {"src.group.reader.lookup"},
        "tests/test_client.py": {"tests/support.py"},
    }


def test_moved_post_route_selects_documented_routes_contract():
    contract = "tests/test_domain_workplaces_contract.py"
    tests = {contract: "import ast"}
    original = '@app.post("/review/source-exclusions")\ndef exclude(): pass'
    indirect = 'PATH = "/review/source-exclusions"\n@app.post(PATH)\ndef exclude(): pass'
    changes = {"src/app.py": (original, ""), "src/routes.py": ("", indirect)}
    assert contract in guard.select(changes, tests)
    assert contract in guard.select({"src/app.py": (original, indirect)}, tests)
    registered = 'app.add_api_route("/save", save, methods=["POST"])'
    assert contract in guard.select({"src/app.py": ("", registered)}, tests)
    unrelated = original + '\nclient.post("/outbound")'
    assert contract not in guard.select({"src/app.py": (original, unrelated)}, tests)
