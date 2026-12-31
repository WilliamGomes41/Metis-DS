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


VALID_REPORT = (
    '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
    '<testcase><properties><property name="metis_move_proof" value="passed/1"/>'
    '</properties></testcase></testsuite></testsuites>'
)


def _execute_with_report(monkeypatch, code, xml):
    def execute(args):
        assert args[-1] == "tests/test_browser.py"
        report = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--junitxml="))
        if xml is not None:
            Path(report).write_text(xml)
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(guard.subprocess, "run", execute)
    return guard.run_tests(["tests/test_browser.py"])


@pytest.mark.parametrize("code, cases, expected", [
    (1, "", 1), (0, "", 1), (0, "<testcase><skipped/></testcase>", 1), (0, "<testcase/>", 0),
])
def test_required_run_needs_executed_tests(monkeypatch, code, cases, expected):
    xml = VALID_REPORT if cases == "<testcase/>" else (
        f'<testsuites><testsuite tests="{int(bool(cases))}" failures="0" errors="0" '
        f'skipped="{int("skipped" in cases)}">{cases}</testsuite></testsuites>'
    )
    assert _execute_with_report(monkeypatch, code, xml) == expected


@pytest.mark.parametrize("xml", [
    None, "<invalid", "<testsuites><testsuite/></testsuites>",
    VALID_REPORT.replace('tests="1"', 'tests="2"'),
    VALID_REPORT.replace('passed/1', 'passed/2'),
    VALID_REPORT.replace('<properties>', '<properties><property name="metis_subtest" value="passed"/>'),
    VALID_REPORT.replace('<properties>', '<properties><property name="metis_subtest" value="skipped"/>')
                .replace('tests="1"', 'tests="2"'),
    VALID_REPORT.replace('metis_move_proof', 'other'),
    VALID_REPORT.replace('<testcase>', '<testcase><skipped type="pytest.xfail"/>')
                .replace('skipped="0"', 'skipped="1"'),
    VALID_REPORT.replace('<testcase>', '<testcase><error/>'),
])
def test_move_proof_rejects_bad_reports(monkeypatch, xml):
    assert _execute_with_report(monkeypatch, 0, xml) == 1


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


@pytest.mark.parametrize("source, accepted", [
    ("@pytest.mark.xfail(strict=True, raises=ValueError)\ndef test_case(): raise ValueError", True),
    ("@pytest.mark.xfail(strict=True)\ndef test_case(): assert False", True),
    ("@pytest.mark.xfail(strict=False)\ndef test_case(): assert False", False),
    ("@pytest.mark.xfail(strict=True, run=False)\ndef test_case(): assert False", False),
    ("@pytest.mark.xfail(strict=True)\ndef test_case(): pytest.xfail('dynamic')", False),
    ("def test_case(): pytest.xfail('dynamic')", False),
    ("def test_case(): pytest.skip('real skip')", False),
    ("@pytest.mark.xfail(strict=True)\ndef test_case(): pass", False),
    ("@pytest.mark.xfail(strict=False)\ndef test_case(): pass", False),
    ("@pytest.fixture\ndef broken(): assert False\n"
     "@pytest.mark.xfail(strict=True)\ndef test_case(broken): assert False", False),
    ("def test_case(request):\n    request.node.add_marker(pytest.mark.xfail(strict=True))\n"
     "    assert False", False),
])
def test_move_proof_requires_executed_strict_xfail(tmp_path, monkeypatch, capsys, source, accepted):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    path = tmp_path / "test_synthetic.py"
    path.write_text("import pytest\ndef test_ok(): pass\n" + source + "\n")
    assert guard.run_tests([str(path)]) == (0 if accepted else 1)
    if accepted:
        assert "1 passed, 1 strict xfailed" in capsys.readouterr().out


@pytest.mark.parametrize("options", ["-k test_ok", "--runxfail"])
def test_move_proof_rejects_lost_coverage(tmp_path, monkeypatch, options):
    monkeypatch.setenv("PYTEST_ADDOPTS", options)
    path = tmp_path / "test_synthetic.py"
    path.write_text("import pytest\ndef test_ok(): pass\ndef test_case(): pytest.xfail('dynamic')\n")
    assert guard.run_tests([str(path)]) == 1


def test_move_proof_rejects_lastfailed_filter(tmp_path, monkeypatch):
    first = tmp_path / "test_first.py"
    second = tmp_path / "test_second.py"
    first.write_text("def test_ok(): pass\n")
    second.write_text("def test_other(): pass\n")
    cache = tmp_path / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text('{"test_first.py::test_ok": true}')
    monkeypatch.setenv("PYTEST_ADDOPTS", f"--rootdir={tmp_path} -o cache_dir={tmp_path}/.pytest_cache --lf")
    assert guard.run_tests([str(first), str(second)]) == 1
    assert guard.run_tests([str(first)]) == 1


def test_move_proof_requires_cases_from_every_file(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    first = tmp_path / "test_first.py"
    second = tmp_path / "test_second.py"
    first.write_text("def test_ok(): pass\n")
    second.write_text("# No collected tests\n")
    assert guard.run_tests([str(first), str(second)]) == 1


@pytest.mark.parametrize("inner, after, accepted", [
    ("pass", "pass", True),
    ("pass", "pytest.skip('outer')", False),
    ("pytest.skip('inner')", "pass", False),
    ("assert False", "pass", False),
    ("pass", "pytest.xfail('dynamic')", False),
])
def test_subtest_proof(tmp_path, monkeypatch, inner, after, accepted):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    path = tmp_path / "test_nested.py"
    path.write_text(
        "import pytest\ndef test_nested(subtests):\n"
        "    with subtests.test(): pass\n"
        f"    with subtests.test(): {inner}\n"
        f"    {after}\n"
    )
    assert guard.run_tests([str(path)]) == (0 if accepted else 1)


def test_local_source_inventory_follows_referenced_files_and_contract():
    contract = 'docs/change-contracts/met40-formation-evidence-context.md'
    test = 'tests/test_met40_formation_evidence_contract.py'
    reader = 'src/vorming/processing_evidence_store_v1.py'
    for changed in ([reader], [contract], [contract, reader]):
        assert guard.inventory_tests(changed) == [test]
    assert guard.inventory_tests(['src/unrelated.py']) == []
