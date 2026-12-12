"""Re-run only the PR handoff workflow after a GitHub issue registration changes."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from linear_github_sync import (
    Api, BINDING_LABEL, GitHub, LABEL_PREFIX, PRIMARY, REPOSITORY, SyncError,
    load_bindings, registration_labels,
)


def affected_identifiers(event, legacy):
    """None means a repository-wide label rename/deletion, which can affect multiple issues."""
    issue = event.get("issue")
    if issue is None:
        return None
    names = [event.get("label", {}).get("name", ""), *registration_labels(issue)]
    # GitHub label lookup ignores case. Re-check the canonical identifier
    # even if a misspelled label will subsequently be rejected by the gate.
    canonical = [LABEL_PREFIX + name[len(LABEL_PREFIX):].upper() for name in names
                 if name.casefold().startswith(LABEL_PREFIX)]
    identifiers = {match[1] for name in canonical if (match := BINDING_LABEL.fullmatch(name))}
    identifiers.update(row.linear_issue for row in legacy if row.github_issue == issue["number"])
    return identifiers


def handoff_run(api, pr):
    head = pr["head"]
    path = (f"/repos/{REPOSITORY}/actions/workflows/pr-handoff.yml/runs"
            f"?event=pull_request&head_sha={head['sha']}&per_page=100")
    page = 1
    while True:
        runs = api.github(f"{path}&page={page}")["workflow_runs"]
        for run in runs:
            if (run["head_sha"] == head["sha"] and run["head_branch"] == head["ref"]
                    and run["head_repository"]["full_name"] == head["repo"]["full_name"]
                    and any(item["number"] == pr["number"] for item in run["pull_requests"])):
                return run
        if len(runs) < 100:
            return None
        page += 1


RECOVERY = "Bewerk de PR-beschrijving voor een nieuwe korte controle."


def targets(pr):
    return {identifier.upper() for _, identifier in PRIMARY.findall(pr.get("body") or "")}


def refresh(event, github, rerun, *, timeout=360):
    try:
        _refresh(event, github, rerun, timeout)
    except (OSError, KeyError, TypeError, ValueError, SyncError) as error:
        raise SyncError(f"{error} {RECOVERY}") from error


def _refresh(event, github, rerun, timeout):
    if "issue" not in event and event["action"] == "edited" and "name" not in event.get("changes", {}):
        return  # Label colour and description do not change a registration.
    changed = [event.get("label", {}).get("name", ""),
               event.get("changes", {}).get("name", {}).get("from", "")]
    issue_disappeared = "issue" in event and event["action"] in {"deleted", "transferred"}
    if not issue_disappeared and not any(name.casefold().startswith(LABEL_PREFIX) for name in changed):
        return
    identifiers = affected_identifiers(event, load_bindings())
    if identifiers == set():
        return
    pending = {}
    for pr in github.pages("pulls?state=open"):
        keys = targets(pr)
        if keys and (identifiers is None or identifiers.intersection(keys)):
            pending[pr["number"]] = pr
    if not pending:
        return

    # A replay of this workflow keeps its creation time. Issue.updated_at can
    # predate a label change. Never treat equal second-resolution times as proof.
    trigger = github.api.github(f"/repos/{REPOSITORY}/actions/runs/{int(os.environ['GITHUB_RUN_ID'])}")
    created = datetime.fromisoformat(trigger["created_at"])
    deadline = time.monotonic() + timeout
    first_poll = True
    delay = 10
    failures = []
    while pending:
        for number, original in list(pending.items()):
            run = handoff_run(github.api, original)
            complete = run and run["status"] == "completed"
            if not complete and first_poll and time.monotonic() < deadline:
                continue  # The initial open PR list already supplied the head.
            pr = github.api.github(f"/repos/{REPOSITORY}/pulls/{number}")
            if (pr["state"] != "open" or pr["head"]["sha"] != original["head"]["sha"]
                    or pr["head"]["ref"] != original["head"]["ref"]
                    or pr["head"]["repo"]["full_name"] != original["head"]["repo"]["full_name"]
                    or targets(pr) != targets(original)):
                del pending[number]  # A changed head or edited PR has its own check.
                continue
            if not complete:
                continue
            del pending[number]
            if datetime.fromisoformat(run["run_started_at"]) > created:
                if run["conclusion"] != "success":
                    failures.append(number)
                print(f"PR #{number}: recentere handoff {run['id']} ({run['conclusion']})")
                continue
            rerun(run["id"])
            print(f"PR #{number}: handoff herstart op {pr['head']['sha']}, run {run['id']}")
        if pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SyncError(f"Nog geen herstartbare handoff voor {sorted(pending)}. "
                                f"Mislukte controles: {failures}.")
            first_poll = False
            time.sleep(min(delay, remaining))
            delay = min(30, delay * 2)
    if failures:
        raise SyncError(f"Nieuwe handoff niet geslaagd voor {failures}.")


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if event["repository"]["full_name"] != REPOSITORY:
        raise SyncError("Ongeldige repository")
    github = GitHub(Api(os.environ.get("GH_TOKEN", "")))

    def rerun(run_id):
        result = subprocess.run(["gh", "api", "--method", "POST",
                                 f"repos/{REPOSITORY}/actions/runs/{int(run_id)}/rerun"])
        if result.returncode:
            raise SyncError(f"GitHub weigerde de herstart van run {run_id}.")

    refresh(event, github, rerun)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, SyncError, subprocess.CalledProcessError) as error:
        print(f"Hercontrole mislukt: {error}", file=sys.stderr)
        sys.exit(1)
