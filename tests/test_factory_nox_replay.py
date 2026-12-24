"""Offline Nox replay. Git, pytest, prepare and the hook are real. Hosting is simulated."""
import base64
from collections import Counter
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import agent_control as control
from scripts import agent_proof as proof
from scripts import factory_counterproof as pilot
from scripts import linear_github_sync as sync
from tests.test_agent_control import checks, note

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "work/nox-replay"
NODE = pilot.PILOT + "::test_detect_wrong_target"
WEAK = pilot.PILOT + "::test_reject_vacuous_test"
LABEL = "linear:MET-381"


class Tracker:
    """Only serve recorded fixture endpoints. Never contact a provider."""

    def __init__(self):
        self.row = dict(id="fixture", identifier="MET-381", team={"id": sync.TEAM_ID},
                        project={"id": "pilot"}, assignee={"id": "fixture"}, archivedAt=None,
                        state={"type": "started"}, description=(
                            "- [ ] AC1 Read selected B, never the first target A\n"
                            "- [ ] AC2 Reject the status-only check\n"
                            f"AC1 = {NODE}\nAC2 = {WEAK}"))
        self.events = []
        self.comments = []
        self.published = []

    def linear(self, query, variables):
        if query == proof.UPDATE:
            assert variables["id"] == self.row["id"]
            self.row["description"] = variables["description"]
            self.events.append("update")
            return {"issueUpdate": {"success": True}}
        assert query == proof.ASSIGNMENT and variables == {"id": "MET-381"}
        self.events.append(self.row["description"].count("[x]"))
        return {"issue": self.row.copy()}

    def github(self, path):
        endpoint = path.removeprefix(control.ROOT)
        if endpoint == "/issues?state=all&labels=linear%3AMET-381&per_page=100&page=1":
            return [dict(number=1684, state="open", labels=[{"name": LABEL}, {"name": "ready-for-agent"}])]
        if endpoint == "/issues/1684/events?&per_page=100&page=1":
            return [dict(event="labeled", label={"name": LABEL}, actor={"id": sync.OWNER_ID})]
        data = proof.git("show", f"{self.head}:{pilot.MAP}").encode()
        files = proof.git("diff", "--name-only", self.base, self.head).splitlines()
        runs = [dict(job, head_sha=self.head) for job in checks()]
        return {
            "/pulls/20": dict(number=20, state="open", draft=False, changed_files=len(files),
                              head=dict(sha=self.head, ref=BRANCH, repo={"full_name": sync.REPOSITORY}),
                              base=dict(sha=self.base, ref="main"),
                              body=f"""Fixes MET-381
Closes #1684
Change class: C
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Verify selected target
Proof: Nox replay
{sync.REPO_URL}/blob/{self.head}/{pilot.MAP}"""),
            "/pulls/20/files?&per_page=100&page=1": [{"filename": name} for name in files],
            "/branches/main": {"commit": {"sha": self.base}},
            f"/contents/{pilot.MAP}?ref={self.head}": dict(type="file", encoding="base64",
                size=len(data), content=base64.b64encode(data).decode()),
            f"/commits/{self.head}/check-runs?filter=latest&per_page=100":
                dict(total_count=len(runs), check_runs=runs),
            "/actions/jobs/1": dict(head_sha=self.head, workflow_name="ci", name="test",
                                    conclusion="success", steps=[dict(name=control.STEP, conclusion="success")]),
            "/issues/20/comments?&per_page=100&page=1": self.comments,
        }[endpoint]

    def reconcile(self):
        control.reconcile(self, 20, lambda *result: self.published.append(result))
        return self.published[-1][:2]


@pytest.fixture
def replay(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key != "PATH":
            monkeypatch.delenv(key)
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("METIS_MEASURE_OVERLAP", "1")
    monkeypatch.chdir(tmp_path)
    git = proof.git
    git("clone", "--no-local", "--depth", "1", "--bare", str(ROOT), "seed")
    git("-C", "seed", "update-ref", "refs/heads/main", "HEAD")
    git("clone", "--no-local", "-b", "main", "seed", "work")
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setattr(pilot, "ROOT", Path.cwd())
    git("config", "core.hooksPath", ".githooks")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.org")
    git("switch", "-c", BRANCH)
    api = Tracker()
    api.base = git("rev-parse", "origin/main")
    api.plan = proof.live(api, "MET-381")
    Path(pilot.MAP).write_text(json.dumps(api.plan, indent=2))
    with Path(pilot.PILOT).open("a") as out:
        out.write("\n# Replay both probes in the affected-file selection.\n")
    git("add", pilot.MAP, pilot.PILOT)
    git("commit", "-qm", "Replay selected target")
    api.head = git("rev-parse", "HEAD")
    return api


def hook(api):
    ref = "refs/heads/" + BRANCH
    # Invoke the tracked hook directly. Its ls-remote resolves to the local bare seed.
    return subprocess.run([".githooks/pre-push", "origin", sync.REPO_URL],
                          input=f"{ref} {api.head} {ref} {'0' * 40}\n",
                          capture_output=True, text=True, timeout=180)


def review(api):
    return note(f"REVIEW {api.head}\nPASS\n{NODE}\nReading A instead of B failed on target identity.", 2)


# release-control-evidence: scope/belofte - one identity across local proof and simulated review.
def test_trace_valid_case(replay):
    api = replay
    result = pilot.exercise("AC1")
    pilot.verify("AC1", result)
    assert (result["node"], result["criterion"], result["revision"]) == (
        api.plan["tests"]["AC1"], api.plan["criteria"]["AC1"], api.head)
    proof.prepare_push(api, "MET-381")
    assert api.events[-3:] == [0, "update", 2]
    record = proof.read_json(proof.assignment_path().read_bytes())
    assert record["assignment"] == api.plan and record["confirmed"] == ["AC1", "AC2"]
    assert (record["head"], record["base"], record["branch"]) == (api.head, api.base, BRANCH)
    run = hook(api)
    assert run.returncode == 0, run.stdout + run.stderr
    assert f"PASS MET-381 {api.head} base {api.base}" in run.stdout
    overlap = json.loads(run.stdout.split("Local push overlap ")[1].splitlines()[0])
    assert overlap["shared"] == sorted([NODE, WEAK]) and overlap["repetitions"] == 2
    assert overlap["executions"] == 6 and overlap["unique"] == 4
    api.comments = [review(api)]
    assert api.reconcile() == (api.head, "pending")
    api.comments.append(note(f"GO {api.head}", 3))
    assert api.reconcile() == (api.head, "success")


# release-control-evidence: releasebewijs - invalidate one input at a time after readback.
def test_block_mismatched_evidence(replay):
    api = replay
    proof.prepare_push(api, "MET-381")
    original = api.row["description"]
    api.row["description"] = original.replace("selected B", "selected A")
    with pytest.raises(ValueError, match="Assignment or criteria changed"):
        api.reconcile()
    assert api.published[-1][:2] == (api.head, "failure")
    api.row["description"] = original

    def refused(reason):
        run = hook(api)
        assert run.returncode and reason in run.stderr and "Move proof" not in run.stdout

    proof.git("update-ref", "refs/remotes/origin/main", api.head)
    refused("Stale base")
    proof.git("update-ref", "refs/remotes/origin/main", api.base)
    Path("dirty.txt").write_text("uncommitted")
    refused("HEAD changed or uncommitted")
    Path("dirty.txt").unlink()
    previous = api.head
    proof.git("commit", "--allow-empty", "-qm", "New revision")
    api.head = proof.git("rev-parse", "HEAD")
    refused("Push must match")
    api.comments = [review(api), note(f"GO {previous}", 3)]
    assert api.reconcile() == (api.head, "pending")
    assert "GO" in api.published[-1][2]


# release-control-evidence: slop - passing the wrong target and skipping cannot give approval.
def test_reject_false_success(replay):
    weak = pilot.exercise("AC2")
    assert weak["changed"] == weak["correct"] == "passed"
    with pytest.raises(ValueError, match="went unnoticed"):
        pilot.verify("AC2", weak)
    replay.comments = [note(f"REVIEW {replay.head}\nFAIL\n{WEAK}\nWrong target went unnoticed.", 2),
                       note(f"GO {replay.head}", 3)]
    assert replay.reconcile() == (replay.head, "pending")
    assert "tegenproef" in replay.published[-1][2]

    path = Path(pilot.PILOT)
    target = "def test_detect_wrong_target(readback):"
    source = path.read_text()
    assert source.count(target) == 1
    path.write_text(source.replace(target, "@pytest.mark.skip\n" + target))
    proof.git("commit", "-qam", "Skip required target check")
    with pytest.raises(ValueError, match="AC1: missing, skipped or failed"):
        proof.prepare_push(replay, "MET-381")
    assert "update" not in replay.events and not proof.assignment_path().exists()
    assert all(state != "success" for _, state, _ in replay.published)


def historical_failures(rows):
    assert len(rows) == len({row["head"] for row in rows}) == 19
    assert {int(row["pr"]) for row in rows} == set(range(1661, 1676, 2))
    assert len({row["run"] for row in rows}) == 19
    assert {row["test"] for row in rows} == {"success", "failure"}
    failures = []
    for row in rows:
        jobs = row["other_failed_jobs"].split("|") if row["other_failed_jobs"] else []
        if row["test"] == "failure":
            jobs.append("test")
        if len(set(jobs)) != len(jobs):
            raise ValueError("Duplicate job within CI run")
        failures.extend((row["run"], int(row["pr"]), job) for job in jobs)
    return failures


def test_report_comparable_outcomes():
    with (ROOT / "tests/nox_pilot/review_runs.csv").open() as source:
        rows = list(csv.DictReader(source))
    failures = historical_failures(rows)
    assert len(failures) == 26
    runs = {run: pr for run, pr, _ in failures}
    assert len(runs) == 6
    assert Counter(runs.values()) == {1661: 1, 1663: 1, 1667: 2, 1669: 1, 1675: 1}
    assert sum(row["test"] == "success" for row in rows) == 13

    row = next(row for row in rows if row["pr"] == "1663" and row["test"] == "failure")
    row["other_failed_jobs"] = row["other_failed_jobs"].replace("browser", "test (3.12)")
    with pytest.raises(ValueError, match="Duplicate job"):
        historical_failures(rows)
