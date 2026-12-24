"""Run python -m scripts.factory_counterproof from a clean Metis checkout.

The second probe is a negative control. Its two passes must be rejected.
Only synthetic identifiers and outcomes leave the temporary test directory.
"""

import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from scripts import agent_proof as proof

PILOT = "tests/test_factory_counterproof.py"
ASSERTION = "selected target B was read back as A"
DEVIATION = "first-instead-of-selected"
ROOT = Path(__file__).resolve().parents[1]
MAP = proof.MAP.format(1684)
NOX = "tests/nox_pilot/plan.json"
PROBES = {"AC1": "test_detect_wrong_target", "AC2": "test_reject_vacuous_test"}


def binding(ac):
    proof.require(ac in PROBES, "Outside pilot")
    plan = proof.read_json((ROOT / MAP).read_bytes())
    node = proof.validate_map(plan, plan)[ac]
    proof.require(plan["linear"] == "MET-381" and plan["github"] == 1684
                  and node == f"{PILOT}::{PROBES[ac]}", "Unexpected pilot mapping")
    return dict(ac=ac, node=node, revision=proof.git("rev-parse", "HEAD"),
                criterion=plan["criteria"][ac], deviation=DEVIATION, assertion=ASSERTION)


def selection_fixture():
    # The Nox pilot extends #1673's annotation fixture with these two selections.
    # Retain only their kind and range. As in #1665, both lookups return HTTP 200.
    cases = json.loads((ROOT / NOX).read_bytes())["cases"][:2]
    targets = []
    for key, (kind, text, start, end, quote, _) in zip(("A", "B"), cases, strict=True):
        proof.require(text[start:end] == quote and start < end, "Invalid Nox selection")
        targets.append(dict(id=key, kind=kind, span=[start, end], status=200))
    proof.require([t["kind"] for t in targets] == ["recommendation", "definition"],
                  "Expected Nox recommendation and definition")
    return json.dumps(targets)


def run_case(node, source, selection, *, timeout=15):
    """Run one exact node. Only the outcome leaves the temporary directory."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / PILOT
        path.parent.mkdir()
        path.write_bytes(source)
        (root / "targets.json").write_text(selection_fixture())
        report = root / "case.xml"
        try:
            run = subprocess.run(
                [sys.executable, "-I", "-m", "pytest", "--noconftest", "--assert=plain",
                 "-p", "no:cacheprovider", "--junitxml=case.xml", node],
                cwd=root, env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "METIS_PILOT_SELECTION": selection,
                               "HOME": directory, "TMPDIR": directory},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return "timeout"
        if not report.exists():
            return "no-report"
        cases = list(ET.parse(report).iter("testcase"))
        if len(cases) != 1:
            return "invalid-report"
        case = cases[0]
        if case.find("error") is not None or (case.get("classname"), case.get("name")) != proof.junit_identity(node):
            return "error"
        if case.find("skipped") is not None:
            return "skipped"
        failure = case.find("failure")
        if run.returncode == 0 and failure is None:
            return "passed"
        if run.returncode == 1 and failure is not None and failure.get("message") == "AssertionError: " + ASSERTION:
            return "wrong-target"
        return "unexpected-failure"


def exercise(ac):
    expected = binding(ac)
    source = (ROOT / PILOT).read_bytes()
    correct, changed = (run_case(expected["node"], source, selection)
                        for selection in ("selected", "first"))
    return dict(expected, correct=correct, changed=changed)


def verify(ac, result):
    expected = binding(ac)
    proof.require(result.get("correct") == "passed", "Correct case failed")
    proof.require(result.get("changed") != "passed", "Wrong target went unnoticed")
    proof.require(result == dict(expected, correct="passed", changed="wrong-target"),
                  "Unrelated failure or mismatched evidence")


def main():
    paths = (PILOT, MAP, NOX, "scripts/factory_counterproof.py", "scripts/agent_proof.py")
    revision = proof.git("rev-parse", "HEAD")
    proof.require(not proof.git("status", "--porcelain", "--", *paths), "Uncommitted pilot input")
    strong, weak = exercise("AC1"), exercise("AC2")
    verify("AC1", strong)
    proof.require(weak == dict(binding("AC2"), correct="passed", changed="passed"),
                  "Unexpected negative control")
    proof.require(revision == proof.git("rev-parse", "HEAD") and
                  not proof.git("status", "--porcelain", "--", *paths), "Pilot inputs changed")
    print(json.dumps([dict(strong, verdict="detected"), dict(weak, verdict="unnoticed")]))


if __name__ == "__main__":
    main()
