"""Contract tests for the local prepare and pre-push boundary."""
import json
import sys
import time

import pytest

from scripts import agent_proof as proof
from scripts import check_move_tests as move


# release-control-evidence: scope/belofte
def test_route_scope():
    path = "tests/test_open.py"
    source = b"""
def test_open():
    client.get('/open?view=1')
def test_other():
    client.get('/other')
"""
    route = {"route /open"}
    target = path + "::test_open"
    assert move.route_nodes(path, source, route) == [target]
    assert move.include_mapped([target], [target, path + "::test_other"]) == [target, path + "::test_other"]
    assert move.include_mapped([path], [target]) == [path]
    assert move.route_nodes(path, source, route | {"changed"}) == [path]
    for extra in (b"def helper(): return '/open'", b"URL='/open'", b"alias = test_open"):
        assert move.route_nodes(path, source + extra, route) == [path]
    launcher = source + b"browser = 'launch.cjs'"
    assert move.local_selection([path], {path: launcher}, {path: route}, {"tests/launch.cjs": b""}) == [path]


# release-control-evidence: slop
def test_budget(tmp_path):
    move.check_budget(10, 0, 300, "")
    for count, browsers in [(574, 0), (35, 35), (5, 1)]:
        with pytest.raises(ValueError, match="Broad selection"):
            move.check_budget(count, browsers, 59, " ")
    move.check_budget(574, 0, 300, "Reproduce order dependency in session cleanup")
    marker = tmp_path / "ran"
    with pytest.raises(TimeoutError):
        move.bounded([sys.executable, "-c", f"open({str(marker)!r},'w')"], time.monotonic() - 1)
    assert not marker.exists()
    with pytest.raises(TimeoutError):
        move.bounded([sys.executable, "-c", "import time; time.sleep(10)"], time.monotonic() + 0.1)


# release-control-evidence: releasebewijs
def test_reuse(tmp_path, monkeypatch):
    tests = {"AC1": "tests/test_example.py::test_delivery"}
    plan = dict(linear="MET-412", github=1713, tests=tests, after_deploy={}, project="p", criteria={"AC1": "h"})
    path = tmp_path / "assignment.json"
    report = path.with_suffix(".xml")
    report.write_text('<testsuite><testcase classname="tests.test_example" name="test_delivery"/></testsuite>')
    record = dict(mode="combined", assignment=plan, head="abc", base="def", branch="work", confirmed=["AC1"], issued=time.time())
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "LINEAR_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(proof, "assignment_path", lambda: path)
    monkeypatch.setattr(proof, "snapshot", lambda *_: None)
    monkeypatch.setattr(proof, "git", lambda op, *_: "work" if op == "branch" else json.dumps(plan))
    monkeypatch.setattr(proof, "verify_local", lambda *_: pytest.fail("duplicate execution"))
    args = ("origin", proof.sync.REPO_URL, ["refs/heads/work abc refs/heads/work def"])
    record["verification"] = proof.local_context(record, report)
    path.write_text(json.dumps(record))
    proof.push(*args)
    with monkeypatch.context() as change:
        change.setenv("METIS_BROWSER_EXECUTABLE", "different")
        with pytest.raises(ValueError, match="environment"):
            proof.push(*args)
    with pytest.raises(ValueError):
        proof.verify_receipt(dict(record, head="other"), report)
    path.write_text(json.dumps({k: v for k, v in record.items() if k != "verification"}))
    with pytest.raises(ValueError):
        proof.push(*args)
    path.write_text(json.dumps(record))
    report.write_text("<testsuite/>")
    with pytest.raises(ValueError):
        proof.push(*args)
    report.unlink()
    with pytest.raises(ValueError):
        proof.push(*args)


def test_browser_matrix_keeps_shared_and_indirect_dependencies():
    path = "tests/test_browser_matrix.py"
    source = """
@pytest.mark.parametrize('fixture,script', [('a','first.cjs'), ('b','second.cjs'), ('c','third.cjs')])
def test_launch(fixture, script):
    launch(script)
    if script == 'second.cjs':
        launch('extra.cjs')
"""
    browser = {"tests/first.cjs": "require('helper.cjs')", "tests/helper.cjs": "fetch('/open')",
               "tests/second.cjs": "", "tests/third.cjs": "", "tests/extra.cjs": ""}
    changes = {"src/ui.py": ("", "@app.get('/open')\ndef page(): pass")}
    reasons = {"route /open", "tests/extra.cjs"}
    def select(new, signals):
        return move.browser_nodes(path, source, new, signals, browser, ["tests/extra.cjs"], changes)

    first, second, third = [path + "::test_launch[" + case + "]" for case in
                            ("a-first.cjs", "b-second.cjs", "c-third.cjs")]
    assert select(source, reasons) == [first, second]
    assert select(source.replace("launch(script)", "other(script)"), reasons | {"changed"}) == [first, second, third]
    assert select(source, reasons | {"tests/missing.cjs"}) == [path]
