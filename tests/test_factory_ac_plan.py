"""Behavioral checks for the pre-build acceptance map."""

import pytest

from scripts import agent_proof as proof

FIRST = "tests/test_future.py::test_first"
SECOND = "tests/test_future.py::test_second"
ROWS = "- [ ] AC1 · First\n- [ ] AC2 · Second"


def plan(first=FIRST, second=SECOND, rows=ROWS, extra=""):
    description = f"{rows}\n"
    if second is not None:
        description += f"AC2 = {second}\n"
    description += f"AC1 = {first}\n"
    linear = dict(team={"id": proof.sync.TEAM_ID}, project={"id": "p"}, identifier="MET-380",
                  archivedAt=None, state={"type": "started"}, assignee={"id": "owner"},
                  description=description + extra)
    return proof.assignment(linear, dict(number=1682, state="open", labels=[{"name": "ready-for-agent"}]))


# release-control-evidence: scope/belofte - Map future nodes in criterion order without running them.
def test_valid_plan_before_implementation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(proof, "verify_mapped", lambda *_: pytest.fail("ran tests"))
    monkeypatch.setattr(proof, "register_verified", lambda *_: pytest.fail("checked off"))
    result = plan()
    assert list(result["tests"].items()) == [("AC1", FIRST), ("AC2", SECOND)]
    assert not result["after_deploy"] and not list(tmp_path.iterdir())


# release-control-evidence: slop - Reject reused evidence and mismatched row numbers.
def test_reject_ambiguous_plan():
    for changes, reason in [
        (dict(second=None), "line 2.*AC2.*missing"),
        (dict(rows=ROWS.replace("AC1", "AC2").replace("AC2 · Second", "AC1 · Second")), "line 1.*AC2.*AC1"),
        (dict(second=FIRST), "line 3.*AC2.*duplicate.*AC1"),
        (dict(extra=f"AC3 = {FIRST}"), "line 5.*AC3.*unknown"),
        (dict(extra=f"AC1 = {FIRST}"), "line 5.*AC1.*duplicate"),
    ]:
        with pytest.raises(ValueError, match=reason):
            plan(**changes)


# release-control-evidence: releasebewijs - Refuse stale text and swapped tests even with identical coverage.
def test_reject_stale_plan():
    old = plan()
    checked = plan(rows=ROWS.replace("[ ]", "[x]"))
    assert proof.validate_map(old, checked) == old["tests"]
    for current in (plan(rows=ROWS.replace("Second", "Changed")), plan(SECOND, FIRST)):
        with pytest.raises(ValueError, match="changed"):
            proof.validate_map(old, current)


def test_keep_observation_open():
    result = plan(second="after-deploy")
    assert proof.validate_map(result, result) == {"AC1": FIRST}
    assert result["after_deploy"] == {"AC2": "open"}
    with pytest.raises(ValueError, match="local"):
        plan("after-deploy", "after-deploy")
    with pytest.raises(ValueError, match="AC2.*pytest"):
        plan(second="after-ci")
