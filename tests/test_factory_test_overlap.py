"""Measure real pytest runs in a disposable checkout, without a remote."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import pytest

from scripts import agent_proof as proof

ROOT = Path(__file__).resolve().parents[1]
FILE = "tests/test_sample.py"
SHARED = FILE + "::test_shared"
OTHER = "tests/test_other.py::test_shared"
FIRST = FILE + "::TestFirst::test_case[a]"
SECOND = FILE + "::TestSecond::test_case[a]"


def commit():
    proof.git("add", "tests")
    proof.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    return proof.git("rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key != "PATH":
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.chdir(tmp_path)
    proof.git("init", "-q", "-b", "work")
    Path("scripts").mkdir()
    shutil.copy(ROOT / "scripts/check_move_tests.py", "scripts")
    Path("tests").mkdir()
    Path("tests/test_other.py").write_text("""
import os
def test_shared():
    assert not os.getenv('FAIL_MAPPED')
""")
    base = commit()
    proof.git("update-ref", "refs/remotes/origin/main", base)
    Path(FILE).write_text("""
import pytest
def test_shared():
    pass
class TestFirst:
    @pytest.mark.parametrize("value", ["a", "b"])
    def test_case(self, value):
        pass
class TestSecond(TestFirst):
    pass
""")
    commit()
    return base


def measure(base, move, mapped):
    for name, nodes in (("move", move), ("acceptance", mapped)):
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "scripts.pytest_overlap",
                        f"--junitxml={name}.xml", *nodes], check=True)
    return proof.compare_overlap(".", proof.git("rev-parse", "HEAD"), base, dict(enumerate(mapped)))


# release-control-evidence: scope/belofte - count calls and measure each pytest phase separately.
def test_count_exact_invocations(checkout):
    result = measure(checkout, [SHARED, FIRST], [SHARED, OTHER])
    assert result["executions"] == 4 and result["unique"] == 3 and result["repetitions"] == 1
    assert result["shared"] == [SHARED]
    for phase, node in (("move", FIRST), ("mapped", OTHER)):
        assert result[phase]["only"] == [node]
        assert result[phase]["seconds"] > 0


# release-control-evidence: slop - a common filename or short test name proves nothing.
def test_separate_parameters(checkout):
    result = measure(checkout, [SHARED, FIRST], [OTHER, SECOND, FIRST.replace("[a]", "[b]")])
    assert result["unique"] == 5 and result["repetitions"] == 0 and not result["shared"]


def test_reject_incomparable_results(checkout):
    tests = {"AC1": SHARED}
    assert measure(checkout, [SHARED], [SHARED])["status"] == "complete"
    path = Path("acceptance.xml")
    original = path.read_bytes()
    for index in (2, 3, 4):  # commit, base, test environment
        suite = ET.fromstring(original)
        prop = suite.find(".//property[@name='metis_overlap']")
        values = json.loads(prop.attrib["value"])
        values[index] = "changed"
        prop.set("value", json.dumps(values))
        ET.ElementTree(suite).write(path)
        assert proof.compare_overlap(".", proof.git("rev-parse", "HEAD"), checkout, tests) == {"status": "incomparable"}
    for tag in ("skipped", "failure", "error", "missing"):
        suite = ET.fromstring(original).find("testsuite")
        case = suite.find("testcase")
        if tag == "missing":
            suite.remove(case)
        else:
            ET.SubElement(case, tag)
        tree = ET.Element("testsuites")
        tree.append(suite)
        ET.ElementTree(tree).write(path)
        assert proof.compare_overlap(".", proof.git("rev-parse", "HEAD"), checkout, tests) == {"status": "incomplete"}
    path.unlink()
    assert proof.compare_overlap(".", proof.git("rev-parse", "HEAD"), checkout, tests) == {"status": "incomplete"}


# release-control-evidence: releasebewijs - run both gates, including a mapped-only failure.
def test_preserve_push_gate(checkout, monkeypatch, capfd):
    head = proof.git("rev-parse", "HEAD")
    tests = {"AC1": SHARED, "AC2": OTHER}
    plan = dict(linear="MET-1", github=1, project="p", criteria=dict.fromkeys(tests, "hash"),
                tests=tests, after_deploy={})
    path = Path("confirmation.json")
    record = dict(assignment=plan, confirmed=sorted(tests), branch="work", head=head,
                  base=checkout, issued=time.time())
    monkeypatch.setattr(proof, "assignment_path", lambda: path)
    monkeypatch.setattr(proof, "snapshot", lambda *_: None)
    git = proof.git
    monkeypatch.setattr(proof, "git", lambda *args: json.dumps(plan) if args[0] == "show" else git(*args))
    run = subprocess.run
    selections = []

    def local(argv, **kwargs):
        if argv[0] == sys.executable:
            if argv[1] == "scripts/check_move_tests.py":
                selections.append(argv[1:4])
            elif argv[1:3] == ["-m", "pytest"] and "--junitxml=" in argv[4]:
                selections.append(argv[-2:])
            else:
                return
        return run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", local)
    args = ("origin", proof.sync.REPO_URL, [f"refs/heads/work {head} refs/heads/work {checkout}"])
    for enabled in ("0", "1"):
        monkeypatch.setenv("METIS_MEASURE_OVERLAP", enabled)
        path.write_text(json.dumps(dict(record, confirmed=[])))
        with pytest.raises(ValueError, match="Missing Linear confirmation"):
            proof.push(*args)
        assert not selections
        path.write_text(json.dumps(record))
        for fail in ("", "1"):
            monkeypatch.setenv("FAIL_MAPPED", fail)
            if fail:
                with pytest.raises(subprocess.CalledProcessError) as error:
                    proof.push(*args)
                assert error.value.cmd[-2:] == list(tests.values())
            else:
                proof.push(*args)
            output = capfd.readouterr().out
            assert ("PASS MET-1" in output) == (not fail)
            assert "Move proof: 5 passed" in output
            assert selections == [["scripts/check_move_tests.py", "--base", checkout], list(tests.values())]
            selections.clear()
            assert json.loads(path.read_text()) == record
            assert ("Local push overlap" in output) == (enabled == "1")
            if enabled == "1":
                result = json.loads(output.split("Local push overlap ")[1].splitlines()[0])
                if fail:
                    assert result == {"status": "incomplete"}
                else:
                    assert result["shared"] == [SHARED] and result["executions"] == 7
