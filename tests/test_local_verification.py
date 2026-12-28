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


def test_console_startup_preflight():
    # PR #1754 changed only the startup test and documentation.
    startup = "tests/test_console_auth_startup.py"
    recovery = "tests/test_bounded_processing_lifecycle.py"
    browser = "tests/test_browser_knowledge_context.py"
    restart = recovery + "::test_initial_process_interruption_leaves_durable_recoverable_reservation"
    card = (browser + "::test_desktop_mobile_review_context_exact_revision_and_separate_paths"
            "[tests.browser_annotation_document_check_fixture-browser_annotation_document_check.cjs]")

    def targets(change, *paths):
        return move.local_selection(paths, {p: b"" for p in paths},
                                    {p: {"changed"} for p in paths}, {}, changed=[change])

    expected = [startup, restart, card]
    for changed in (startup, "src/console_asgi.py", "src/console_auth_config.py",
                    "tests/production_support.py", "tests/test_console_auth_composition.py"):
        assert targets(changed, startup) == expected
    assert move.include_mapped(expected, [card, restart]) == expected
    assert targets(startup, startup, recovery, browser) == [startup, recovery, browser]
    assert targets("tests/test_other.py", "tests/test_other.py") == ["tests/test_other.py"]


# release-control-evidence: slop
def test_budget(tmp_path):
    move.check_budget(10, 0, 300, "", characterization=True)
    with pytest.raises(ValueError, match="Broad selection"):
        move.check_budget(5, 4, 300, "", characterization=True)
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


def test_error_route_scope_requires_changed_mapped_test():
    path = "tests/test_endpoint.py"
    mapped = [path + "::test_error"]
    before = """
@app.get('/same')
def read(): return 200
@app.post('/same')
def edit():
    try: return save()
    except ConsoleError: return 403
"""
    after = before.replace("return 403", "return 401")
    signals = {path: {"changed", "route /same"}}
    changes = {"src/ui.py": (before, after)}
    assert move.error_routes(changes, mapped, signals) == {("POST", "/same")}
    assert not move.error_routes(changes, [], signals)
    assert not move.error_routes(changes, mapped, {path: {"route /same"}})
    for changed in (after.replace("save()", "overwrite()"), after.replace("post", "get"),
                    after.replace("ConsoleError", "Exception")):
        assert not move.error_routes({"src/ui.py": (before, changed)}, mapped, signals)


def test_missing_mapped_response_blocks_proof():
    from types import SimpleNamespace
    route = [["POST", "/same"]]
    config = SimpleNamespace(getoption=lambda key: json.dumps([route, []]),
                             metis_observed={("POST", "/same", 401), ("GET", "/same", 403)})
    session = SimpleNamespace(config=config, exitstatus=0)
    move.pytest_sessionfinish(session, 0)
    assert session.exitstatus == 1
    config.metis_observed.add(("POST", "/same", 403))
    session.exitstatus = 0
    move.pytest_sessionfinish(session, 0)
    assert session.exitstatus == 0


def test_mapped_http_proof_observes_test_body(tmp_path, monkeypatch):
    import os
    import subprocess
    path = tmp_path / "test_request.py"
    path.write_text("""
from fastapi import FastAPI, Response
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

def test_request():
    app = FastAPI()
    @app.get("/other")
    def other():
        return Response(status_code=403)
    @app.post("/same")
    def send(code: int):
        if code == 403 and False:
            return RedirectResponse("/other", status_code=303)
        return Response(status_code=code)
    with TestClient(app) as client:
        for code in (401, 403):
            assert client.post("/same", params={"code": code}).status_code == code
""")
    monkeypatch.setenv("METIS_LOCAL_DEADLINE", str(time.monotonic() + 30))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTHONPATH", os.getcwd())
    node = "test_request.py::test_request"
    args = [sys.executable, "-m", "pytest", "-q", "-p", "scripts.check_move_tests",
            "--metis-route-proof", json.dumps([[["POST", "/same"]], [node]]), node]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0 and "Verified mapped HTTP responses: 2" in result.stdout, result
    path.write_text(path.read_text().replace("and False", "and True"))
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert result.returncode and "Missing mapped HTTP evidence" in result.stdout


def test_receipt_survives_git_pre_push_path(tmp_path, monkeypatch):
    """Use a real Git hook and local remote, without network or tracker access."""
    import os
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("GIT_") or name in {"GH_TOKEN", "GITHUB_TOKEN", "LINEAR_API_KEY"}:
            monkeypatch.delenv(name)
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    proof.git("init", "-q", "-b", "work")
    proof.git("init", "-q", "--bare", "remote.git")
    proof.git("-c", "user.name=Test", "-c", "user.email=test@example.org",
              "commit", "--allow-empty", "-qm", "test")
    proof.git("config", "core.hooksPath", ".git/hooks")
    hook = Path(".git/hooks/pre-push")
    hook.write_text("""#!/bin/sh
exec python -c '
from scripts import agent_proof as proof
from pathlib import Path
proof.verify_receipt(proof.read_json(Path("receipt.json").read_text()), Path("proof.xml"))
print("verified by hook")
'
""")
    hook.chmod(0o755)
    report = Path("proof.xml")
    report.write_text('<testsuite><testcase classname="tests.test_example" name="test_delivery"/></testsuite>')
    record = {"assignment": {"tests": {"AC1": "tests/test_example.py::test_delivery"}}}
    record["verification"] = proof.local_context(record, report)
    Path("receipt.json").write_text(json.dumps(record))
    command = ["git", "push", "--dry-run", "remote.git", "HEAD:refs/heads/work"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0 and "verified by hook" in result.stdout + result.stderr, result.stderr
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + str(tmp_path))
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert result.returncode and "changed local environment" in result.stderr


def test_browser_scope():
    shared = "tests/conftest.py"
    paths = [shared, "tests/test_ui.py"]
    before = "def fixture(): return 1\n"
    after = before + """
@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    marker = item.get_closest_marker("browser")
    if marker is None:
        return
    check(marker)
"""
    fixture = "@pytest.fixture\ndef shared_user(): return 1"
    base = {shared: before, paths[1]: fixture}

    def eligible(source, **changes):
        return move.browser_scope(paths, {shared: source, paths[1]: fixture, **changes}, base.get)

    assert eligible(after)
    assert not eligible(after.replace("return 1", "return 2"))
    assert not eligible(after.replace("return\n", "skip()\n"))
    assert not eligible(after + "def pytest_sessionstart(): pass")
    assert not eligible(after, **{paths[1]: fixture.replace("1", "2")})
    assert not move.browser_scope(paths, {shared: after}, base.get)
    base[paths[1]] = fixture.replace("return 1", """
    if not os.environ.get('METIS_PLAYWRIGHT_MODULE'):
        pytest.skip('Requires Chromium')
    return 1""")
    assert eligible(after)
    assert not eligible(after, **{paths[1]: fixture.replace("1", "2")})
    base[paths[1]] = base[paths[1]].replace("METIS_PLAYWRIGHT_MODULE", "OTHER")
    assert not eligible(after)
    for extra in ("src/ui.py", "tests/support.py", "tests/launch.cjs"):
        assert not move.browser_scope(paths + [extra], {**base, shared: after, extra: ""}, base.get)


def test_browser_sample():
    ordinary, first, second, mapped, other = [
        f"tests/test_ui.py::test_case[{i}]" for i in range(5)]
    rows = [(ordinary, None), (first, "module"), (second, "module"),
            (mapped, "module"), (other, "both")]
    nodes = move.browser_sample(["tests/test_ui.py"], rows)
    assert move.include_mapped(nodes, [ordinary, mapped]) == [ordinary, first, other, mapped]


def test_changed_browser_behavior_is_never_sampled_out():
    path = "tests/test_ui.py"
    source = """
import pytest
pytestmark = pytest.mark.skipif(not os.environ.get('METIS_PLAYWRIGHT_MODULE'), reason='Requires browser')
def helper(): return True
def test_first(): pass
def test_second(): assert helper()
"""
    migrated = source.replace(source.splitlines()[2], "pytestmark = pytest.mark.browser")
    rows = [(path + "::test_first", "module"), (path + "::test_second", "module")]

    def selection(current):
        required = move.changed_browser_modules([path], {path: current}, lambda p: source)
        return move.browser_sample([path], rows, required)

    assert selection(migrated) == [rows[0][0]]
    for changed in (migrated.replace("assert helper()", "assert False"),
                    migrated.replace("return True", "return False")):
        assert selection(changed) == [node for node, _ in rows]


def test_browser_sample_incomplete():
    path = "tests/test_ui.py"
    case = (path + "::test_ui", "module")
    for rows in ([], [case, case], [(case[0], None)], [("other.py::test_other", "module")]):
        with pytest.raises(ValueError):
            move.browser_sample([path], rows)


def test_browser_collection_preserves_parameters(tmp_path, monkeypatch):
    import os
    import subprocess
    monkeypatch.setenv("PYTHONPATH", os.getcwd())
    monkeypatch.chdir(tmp_path)
    path = "test_ui.py"
    (tmp_path / path).write_text("""
import pytest

@pytest.mark.parametrize("case", [0, pytest.param(1, marks=pytest.mark.browser),
                                  pytest.param(2, marks=pytest.mark.browser)])
def test_ui(case):
    raise AssertionError("Collection must not execute tests")
""")
    assert move.collect_browser_sample([path]) == ["test_ui.py::test_ui[0]", "test_ui.py::test_ui[1]"]
    monkeypatch.setenv("PYTEST_ADDOPTS", "-m browser")
    with pytest.raises(subprocess.CalledProcessError):
        move.collect_browser_sample([path])
