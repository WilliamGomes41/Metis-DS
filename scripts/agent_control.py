"""Reconcile PR evidence using only trusted main code and read-only source data."""
import base64
from collections import Counter
from datetime import datetime
import os
from pathlib import Path
import re
import sys

from scripts import linear_github_sync as sync
from scripts.agent_proof import MAP, MapMismatch, live, read_json, require, validate_map
from scripts.validate_change_contract import parse_fields, validate_change_contract

ROOT = f"/repos/{sync.REPOSITORY}"
STEP = "Match agent criteria to executed tests"
SENSITIVE = (".github/", ".githooks/", "scripts/", "db/", "config/", "deployment/",
             "AGENTS.md", "src/auth", "src/security")
ACTIONS = 15368


def running(run):
    return (run["status"] in ("queued", "in_progress") and run["conclusion"] is None
            and run.get("completed_at") is None)


def latest_handoff(api, number, head, runs):
    # Editing a PR starts a new workflow on the same SHA. An older run can
    # finish later, so neither the API order nor completed_at establishes age.
    page = api.github(f"{ROOT}/actions/workflows/pr-handoff.yml/runs?"
                      f"head_sha={head}&event=pull_request&per_page=100")
    workflows = page["workflow_runs"]
    require(len(workflows) == page["total_count"] == len(runs), "Incomplete handoff history")
    suites = {r["check_suite"]["id"]: r for r in runs}
    require(len(suites) == len(runs) and set(suites) == {w["check_suite_id"] for w in workflows},
            "Ambiguous handoff suites")
    require(len({w["workflow_id"] for w in workflows}) == 1 and
            len({w["run_number"] for w in workflows}) == len(runs), "Ambiguous handoff order")
    for w in workflows:
        require(w["head_sha"] == head and w["event"] == "pull_request"
                and w["path"] == ".github/workflows/pr-handoff.yml"
                and [pr["number"] for pr in w["pull_requests"]] == [number]
                and type(w["run_number"]) is int and w["run_number"] > 0
                and suites[w["check_suite_id"]]["head_sha"] == head, "Invalid handoff origin")
    latest = max(workflows, key=lambda w: w["run_number"])
    pending = running(latest)
    require(pending or (latest["status"] == "completed" and latest["conclusion"] == "success"),
            "Latest handoff not green")
    return suites[latest["check_suite_id"]], pending


def passed_at(checks, head, *, api=None, number=None):
    times, waiting = [], []
    for name in ("test", "handoff-contract"):
        runs = [r for r in checks if r["name"] == name and r["app"]["id"] == ACTIONS]
        if name == "handoff-contract" and len(runs) > 1 and api is not None:
            run, workflow_running = latest_handoff(api, number, head, runs)
        else:
            require(len(runs) == 1, "Missing or ambiguous GitHub Actions check")
            run, workflow_running = runs[0], False
        require(run["head_sha"] == head, "Wrong CI revision")
        # Inspect both checks before publishing a wait. A failure takes precedence.
        pending = running(run)
        if not pending:
            require(run["status"] == "completed" and run["conclusion"] == "success",
                    "CI not green on PR head")
            times.append(datetime.fromisoformat(run["completed_at"]))
        if pending or workflow_running:
            waiting.append(name)
    return (None if waiting else max(times)), waiting


def decision(comments, head, green, risk, nodes, *, shared=frozenset()):
    # A GitHub user id authenticates the shared account, not the person operating it.
    reviews, decisions, edits = [], [], []
    for row in comments:
        if row["user"]["id"] != sync.OWNER_ID:
            continue
        body = row["body"].strip()
        edited = row["created_at"] != row["updated_at"]
        when = datetime.fromisoformat(row["updated_at"])
        # A comment can be edited beyond recognition. The current text cannot
        # establish whether it was a STOP or a failed review before the edit.
        if edited:
            edits.append(when)
        if body in (f"GO {head}", f"STOP {head}"):
            decisions.append((when, row["id"], "invalid" if edited else body))
        lines = body.splitlines()
        if lines and lines[0] == f"REVIEW {head}":
            accepted = (not edited and len(lines) == 4 and lines[1] == "PASS" and lines[2] in nodes
                        and len(lines[3].strip()) >= 12)
            reviews.append((when, row["id"], accepted, lines[2] if accepted else None))
    last_edit = max(edits, default=None)
    if shared:
        # A failed review or an edit invalidates all earlier shared proofs.
        cutoff = max([*edits, *(r[0] for r in reviews if not r[2])], default=None)
        checked = {r[3] for r in reviews if r[2] and (cutoff is None or r[0] > cutoff)}
        if not shared.issubset(checked):
            return "pending", "Onafhankelijke tegenproef per gedeelde test ontbreekt"
    if risk or reviews:
        if not reviews or not max(reviews)[2] or (last_edit and max(reviews)[0] <= last_edit):
            return "pending", "Onafhankelijke tegenproef ontbreekt of afgekeurd"
    threshold = max([green, *edits, *(r[0] for r in reviews)])
    if not decisions or max(decisions)[0] <= threshold or max(decisions)[2] != f"GO {head}":
        return "pending", "GO voor deze commit na CI en review ontbreekt"
    return "success", "Bewijs en GO voor deze commit gecontroleerd"


def evaluate(api, pr, github, files):
    number, head = pr["number"], pr["head"]["sha"]
    require(pr["base"]["sha"] == api.github(f"{ROOT}/branches/main")["commit"]["sha"]
            and not pr["draft"] and pr["state"] == "open", "Inactive PR or stale main")
    body = pr["body"] or ""
    refs = sync.PRIMARY.findall(body)
    require(len(refs) == 1 and not validate_change_contract(body), "Invalid PR contract")
    expected = live(api, refs[0][1].upper())
    sync.validate_pr_handoff(body, [sync.Binding(expected["github"], expected["linear"])],
                             branch=pr["head"]["ref"])
    path = MAP.format(expected["github"])
    require(any(f["filename"] == path for f in files),
            "Incomplete file list or missing criterion map")
    item = api.github(f"{ROOT}/contents/{path}?ref={head}")
    require(item["type"] == "file" and item["encoding"] == "base64" and item["size"] <= 65536,
            "Invalid evidence file")
    plan = read_json(base64.b64decode(item["content"]))
    tests = validate_map(plan, expected)
    require(f"{sync.REPO_URL}/blob/{head}/{path}" in body, "Link the tested map on this commit")
    page = api.github(f"{ROOT}/commits/{head}/check-runs?filter=latest&per_page=100")
    runs = page["check_runs"]
    require(len(runs) == page["total_count"], "Incomplete check list")
    green, waiting = passed_at(runs, head, api=api, number=number)
    test = next(r for r in runs if r["name"] == "test" and r["app"]["id"] == ACTIONS)
    job = api.github(f"{ROOT}/actions/jobs/{test['id']}")
    require(job["head_sha"] == head and job["workflow_name"] == "ci" and job["name"] == "test",
            "Invalid test job origin")
    if "test" in waiting and running(job):
        require(all(step["conclusion"] not in ("failure", "cancelled", "timed_out")
                    and (step["name"] != STEP or step["conclusion"] in (None, "success"))
                    for step in job["steps"]), "Invalid proof from the test job")
    else:
        require(job["conclusion"] == "success" and
                any(step["name"] == STEP and step["conclusion"] == "success" for step in job["steps"]),
                "Missing proof from the test job")
    if waiting:
        return "pending", "Wacht op " + " en ".join(waiting)
    fields = parse_fields(body)
    risk = (fields["Change class"].upper() == "A" or fields["Rewrite risk"].lower() == "high"
            or fields["Touches lifecycle invariants"].lower() == "yes"
            or any(f.get(k, "").startswith(SENSITIVE) for f in files for k in ("filename", "previous_filename")))
    comments = github.pages(f"issues/{number}/comments?")
    # A shared pass cannot by itself establish the meaning of each assertion.
    nodes = Counter(tests.values())
    shared = {node for node, count in nodes.items() if count > 1}
    return decision(comments, head, green, risk, set(nodes), shared=shared)


def reconcile(api, number, publish):
    pr = api.github(f"{ROOT}/pulls/{number}")
    if (pr["state"] != "open" or pr["head"]["repo"]["full_name"] != sync.REPOSITORY
            or pr["base"]["ref"] != "main"):
        return
    head = pr["head"]["sha"]
    require(re.fullmatch(r"[a-f0-9]{40}", head), "Invalid PR head")
    try:
        github = sync.GitHub(api)
        files = github.pages(f"pulls/{number}/files?")
        require(len(files) == pr["changed_files"], "Truncated file list")
        if not any(f["filename"].endswith("-agent-proof.json") for f in files):
            # No green status for legacy PRs. Once required, its absence blocks.
            return
        state, message = evaluate(api, pr, github, files)
        # A concurrent veto, map change or restarted CI invalidates a positive decision.
        if state == "success":
            state, message = evaluate(api, pr, sync.GitHub(api), files)
        current = api.github(f"{ROOT}/pulls/{number}")
        require(current["head"]["sha"] == head and current["base"]["sha"] == pr["base"]["sha"]
                and current["body"] == pr["body"] and current["state"] == "open"
                and not current["draft"] and current["base"]["ref"] == "main", "PR changed")
    except MapMismatch as error:
        publish(head, "failure", error.public_message)
        raise
    except Exception:
        publish(head, "failure", "Controle mislukt of bewijs ontbreekt")
        raise
    publish(head, state, message)


def main():
    event = read_json(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    api = sync.Api(os.environ["GITHUB_TOKEN"], os.environ["LINEAR_API_KEY"])
    require(event["repository"]["full_name"] == sync.REPOSITORY
            and os.environ["GITHUB_REF"] == "refs/heads/main", "Run on trusted main only")

    def publish(head, state, message):
        api._request(f"https://api.github.com{ROOT}/statuses/{head}",
                     {"Authorization": "Bearer " + api.github_token,
                      "Accept": "application/vnd.github+json"},
                     {"state": state, "context": "metis/agent-control", "description": message,
                      "target_url": f"{sync.REPO_URL}/actions/runs/{os.environ['GITHUB_RUN_ID']}"})
        print(head, state, message)

    if "issue" in event:
        numbers = [event["issue"]["number"]] if "pull_request" in event["issue"] else []
    elif "workflow_run" in event:
        run = event["workflow_run"]
        if run["event"] != "pull_request" or run["head_repository"]["full_name"] != sync.REPOSITORY:
            return
        numbers = [p["number"] for p in sync.GitHub(api).pages("pulls?state=open&base=main")
                   if p["head"]["sha"] == run["head_sha"]]
    else:
        numbers = [int(event["inputs"]["pr"])]
    for number in numbers:
        require(type(number) is int and number > 0, "Invalid PR number")
        reconcile(api, number, publish)


def cli():
    try:
        main()
    except Exception:
        # Never echo third-party text or private Linear fields into Actions logs.
        print("Agent control failed", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli()
