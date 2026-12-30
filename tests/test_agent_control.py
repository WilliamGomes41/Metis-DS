"""Behavioral checks for the controller, including rejected stale evidence.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from datetime import datetime
import base64
import json
from pathlib import Path
import subprocess
import sys
import os

import pytest
import yaml

from scripts import agent_control as control
from scripts import agent_proof as proof
from scripts import linear_github_sync as sync


BASE, HEAD = "a" * 40, "b" * 40
BRANCH = "work/1340-agent-proof"
NODE = "tests/test_example.py::test_delivery"
REP = "2026-12-18T12:00:00Z"


def active():
    linear = dict(team={"id": sync.TEAM_ID}, project={"id": "p"}, identifier="MET-211",
                  archivedAt=None, state={"type": "started"}, assignee={"id": "user"},
                  description=f"- [ ] Example\n- [ ] Na uitrol controleren\n\nAC1 = {NODE}\nAC2 = after-deploy")
    gh = dict(number=1340, state="open", labels=[{"name": "ready-for-agent"}])
    return linear, gh


def shared_assignment():
    row, gh = active()
    row["description"] = (f"- [ ] AC1 · Delivery | bewijs: status is 200\n"
                          f"- [ ] AC2 · Body | bewijs: payload matches input\n\n"
                          f"AC1 = {NODE}\nAC2 = {NODE}")
    return row, gh


def assigned():
    return proof.assignment(*active())


def plan():
    return assigned()


def test_push_ref_must_match_tested_branch_and_commit():
    line = f"refs/heads/{BRANCH} {HEAD} refs/heads/{BRANCH} {BASE}"
    proof.target([line], BRANCH, HEAD)
    for lines in ([], [line, line], [line.replace(HEAD, BASE)], [line.replace(BRANCH, "main")],
                  [line.replace("refs/heads", "refs/tags")]):
        with pytest.raises(ValueError):
            proof.target(lines, BRANCH, HEAD)


@pytest.mark.parametrize("changes", [dict(project=None), dict(assignee=None), dict(archivedAt=REP),
                                     dict(state={"type": "backlog"}), dict(team={"id": "other"})])
def test_label_does_not_authorize_an_unassigned_or_inactive_issue(changes):
    row, gh = active()
    with pytest.raises(ValueError):
        proof.assignment({**row, **changes}, gh)


@pytest.mark.parametrize("changes", [dict(state="closed"), dict(labels=[]),
                                     dict(labels=[{"name": "ready-for-agent"}, {"name": "needs-info"}])])
def test_triage_remains_binding(changes):
    row, gh = active()
    with pytest.raises(ValueError):
        proof.assignment(row, {**gh, **changes})


def test_each_criterion_requires_its_own_executed_test_or_open_deploy_observation(tmp_path):
    mapping = proof.validate_map(plan(), assigned())
    assert mapping == {"AC1": NODE}
    mapping = proof.assignment(*shared_assignment())["tests"]
    assert mapping == {"AC1": NODE, "AC2": NODE}
    report = tmp_path / "report.xml"
    case = '<testcase classname="tests.test_example" name="test_delivery">{}</testcase>'
    report.write_text("<testsuite>" + case.format("") + "</testsuite>")
    proof.local_results(report, mapping)
    report.write_text("<testsuite/>")
    with pytest.raises(ValueError, match="AC1"):
        proof.local_results(report, mapping)
    for inner in ("<failure/>", "<error/>", "<skipped/>", '<skipped type="pytest.xfail"/>'):
        report.write_text("<testsuite>" + case.format(inner) + "</testsuite>")
        with pytest.raises(ValueError):
            proof.local_results(report, mapping)
    report.write_text("<testsuite>" + case.format("") * 2 + "</testsuite>")
    with pytest.raises(ValueError):
        proof.local_results(report, mapping)
    for statuses in ({}, {NODE: "skipped"}, {NODE + "[wrong]": "passed"}, {NODE: "failed"}):
        with pytest.raises(ValueError):
            proof.require_passes(mapping, statuses)
    proof.require_passes(mapping, {NODE: "passed"})


def test_separate_pdf_acceptance_is_never_database_or_criterion_proof(tmp_path, monkeypatch):
    monkeypatch.delenv("METIS_DOCLING_REAL_ACCEPTANCE", raising=False)
    report = tmp_path / "report.xml"
    passed = '<testcase classname="tests.test_example" name="test_delivery"/>'
    pdf = ('<testcase classname="tests.test_docling_real_pdf" name="test_real_pdf_postgres_chain">'
           '<skipped type="pytest.skip" message="Real Docling/models acceptance environment required; '
           'not proven by unit tests"/></testcase>')

    def check(skipped, mapping):
        report.write_text("<testsuite>" + passed + skipped + "</testsuite>")
        proof.local_results(report, mapping)

    check(pdf, {"AC1": NODE})
    with pytest.raises(ValueError, match="AC2"):
        check(pdf, {"AC1": NODE, "AC2": "tests/test_docling_real_pdf.py::test_real_pdf_postgres_chain"})
    for skipped in (pdf.replace("test_docling_real_pdf", "test_storage"),
                    pdf.replace("Real Docling/models acceptance environment required", "No PostgreSQL"),
                    '<testcase classname="tests.test_postgres" name="test_write"><skipped/></testcase>'):
        with pytest.raises(ValueError, match="PostgreSQL"):
            check(skipped, {"AC1": NODE})
    monkeypatch.setenv("METIS_DOCLING_REAL_ACCEPTANCE", "1")
    with pytest.raises(ValueError, match="PostgreSQL"):
        check(pdf, {"AC1": NODE})


def test_missing_duplicate_and_changed_acceptance_rows_are_rejected():
    with pytest.raises(ValueError):
        proof.read_json('{"AC1":1, "AC1":2}')
    row, gh = shared_assignment()
    original = proof.assignment(row, gh)
    for replacement in ("", " | bewijs: status IS 200"):
        invalid = row["description"].replace(" | bewijs: payload matches input", replacement)
        with pytest.raises(ValueError, match="AC2"):
            proof.assignment(dict(row, description=invalid), gh)
    changed = row["description"].replace("matches input", "is empty")
    with pytest.raises(proof.MapMismatch):
        proof.validate_map(original, proof.assignment(dict(row, description=changed), gh))
    assert proof.criteria("- [ ] a\n  b") != proof.criteria("- [ ] a\n  c")
    for patch in (dict(tests={"AC2": NODE}, after_deploy={"AC1": "open"}),
                  dict(tests={"AC1": NODE + "_fake"}), dict(after_deploy={}), dict(criteria=proof.criteria("- [ ] changed")),
                  dict(tests=dict(AC1=NODE, AC2=NODE), after_deploy={}), dict(tests={"AC1": "-k"}),
                  dict(github=999), dict(linear="MET-12"), dict(project="other")):
        with pytest.raises(ValueError):
            proof.validate_map({**plan(), **patch}, assigned())


def test_local_push_runs_only_mapped_cases_after_required_checks(monkeypatch):
    tests = {"AC1": NODE, "AC2": "tests/test_more.py::TestCard::test_save[two words]"}
    calls = []

    def run(argv, *, check):
        assert check and argv[0] == sys.executable
        calls.append(argv[1:])
        if argv[1:4] == ["-m", "pytest", "-q"] and argv[4].startswith("--junitxml="):
            Path(argv[4].split("=", 1)[1]).write_text(
                '<testsuite><testcase classname="tests.test_example" name="test_delivery"/>'
                '<testcase classname="tests.test_more.TestCard" name="test_save[two words]"/></testsuite>'
            )

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="No local acceptance"):
        proof.verify_local({}, BASE)
    assert not calls
    tests["AC3"] = NODE
    proof.verify_local(tests, BASE)
    assert calls[:-1] == [
        ["-I", "scripts/verify_local_imports.py", "--base", BASE],
        ["scripts/repository_preflight.py"],
        ["scripts/release_control_preflight.py", "--base", BASE],
        ["-m", "compileall", "-q", "src", "tests"],
        ["scripts/check_architecture_boundaries.py"],
        ["-m", "pytest", "-q", "tests/test_architecture_invariants.py"],
        ["scripts/check_move_tests.py", "--base", BASE],
    ]
    assert calls[-1][:3] == ["-m", "pytest", "-q"]
    assert calls[-1][3].startswith("--junitxml=")
    assert calls[-1][4:] == [NODE, tests["AC2"]]


def test_push_stops_at_first_failing_command(monkeypatch):
    attempted = []

    def fail(argv, **kwargs):
        attempted.append(argv)
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        proof.verify_local(plan()["tests"], BASE)
    assert len(attempted) == 1


def note(body, n, actor=sync.OWNER_ID):
    when = f"2026-12-18T12:00:{n:02d}Z"
    return dict(id=n, user={"id": actor}, body=body, created_at=when, updated_at=when)


def review():
    return note(f"REVIEW {HEAD}\nPASS\n{NODE}\nA stale update cannot overwrite the existing row.", 2)


def go():
    return note(f"GO {HEAD}", 3)


def vote(comments, risk=True):
    return control.decision(comments, HEAD, datetime.fromisoformat(REP), risk, {NODE})[0]


def test_risk_requires_concrete_counterexample_on_current_revision():
    assert vote([go()], risk=False) == "success"
    assert vote([review(), go()]) == "success"
    required = {NODE, NODE + "_second"}
    def assess(notes):
        return control.decision(notes + [note(f"GO {HEAD}", 7)], HEAD,
                                datetime.fromisoformat(REP), False, required, shared=required)[0]

    second = note(review()["body"].replace(NODE, NODE + "_second"), 5)
    assert assess([review()]) == "pending"
    assert assess([second, review()]) == "success"
    assert assess([review(), note(f"REVIEW {HEAD}\nFAIL", 4), second]) == "pending"
    for bad in (note(f"REVIEW {HEAD}", 2), note(f"REVIEW {BASE}\n{NODE}\nold", 2),
                note(f"REVIEW {HEAD}\nother\nwrong case", 2), note(f"REVIEW {HEAD}\n{NODE}\n ", 2)):
        assert vote([bad, go()]) == "pending"
    assert vote([go()]) == "pending"
    crlf = dict(review(), body=review()["body"].replace("\n", "\r\n"))
    assert vote([crlf, go()]) == "success"
    fail = note(f"REVIEW {HEAD}\nFAIL\n{NODE}\nA stale update was accepted.", 4)
    assert vote([review(), fail, note(f"GO {HEAD}", 5)]) == "pending"
    assert vote([note(f"REVIEW {HEAD}\n{NODE}\nFAIL", 2), go()]) == "pending"


def test_go_is_commit_specific_and_follows_checks_and_review():
    for invalid in (note("GO", 3), note(f"GO {HEAD}", 0), note(f"GO {HEAD}", 1),
                    note(f"GO {BASE}", 3), note(f"GO {HEAD}", 3, actor=12345),
                    {**go(), "updated_at": "2026-12-18T13:00:00Z"}):
        assert vote([review(), invalid]) == "pending"
    assert vote([review(), go(), note(f"STOP {HEAD}", 4)]) == "pending"


def checks():
    return [dict(name=name, id=i, head_sha=HEAD, app={"id": control.ACTIONS},
                 status="completed", conclusion="success", completed_at=REP)
            for i, name in enumerate(("test", "handoff-contract"), 1)]


@pytest.mark.parametrize("change", [{"conclusion": "skipped"}, {"conclusion": "failure"},
                                    {"app": {"id": 123}}, {"head_sha": BASE}, {"status": "in_progress"}])
def test_never_substitute_checks_from_another_revision_or_source(change):
    runs = checks()
    runs[0].update(change)
    with pytest.raises(ValueError):
        control.passed_at(runs, HEAD)


class Remote:
    def __init__(self):
        self.map = plan()
        self.runs = checks()
        self.job = dict(head_sha=HEAD, workflow_name="ci", name="test", status="completed",
                        conclusion="success", steps=[{"name": control.STEP, "conclusion": "success"}])
        path = proof.MAP.format(1340)
        self.files = [{"filename": path}, {"filename": "scripts/check.py"}]
        self.comments = [review(), go()]
        self.pr = dict(number=20, state="open", head={"sha": HEAD, "ref": BRANCH,
                       "repo": {"full_name": sync.REPOSITORY}}, draft=False, changed_files=2,
                       base={"sha": BASE, "ref": "main"},
                       body=f"""Part of MET-211
Refs #1340
Change class: C
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Verify proof
Proof: Regression tests
{sync.REPO_URL}/blob/{HEAD}/{path}""")

    def github(self, path):
        data = json.dumps(self.map).encode()
        facts = {
            f"/actions/workflows/pr-handoff.yml/runs?head_sha={HEAD}&event=pull_request&per_page=100":
                {"total_count": 2, "workflow_runs": getattr(self, "workflows", [])},
            "/pulls/20": self.pr, "/branches/main": {"commit": {"sha": BASE}},
            "/issues/1340": active()[1], "/issues/1340/events?&per_page=100&page=1": [],
            "/issues?state=all&labels=linear%3AMET-211&per_page=100&page=1": [],
            "/pulls/20/files?&per_page=100&page=1": self.files,
            "/issues/20/comments?&per_page=100&page=1": self.comments,
            f"/commits/{HEAD}/check-runs?filter=latest&per_page=100":
                {"total_count": len(self.runs), "check_runs": self.runs},
            f"/contents/{proof.MAP.format(1340)}?ref={HEAD}":
                {"encoding": "base64", "size": len(data), "type": "file",
                 "content": base64.b64encode(data).decode()},
            "/actions/jobs/1": self.job,
        }
        return deepcopy(facts[path.removeprefix(control.ROOT)])

    def linear(self, query, variables):
        return {"issue": active()[0]}


def test_complete_pr_and_recheck_after_changed_evidence():
    api = Remote()
    emitted = []
    publish = lambda head, state, message: emitted.append((head, state))
    control.reconcile(api, 20, publish)
    assert emitted == [(HEAD, "success")]
    api.comments = [go()]
    control.reconcile(api, 20, publish)
    assert emitted[-1] == (HEAD, "pending")
    api.map["criteria"]["AC1"] = "stale"
    with pytest.raises(ValueError):
        control.reconcile(api, 20, publish)
    assert emitted[-1] == (HEAD, "failure")

    api = Remote()
    api.files[1]["filename"] = "src/example.py"
    api.comments = [go()]
    control.reconcile(api, 20, publish)
    assert emitted[-1] == (HEAD, "success")
    row, gh = shared_assignment()
    api.linear = lambda *_: {"issue": row}
    api.map = proof.assignment(row, gh)
    control.reconcile(api, 20, publish)
    assert emitted[-1] == (HEAD, "pending")
    api.comments = [review(), go()]
    control.reconcile(api, 20, publish)
    assert emitted[-1] == (HEAD, "success")


@pytest.fixture
def status_run(tmp_path, monkeypatch, capsys):
    api = Registration()
    api.row["description"] = six_criteria("`MET-339`")
    api.map = proof.live(api, "MET-211")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"repository": {"full_name": sync.REPOSITORY}, "inputs": {"pr": "20"}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    for key in ("GITHUB_RUN_ID", "GITHUB_TOKEN", "LINEAR_API_KEY"):
        monkeypatch.setenv(key, "fixture")
    monkeypatch.setattr(sync, "Api", lambda *_: api)
    api.github_token = "fixture"
    published = []
    api._request = lambda url, headers, payload: published.append(payload)

    def run(expected):
        with pytest.raises(SystemExit) as stopped:
            control.cli()
        assert stopped.value.code == 1
        assert len(published) == 1
        status = published.pop()
        assert (status["state"], status["description"]) == ("failure", expected)
        captured = capsys.readouterr()
        assert captured.out == f"{HEAD} failure {expected}\n"
        assert captured.err == "Agent control failed\n"

    return api, run


def test_report_changed_criterion_safely(status_run):
    api, run = status_run
    assert proof.validate_map(api.map, proof.live(api, "MET-211")) == api.map["tests"]
    api.map["criteria"]["AC6"] = "a" * 64
    run("Criterium gewijzigd (AC6)")


def test_distinguish_project_and_mapping_errors(status_run):
    api, run = status_run
    original = deepcopy(api.map)
    api.map["project"] = "private-project"
    run("Project gewijzigd")
    api.map = original
    api.map["tests"]["AC6"] = "tests/test_private.py::test_secret"
    run("Testkoppeling gewijzigd (AC6)")


def test_control_errors_redact_untrusted_values(status_run, monkeypatch):
    api, run = status_run
    api.map["criteria"]["AC6\nprivate-key"] = "private-hash"
    run("Ongeldige toetslijst")

    def unavailable(*args):
        raise RuntimeError("private error")

    monkeypatch.setattr(control, "live", unavailable)
    run("Controle mislukt of bewijs ontbreekt")


def test_controller_never_executes_pr_code_or_gets_merge_permission():
    workflow = yaml.safe_load(Path(".github/workflows/agent-control.yml").read_text())
    assert {k for k, v in workflow["permissions"].items() if v == "write"} == {"statuses"}
    steps = workflow["jobs"]["reconcile"]["steps"]
    assert steps[0]["with"] == {"ref": "refs/heads/main", "persist-credentials": False}
    assert [s["run"] for s in steps if "run" in s] == ["python -m scripts.agent_control"]


def test_push_stops_if_commit_or_assignment_changes_during_tests(tmp_path, monkeypatch):
    record = dict(assignment=assigned(), confirmed=["AC1"], branch=BRANCH, head=HEAD, base=BASE, issued=100)
    path = tmp_path / "assignment.json"
    path.write_text(json.dumps(record))
    monkeypatch.setattr(proof, "assignment_path", lambda: path)
    monkeypatch.setattr(proof.time, "time", lambda: 101)
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "LINEAR_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    facts = {"branch": BRANCH, "show": json.dumps(plan()), "rev-parse": HEAD, "status": "",
             "merge-base": BASE, "ls-remote": BASE + " refs/heads/main"}

    def git(*args):
        return BASE if args == ("rev-parse", "origin/main") else facts[args[0]]

    monkeypatch.setattr(proof, "git", git)
    args = ("origin", sync.REPO_URL, [f"refs/heads/{BRANCH} {HEAD} refs/heads/{BRANCH} {BASE}"])
    monkeypatch.setattr(proof, "verify_local", lambda *_: None)
    proof.push(*args)
    for key, changed in (("rev-parse", BASE), ("ls-remote", HEAD), ("status", "dirty")):
        old = facts[key]
        monkeypatch.setattr(proof, "verify_local", lambda *_: facts.update({key: changed}))
        with pytest.raises(ValueError):
            proof.push(*args)
        facts[key] = old
    monkeypatch.setattr(proof, "verify_local", lambda *_: path.write_text("{}"))
    with pytest.raises(ValueError):
        proof.push(*args)
    path.write_text(json.dumps({**record, "issued": -1000}))
    with pytest.raises(ValueError, match="Refresh"):
        proof.push(*args)


def test_legacy_pr_has_no_passing_status_and_does_not_break_rollout():
    api = Remote()
    api.files = [{"filename": "README.md"}]
    api.pr["changed_files"] = 1
    control.reconcile(api, 20, lambda *_: pytest.fail("Legacy PR must not get a result"))


def test_suite_checks_merge_tree_and_actual_test_on_trusted_map(tmp_path, monkeypatch):
    manifest = proof.MAP.format(1340)
    monkeypatch.setattr(proof, "git", lambda *args: {"show": json.dumps(plan()),
                                                       "diff": manifest, "rev-parse": HEAD}[args[0]])
    revisions = []
    monkeypatch.setattr(proof, "check_revision", lambda base, head: revisions.append((base, head)))
    results = {NODE: "passed"}
    monkeypatch.setattr(proof, "read_suite", lambda *_: type("Suite", (), {"status": results}))
    proof.verify_suite(BASE, HEAD, tmp_path / "report.json")
    assert revisions == [(BASE, HEAD)]
    results[NODE] = "skipped"
    with pytest.raises(ValueError, match="AC1"):
        proof.verify_suite(BASE, HEAD, tmp_path / "report.json")


def test_ci_step_absent_or_skipped_never_counts_as_evidence():
    class MissingStep(Remote):
        def github(self, path):
            data = super().github(path)
            if path.endswith("/actions/jobs/1"):
                data["steps"][0]["conclusion"] = "skipped"
            return data

    emitted = []
    with pytest.raises(ValueError, match="test job"):
        control.reconcile(MissingStep(), 20, lambda _, state, __: emitted.append(state))
    assert emitted == ["failure"]


def test_edited_veto_never_reinstates_old_positive_result():
    for veto in (note(f"STOP {HEAD}", 4), note(f"REVIEW {HEAD}\nFAIL\n{NODE}\nUnexpected result", 4)):
        veto["updated_at"] = "2026-12-18T12:00:05Z"
        assert vote([review(), go(), veto]) == "pending"


@pytest.mark.parametrize("event", ["stop", "draft", "new_head"])
def test_concurrent_withdrawal_prevents_publication_of_success(event):
    class ConcurrentChange(Remote):
        def github(self, path):
            data = super().github(path)
            if "/comments?" in path:
                if event == "stop" and len(self.comments) == 2:
                    self.comments.append(note(f"STOP {HEAD}", 4))
                if event == "draft":
                    self.pr["draft"] = True
                if event == "new_head":
                    self.pr["head"]["sha"] = "c" * 40
            return data

    emitted = []
    callback = lambda _, state, __: emitted.append(state)
    if event == "stop":
        control.reconcile(ConcurrentChange(), 20, callback)
        assert emitted == ["pending"]
    else:
        with pytest.raises(ValueError):
            control.reconcile(ConcurrentChange(), 20, callback)
        assert emitted == ["failure"]


@pytest.mark.parametrize("body", [f"STOP {HEAD}\nExplanation added", "Withdrawn", f"Revised REVIEW {HEAD}\nFAIL"])
def test_edit_cannot_erase_a_later_veto(body):
    edited = dict(note(body, 4), updated_at="2026-12-18T12:00:05Z")
    assert vote([review(), go(), edited]) == "pending"
    assert vote([review(), go(), edited, note(f"GO {HEAD}", 6)]) == "pending"
    renewed = note(review()["body"], 6)
    assert vote([review(), go(), edited, renewed, note(f"GO {HEAD}", 7)]) == "success"
    assert vote([go(), edited], risk=False) == "pending"
    assert vote([review(), go(), dict(edited, user={"id": 123})]) == "success"


def test_browser_proof_matches_exact_skipped_case_and_merge(monkeypatch, tmp_path):
    path = proof.MAP.format(1340)
    node = "tests/test_web.py::TestForm::test_submit[ipv6::1]"
    expected = plan()
    expected["tests"]["AC1"] = node
    monkeypatch.setattr(proof, "git", lambda *args: {"show": json.dumps(expected), "diff": path,
                                                      "rev-parse": HEAD}[args[0]])
    monkeypatch.setattr(proof, "check_revision", lambda *_: None)
    status = {node: "skipped"}
    monkeypatch.setattr(proof, "read_suite", lambda *_: type("Suite", (), {"status": status}))
    case = ["tests.test_web.TestForm", "test_submit[ipv6::1]"]
    def verify():
        proof.verify_suite(BASE, HEAD, tmp_path / "report.json")
    monkeypatch.setenv("BROWSER_COMMIT", HEAD)
    monkeypatch.setenv("BROWSER_CASES", json.dumps([case]))
    verify()
    for cases in ([], [case, case], [[case[0], "test_submit[other]"]], [["other", case[1]]]):
        monkeypatch.setenv("BROWSER_CASES", json.dumps(cases))
        with pytest.raises(ValueError):
            verify()
    monkeypatch.setenv("BROWSER_CASES", json.dumps([case]))
    monkeypatch.setenv("BROWSER_COMMIT", BASE)
    with pytest.raises(ValueError):
        verify()
    monkeypatch.setenv("BROWSER_COMMIT", HEAD)
    for result in ("failed", "error", None):
        status[node] = result
        with pytest.raises(ValueError, match="AC1"):
            verify()
    status.clear()
    with pytest.raises(ValueError, match="AC1"):
        verify()


def test_isolated_ci_checker_can_reject_a_non_merge_commit(tmp_path):
    """Run the workflow step without access to imports from the working tree."""
    jobs = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())["jobs"]
    step = next(s for s in jobs["test"]["steps"] if s.get("name") == control.STEP)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for path in Path("scripts").glob("*.py"):
        (scripts / path.name).write_bytes(path.read_bytes())
    env = {"PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)}
    for args in (["init", "-q"], ["add", "scripts"],
                 ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base"]):
        subprocess.run(["git", *args], cwd=tmp_path, env=env, check=True)
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]], cwd=tmp_path,
        env={**env, "BASE_SHA": "HEAD", "HEAD_SHA": HEAD}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "Expected the merge of the exact PR base and head" in result.stderr, result.stderr


def test_browser_evidence_comes_from_required_browser_job(tmp_path):
    jobs = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())["jobs"]
    assert "browser" in jobs["test"]["needs"]
    step = next(s for s in jobs["test"]["steps"] if s.get("name") == control.STEP)
    assert step["env"]["BROWSER_CASES"] == "${{ needs.browser.outputs.cases }}"
    assert step["env"]["BROWSER_COMMIT"] == "${{ needs.browser.outputs.tested_commit }}"
    assert jobs["browser"]["outputs"]["tested_commit"] == "${{ steps.chromium.outputs.tested_commit }}"

    run = next(s["run"] for s in jobs["browser"]["steps"] if s.get("id") == "chromium")
    script = run.split("python - <<'PYCODE'\n", 1)[1].split("\nPYCODE", 1)[0]
    (tmp_path / "output").mkdir()
    output = tmp_path / "github_output"
    for name in ("browser", "companion"):
        nodes = [f"mod.py::test_{name}"]
        (tmp_path / f"output/{name}.json").write_text(json.dumps(
            dict(selected=nodes, finished=nodes, pytest_exit_code=0)))
    (tmp_path / "output/companion.xml").write_text(
        '<testsuite><testcase classname="mod" name="test_companion"/></testsuite>')
    for tag in ("skipped", "failure", "error", ""):
        result = f"<{tag}/>" if tag else ""
        (tmp_path / "output/browser.xml").write_text(
            f'<testsuite><testcase classname="mod" name="test_browser">{result}</testcase></testsuite>'
        )
        process = subprocess.run(
            [sys.executable, "-c", script], cwd=tmp_path,
            env={**os.environ, "GITHUB_OUTPUT": str(output), "PYTHONPATH": str(Path.cwd())}, capture_output=True,
        )
        if tag:
            assert process.returncode != 0 and not output.exists()
        else:
            assert process.returncode == 0, process.stderr
            values = dict(line.split("=", 1) for line in output.read_text().splitlines())
            assert json.loads(values["counts"]) == [1, 1]
            assert json.loads(values["cases"]) == [
                ["mod", "test_browser"], ["mod", "test_companion"]]


class Registration(Remote):
    def __init__(self):
        super().__init__()
        self.row = dict(active()[0], id="uuid")
        self.writes = []
        self.persist = True

    def linear(self, query, variables):
        if query == proof.UPDATE:
            assert variables["id"] == "uuid"
            self.writes.append(variables["description"])
            if self.persist:
                self.row["description"] = variables["description"].replace("[x]", "[X]")
            return {"issueUpdate": {"success": True}}
        return {"issue": deepcopy(self.row)}


@pytest.fixture
def local_registration(tmp_path, monkeypatch):
    path = tmp_path / "assignment.json"
    monkeypatch.setattr(proof, "assignment_path", lambda: path)
    facts = {"branch": BRANCH, "show": json.dumps(plan()), "rev-parse": HEAD, "status": "",
             "merge-base": BASE, "ls-remote": BASE + " refs/heads/main"}

    def git(*args):
        if args[:2] == ("rev-parse", "--git-path"):
            return ".githooks/pre-push"
        return BASE if args == ("rev-parse", "origin/main") else facts[args[0]]

    monkeypatch.setattr(proof, "git", git)
    def prepare(tests, base, report):
        assert base == BASE
        proof.verify_mapped(tests)
        report.write_text("test double")

    monkeypatch.setattr(proof, "prepare_local", prepare)
    return Registration(), path


ISSUE_TAG = '<issue id="example" label="MET-339" href="https://linear.app/example/issue/MET-339" />'


def six_criteria(reference):
    rows = [f"- [ ] AC{i} · Check {i}" for i in range(1, 6)]
    rows.append(f"- [ ] AC6 · Preserve packaging from {reference}.")
    bindings = [f"AC{i} = {NODE}_{i}" for i in range(1, 7)]
    return "\n".join([f"Context: {ISSUE_TAG}", *rows, "", *bindings])


def test_interactive_issue_rejected_before_verification(local_registration, monkeypatch):
    api, path = local_registration
    monkeypatch.setattr(proof, "prepare_local", lambda *args: pytest.fail("ran tests"))
    for reference in (ISSUE_TAG, "\n  " + ISSUE_TAG, f"``a`b`` {ISSUE_TAG} `foo`",
                      rf"\`{ISSUE_TAG}`"):
        api.row["description"] = six_criteria(reference)
        for operation in (proof.live, proof.prepare_push):
            with pytest.raises(ValueError, match="AC6.*inline code"):
                operation(api, "MET-211")
    assert not api.writes and not path.exists()


def test_literal_issue_reference_preserves_map():
    api = Registration()
    api.row["description"] = six_criteria("`MET-339`")
    original = proof.live(api, "MET-211")
    assert proof.register_verified(api, original) == [f"AC{i}" for i in range(1, 7)]
    assert proof.live(api, "MET-211") == original
    assert ISSUE_TAG in api.writes[0] and "`MET-339`" in api.writes[0]
    for literal in (f"`{ISSUE_TAG}`", f"``a`b {ISSUE_TAG}``",
                    "[MET-339](https://linear.app/example/issue/MET-339)"):
        assert len(proof.criteria(six_criteria(literal))) == 6


def test_literal_reference_change_invalidates_map():
    api = Registration()
    description = six_criteria("`MET-339`")
    api.row["description"] = description
    original = proof.live(api, "MET-211")
    for changed in (description.replace("`MET-339`", "`MET-340`"),
                    description.replace("Preserve", "Remove")):
        api.row["description"] = changed
        with pytest.raises(ValueError, match="Assignment or criteria changed"):
            proof.validate_map(original, proof.live(api, "MET-211"))


def test_record_verified_criteria(local_registration, monkeypatch):
    api, path = local_registration
    before = api.row["description"]
    ran = []

    def verify(tests):
        assert not api.writes
        ran.append(tests)

    monkeypatch.setattr(proof, "verify_mapped", verify)
    proof.prepare_push(api, "MET-211")
    assert ran == [{"AC1": NODE}]
    assert api.writes == [before.replace("[ ]", "[x]", 1)]
    assert json.loads(path.read_text())["confirmed"] == ["AC1"]
    assert proof.register_verified(api, assigned()) == ["AC1"]
    assert len(api.writes) == 1


def test_failed_registration_blocks_push(local_registration, monkeypatch):
    api, path = local_registration
    path.write_text("stale")
    api.persist = False
    monkeypatch.setattr(proof, "verify_mapped", lambda tests: None)
    with pytest.raises(ValueError, match="did not confirm"):
        proof.prepare_push(api, "MET-211")
    assert len(api.writes) == 1 and not path.exists()


@pytest.mark.parametrize("failure", ["test", "scope", "deployment"])
def test_no_registration_without_matching_evidence(local_registration, monkeypatch, failure):
    api, path = local_registration

    def verify(tests):
        if failure == "test":
            proof.require_passes(tests, {NODE: "skipped"})
        elif failure == "scope":
            api.row["description"] = api.row["description"].replace("Example", "Changed")
        else:
            api.row["description"] = api.row["description"].replace("[ ] Na", "[x] Na")

    monkeypatch.setattr(proof, "verify_mapped", verify)
    with pytest.raises(ValueError, match="skipped|Assignment changed|must remain open"):
        proof.prepare_push(api, "MET-211")
    assert not api.writes and not path.exists()


def test_hook_requires_registration(tmp_path, monkeypatch):
    path = tmp_path / "assignment.json"
    monkeypatch.setattr(proof, "assignment_path", lambda: path)
    record = dict(assignment=assigned(), branch=BRANCH, head=HEAD, base=BASE, issued=100)
    for extra in ({}, {"confirmed": []}, {"confirmed": ["AC2"]}):
        path.write_text(json.dumps({**record, **extra}))
        with pytest.raises(ValueError, match="Missing Linear confirmation"):
            proof.push("origin", sync.REPO_URL, [])


@pytest.mark.parametrize("wrapper,accepted", [
    ('exec .githooks/pre-push "$@"', True),
    ('exit 0', False),
    ('exit 1', False),
    ('.githooks/pre-push "$@" || exit 0', False),
    ('exec .githooks/pre-push "$@" </dev/null', False),
    ('exec .githooks/pre-push', False),
])
def test_prepare_checks_delegation_and_failure_propagation(
        local_registration, tmp_path, monkeypatch, wrapper, accepted):
    api, path = local_registration
    hook = tmp_path / "pre-push"
    hook.write_text("#!/bin/sh\n" + wrapper + "\n")
    hook.chmod(0o755)
    git = proof.git
    monkeypatch.setattr(proof, "git", lambda *args: str(hook) if args[:2] == (
        "rev-parse", "--git-path") else git(*args))
    monkeypatch.setattr(proof, "verify_mapped", lambda tests: None)
    if accepted:
        proof.prepare_push(api, "MET-211")
        assert json.loads(path.read_text())["confirmed"] == ["AC1"]
    else:
        with pytest.raises(ValueError, match="pre-push"):
            proof.prepare_push(api, "MET-211")
        assert not path.exists() and not api.writes


@pytest.fixture
def hook_repo(tmp_path, monkeypatch):
    # Exercise Git's actual path selection in an isolated checkout.
    root = Path(__file__).resolve().parents[1]
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    proof.git("init", "-q")
    hook = tmp_path / ".githooks" / "pre-push"
    hook.parent.mkdir()
    hook.write_bytes((root / ".githooks" / "pre-push").read_bytes())
    hook.chmod(0o755)
    (tmp_path / "scripts").symlink_to(root / "scripts", target_is_directory=True)
    proof.git("config", "core.hooksPath", ".githooks")
    proof.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
              "commit", "--allow-empty", "-qm", "fixture")
    return tmp_path


def test_verify_hook_probes_default_hook(hook_repo):
    proof.verify_hook()
    hook = hook_repo / ".githooks" / "pre-push"
    for status in (0, 1):
        hook.write_text(f"#!/bin/sh\nexit {status}\n")
        with pytest.raises(ValueError, match="failure propagation"):
            proof.verify_hook()


def test_verify_hook_uses_configured_git_hook_path(hook_repo):
    custom = hook_repo / "local hooks"
    custom.mkdir()
    proof.git("config", "core.hooksPath", str(custom))
    with pytest.raises(ValueError, match="Enable"):
        proof.verify_hook()
    hook = custom / "pre-push"
    hook.write_text('#!/bin/sh\nexec .githooks/pre-push "$@"\n')
    hook.chmod(0o755)
    proof.verify_hook()
    hook.write_text('#!/bin/sh\n.githooks/pre-push "$@" || exit 0\n')
    with pytest.raises(ValueError, match="failure propagation"):
        proof.verify_hook()


def repeated_handoff():
    api = Remote()
    api.files[1]["filename"] = "src/example.py"
    api.comments = [go()]
    api.runs[1]["check_suite"] = {"id": 101}
    api.runs.append(dict(api.runs[1], id=3, check_suite={"id": 102}))
    api.workflows = [
        dict(check_suite_id=101+i, run_number=31+i, head_sha=HEAD, workflow_id=7,
             event="pull_request", path=".github/workflows/pr-handoff.yml",
             pull_requests=[{"number": 20}], status="completed", conclusion="success")
        for i in range(2)]
    return api


def test_latest_handoff_run():
    api = repeated_handoff()
    api.runs[1]["completed_at"] = note("", 9)["created_at"]
    assert control.evaluate(api, api.pr, sync.GitHub(api), api.files)[0] == "success"
    api.runs[1]["conclusion"] = api.workflows[0]["conclusion"] = "failure"
    api.runs.reverse()
    api.workflows.reverse()
    assert control.evaluate(api, api.pr, sync.GitHub(api), api.files)[0] == "success"


def test_unproven_handoff_blocks():
    for change in ({"conclusion": "failure"}, {"status": "in_progress"}, {"head_sha": BASE},
                   {"run_number": 31}, {"workflow_id": 9}, {"path": "other.yml"},
                   {"pull_requests": [{"number": 21}]}, {"check_suite_id": 101}):
        api = repeated_handoff()
        api.workflows[1].update(change)
        with pytest.raises(ValueError):
            control.evaluate(api, api.pr, sync.GitHub(api), api.files)
    for change in ({"conclusion": "failure"}, {"status": "queued"}, {"head_sha": BASE},
                   {"check_suite": {"id": 101}}):
        api = repeated_handoff()
        api.runs[2].update(change)
        with pytest.raises(ValueError):
            control.evaluate(api, api.pr, sync.GitHub(api), api.files)


def test_duplicate_test_and_early_go_block():
    api = repeated_handoff()
    api.runs[2]["completed_at"] = note("", 4)["created_at"]
    assert control.evaluate(api, api.pr, sync.GitHub(api), api.files)[0] == "pending"
    api.runs.append(dict(api.runs[0], id=4))
    with pytest.raises(ValueError, match="ambiguous"):
        control.evaluate(api, api.pr, sync.GitHub(api), api.files)


def published_status(api):
    results = []
    control.reconcile(api, 20, lambda *args: results.append(args))
    assert len(results) == 1 and results[0][0] == HEAD
    return results[0][1:]


def test_pending_for_verified_running_ci():
    for status in ("queued", "in_progress"):
        api = repeated_handoff()
        api.runs[0].update(status=status, conclusion=None, completed_at=None)
        api.job.update(status=status, conclusion=None, steps=[])
        assert published_status(api) == ("pending", "Wacht op test")
        api.runs[2].update(status=status, conclusion=None, completed_at=None)
        api.workflows[1].update(status=status, conclusion=None)
        assert published_status(api) == ("pending", "Wacht op test en handoff-contract")

        api = repeated_handoff()
        api.workflows[1].update(status=status, conclusion=None)
        api.runs[2].update(status=status, conclusion=None, completed_at=None)
        api.runs.reverse()
        assert published_status(api) == ("pending", "Wacht op handoff-contract")


def test_invalid_ci_evidence_remains_failure():
    def blocked(api):
        states = []
        with pytest.raises(ValueError):
            control.reconcile(api, 20, lambda _, state, __: states.append(state))
        assert states == ["failure"]

    for change in ({"conclusion": "failure"}, {"conclusion": "cancelled"}, {"conclusion": "skipped"},
                   {"head_sha": BASE}, {"app": {"id": 123}}, {"status": "queued"}):
        api = Remote()
        api.runs[0].update(status="in_progress", conclusion=None, completed_at=None)
        api.job.update(status="in_progress", conclusion=None, steps=[])
        api.runs[1].update(change)
        blocked(api)
    for change in ({"head_sha": BASE}, {"workflow_name": "other"},
                   {"steps": [{"name": control.STEP, "conclusion": "skipped"}]},
                   {"steps": [{"name": "preflight", "conclusion": "failure"}]}):
        api = Remote()
        api.runs[0].update(status="queued", conclusion=None, completed_at=None)
        api.job.update(status="queued", conclusion=None)
        api.job.update(change)
        blocked(api)
    api = Remote()
    api.runs.pop()
    blocked(api)
    api = Remote()
    api.runs.append(dict(api.runs[0], id=99))
    blocked(api)
    api = Remote()
    api.runs[1].update(status="queued", conclusion=None, completed_at=None)
    api.job["steps"][0]["conclusion"] = "skipped"
    blocked(api)


def test_completed_ci_still_requires_fresh_go():
    api = repeated_handoff()
    api.runs[0].update(status="in_progress", conclusion=None, completed_at=None)
    api.job.update(status="in_progress", conclusion=None, steps=[])
    assert published_status(api) == ("pending", "Wacht op test")
    api.runs[0].update(status="completed", conclusion="success", completed_at=note("", 4)["created_at"])
    api.job = Remote().job
    assert published_status(api) == ("pending", "GO voor deze commit na CI en review ontbreekt")
    api.comments.append(note(f"GO {HEAD}", 5))
    assert published_status(api)[0] == "success"
