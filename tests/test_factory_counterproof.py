"""MET-381: synthetic readback, modelled on Nox job identity and selection checks."""

import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def readback():
    selection = os.environ.get("METIS_PILOT_SELECTION")
    if selection is None:
        return None
    targets = json.loads(Path("targets.json").read_text())
    assert selection in ("selected", "first")
    chosen = next(t for t in targets if t["kind"] == "definition")
    row = targets[0] if selection == "first" else next(t for t in targets if t["span"] == chosen["span"])
    return row["status"], row["id"]


# release-control-evidence: scope/belofte - same success status, different selected target.
def test_detect_wrong_target(readback):
    if readback is not None:
        status, target = readback
        assert status == 200
        assert target == "B", "selected target B was read back as A"
        return

    from scripts import factory_counterproof as pilot
    result = pilot.exercise("AC1")
    assert (result["correct"], result["changed"]) == ("passed", "wrong-target")
    pilot.verify("AC1", result)


# release-control-evidence: slop - a status-only check must be rejected.
def test_reject_vacuous_test(readback):
    if readback is not None:
        assert readback[0] == 200
        return

    from scripts import factory_counterproof as pilot
    result = pilot.exercise("AC2")
    assert (result["correct"], result["changed"]) == ("passed", "passed")
    with pytest.raises(ValueError, match="unnoticed"):
        pilot.verify("AC2", result)


def test_reject_unrelated_failure():
    from scripts import factory_counterproof as pilot
    node = pilot.binding("AC1")["node"]
    for source, expected in [
        ("def test_detect_wrong_target(missing_fixture): assert missing_fixture", "error"),
        ("import nonexistent_metis_pilot_dependency", "error"),
        ("import pytest\ndef test_detect_wrong_target(): pytest.skip()", "skipped"),
        ("def test_detect_wrong_target(): assert False, 'unrelated'", "unexpected-failure"),
        ("import time\ndef test_detect_wrong_target(): time.sleep(20)", "timeout"),
    ]:
        changed = pilot.run_case(node, source.encode(), "first", timeout=1 if expected == "timeout" else 15)
        assert changed == expected
        with pytest.raises(ValueError, match="Unrelated"):
            pilot.verify("AC1", dict(pilot.binding("AC1"), correct="passed", changed=changed))
    failed = pilot.run_case(node, b"def test_detect_wrong_target(): assert False", "selected")
    assert failed == "unexpected-failure"
    with pytest.raises(ValueError, match="Correct case"):
        pilot.verify("AC1", dict(pilot.binding("AC1"), correct=failed, changed="wrong-target"))


# release-control-evidence: releasebewijs - reject reuse across tests or commits.
def test_bind_counterproof():
    from scripts import factory_counterproof as pilot
    result = pilot.exercise("AC1")
    pilot.verify("AC1", result)
    assert set(result) == {"ac", "node", "revision", "criterion", "deviation", "assertion", "correct", "changed"}
    with pytest.raises(ValueError, match="mismatched"):
        pilot.verify("AC2", result)
    for field in ("revision", "node", "criterion", "deviation", "assertion"):
        with pytest.raises(ValueError, match="mismatched"):
            pilot.verify("AC1", dict(result, **{field: "0" * 40}))
