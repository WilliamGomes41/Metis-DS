"""Contracts for the combined local run. No external database, browser or tracker required."""
import fcntl
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scripts import agent_proof
from scripts import check_move_tests as move


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("METIS_LOCAL_WORKERS", "3")
    monkeypatch.setenv("METIS_LOCAL_DEADLINE", str(time.monotonic() + 180))
    monkeypatch.delenv("METIS_MEASURE_OVERLAP", raising=False)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "PYTEST_ADDOPTS", "METIS_LOCAL_RISK"):
        monkeypatch.delenv(key, raising=False)

    def git(*args):
        subprocess.run(["git", *args], check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.name=Local", "-c", "user.email=local@example.test",
        "commit", "--allow-empty", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    Path("tests").mkdir()
    paths = [f"tests/test_{n}.py" for n in range(3)]
    for path in paths:
        Path(path).write_text("def test_case(): pass\n")
    return paths


# release-control-evidence: scope/belofte
def test_complete_parallel_evidence(checkout):
    Path(checkout[0]).write_text("""
import pytest
class TestCases:
    @pytest.mark.parametrize("arg", ["one", "two"])
    def test_case(self, arg):
        assert arg
""")
    Path(checkout[1]).write_text("""
import pytest
@pytest.mark.xfail(strict=True)
def test_known():
    assert False
""")
    Path(checkout[2]).write_text("def test_case(subtests):\n    with subtests.test(i=1): assert True\n")
    report = Path("combined.xml")
    assert move.run_tests(checkout, report) == 0
    root = ET.parse(report)
    assert len(root.findall("testsuite")) == 3
    assert len(root.findall(".//testcase")) == 4
    agent_proof.local_results(report, {"AC1": checkout[0] + "::TestCases::test_case[two]",
                                       "AC2": checkout[2] + "::test_case"})
    with pytest.raises(ValueError):
        agent_proof.local_results(report, {"AC1": checkout[1] + "::test_known"})


# release-control-evidence: slop
def test_inconsistent_reports_are_rejected():
    from scripts import parallel_local_verification as parallel

    expected = {"tests/test_x.py::test_a", "tests/test_x.py::test_b"}
    context = ["head", "base", "environment"]

    def sample():
        suite = ET.Element("testsuite")
        for node in sorted(expected):
            classname, name = agent_proof.junit_identity(node)
            row = ET.SubElement(suite, "testcase", classname=classname, name=name)
            ET.SubElement(ET.SubElement(row, "properties"), "property", name="metis_overlap",
                          value=json.dumps([node, 2, *context]))
        return suite

    parallel.verify_identities(sample(), expected, context)
    for broken in ("missing", "duplicate", "wrong", "junit", "count", "head", "base", "environment"):
        suite = sample()
        prop = suite[0].find(".//property")
        values = json.loads(prop.get("value"))
        if broken == "missing":
            suite.remove(suite[0])
        elif broken == "duplicate":
            suite[1] = suite[0]
        elif broken == "wrong":
            values[0] = "tests/test_y.py::test_a"
            suite[0].set("classname", "tests.test_y")
        elif broken == "junit":
            suite[0].set("name", "test_b")
        else:
            values[["count", "head", "base", "environment"].index(broken) + 1] = "other"
        prop.set("value", json.dumps(values))
        with pytest.raises(ValueError):
            parallel.verify_identities(suite, expected, context)


def test_failed_worker_never_publishes_evidence(checkout):
    report = Path("combined.xml")
    for body in ["assert False", "pytest.skip('unavailable')", "os._exit(3)", "os._exit(0)"]:
        Path(checkout[1]).write_text(f"import os, pytest\ndef test_case(): {body}\n")
        assert move.run_tests(checkout, report) != 0
        assert not report.exists()


# release-control-evidence: releasebewijs
def test_one_deadline_for_all_workers(checkout):
    for index, path in enumerate(checkout):
        Path(path).write_text(f"""
from pathlib import Path
import fcntl
import time
def test_blocked():
    with Path("started-{index}").open("w") as marker:
        fcntl.flock(marker, fcntl.LOCK_EX)
        time.sleep(30)
""")
    program = ("from pathlib import Path\nfrom scripts.check_move_tests import run_tests\n"
               f"raise SystemExit(run_tests({checkout!r}, Path('combined.xml')))")
    command = [sys.executable, "-c", program]
    with pytest.raises(TimeoutError):
        move.bounded(command, time.monotonic() + 10)
    assert len(list(Path(".").glob("started-*"))) == 3
    # SIGKILL targets the whole group. The kernel can reap the parent before
    # closing the workers' descriptors. A surviving worker holds its lock for 30s.
    released_by = time.monotonic() + 1
    for path in Path(".").glob("started-*"):
        with path.open() as marker:
            while True:
                try:
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= released_by:
                        raise
                    time.sleep(0.01)
    assert not Path("combined.xml").exists()


def test_budget_and_serial_boundaries(checkout, monkeypatch):
    from scripts import parallel_local_verification as parallel

    assert parallel.eligible(checkout, Path("combined.xml"), None)
    assert not parallel.eligible(checkout[:2], Path("combined.xml"), None)
    assert not parallel.eligible(checkout, Path("combined.xml"), (["/edit"], []))
    assert not parallel.eligible([*checkout, "tests/test_browser_demo.py"], Path("combined.xml"), None)
    assert not parallel.eligible([*checkout, "tests/test_y.py::test_y"], Path("combined.xml"), None)
    monkeypatch.delenv("METIS_LOCAL_WORKERS")
    assert not parallel.eligible(checkout, Path("combined.xml"), None)
    monkeypatch.setenv("METIS_LOCAL_WORKERS", "3")
    for path in checkout:
        Path(path).write_text("import pytest\n@pytest.mark.parametrize('i', range(110))\ndef test_case(i): pass\n")
    with pytest.raises(ValueError, match="Broad selection"):
        move.run_tests(checkout, Path("combined.xml"))
    assert not Path("combined.xml").exists()


def test_browser_marker_keeps_one_suite(checkout):
    Path(checkout[0]).write_text("import pytest\n@pytest.mark.browser\ndef test_ui(): pass\n")
    report = Path("combined.xml")
    assert move.run_tests(checkout, report) == 0
    assert len(ET.parse(report).findall("testsuite")) == 1


def test_marker_fallback_cannot_lose_planned_test(checkout):
    Path(checkout[0]).write_text("""
import pytest, sys
@pytest.mark.browser
def test_ui(): pass
if '--collect-only' in sys.argv:
    def test_extra(): pass
""")
    report = Path("combined.xml")
    with pytest.raises(ValueError, match="local test evidence"):
        move.run_tests(checkout, report)
    assert not report.exists()


def test_marker_fallback_counts_browser_cost(checkout):
    Path(checkout[0]).write_text("""
import pytest
@pytest.mark.browser
@pytest.mark.parametrize("i", range(5))
def test_ui(i): pass
""")
    with pytest.raises(ValueError, match="Broad selection"):
        move.run_tests(checkout, Path("combined.xml"))
    assert not Path("combined.xml").exists()


def test_collection_budget_includes_characterization(checkout):
    for path in checkout:
        Path(path).write_text("import pytest\n@pytest.mark.parametrize('i', range(25))\ndef test_case(i): pass\n")
    with pytest.raises(ValueError, match="Broad selection"):
        move.run_tests(checkout, Path("combined.xml"), characterization=True)
    assert not Path("combined.xml").exists()


def test_disposable_postgres_preserves_requested_environment(checkout, monkeypatch):
    # Model tests/conftest.py starting a temporary server for one file. The
    # other two workers never need a database, so retain the original input.
    Path("tests/conftest.py").write_text("""
import os
from pathlib import Path

def pytest_collection_modifyitems(config, items):
    if not any(item.nodeid.startswith("tests/test_0.py::") for item in items):
        return
    key = "METIS_TEST_POSTGRES_DSN"
    if not config.option.collectonly and Path("changed-input").exists():
        os.environ[key] = "different-input"
    config._metis_previous_dsn = os.environ.get(key)
    state = Path(str(os.getpid()))
    state.mkdir()
    (state / "state.json").write_text("{}")
    config._metis_postgres_state_dir = state
    config._metis_postgres_dsn = "temporary-" + state.name
    os.environ[key] = config._metis_postgres_dsn
    if not config.option.collectonly and Path("override").exists():
        os.environ[key] = "unrelated"
""")
    key = "METIS_TEST_POSTGRES_DSN"
    monkeypatch.delenv(key, raising=False)
    assert move.run_tests(checkout, Path("automatic.xml")) == 0
    monkeypatch.setenv(key, "unreachable")
    assert move.run_tests(checkout, Path("fallback.xml")) == 0
    Path("override").touch()
    assert move.run_tests(checkout, Path("changed.xml")) != 0
    assert not Path("changed.xml").exists()
    Path("override").rename("changed-input")
    with pytest.raises(ValueError, match="Inconsistent local test evidence"):
        move.run_tests(checkout, Path("input.xml"))
    assert not Path("input.xml").exists()
