"""Re-run only the PR handoff workflow after a GitHub issue registration changes."""
from __future__ import annotations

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


def refresh(event, github, rerun, *, timeout=360):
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
        targets = {identifier.upper() for _, identifier in PRIMARY.findall(pr.get("body") or "")}
        if targets and (identifiers is None or identifiers.intersection(targets)):
            pending[pr["number"]] = pr["head"]["sha"]
    deadline = time.monotonic() + timeout
    while pending:
        for number, sha in list(pending.items()):
            pr = github.api.github(f"/repos/{REPOSITORY}/pulls/{number}")
            if pr["state"] != "open" or pr["head"]["sha"] != sha:
                del pending[number]  # The new commit has its own pull_request check.
                continue
            run = handoff_run(github.api, pr)
            if run and run["status"] == "completed":
                rerun(run["id"])
                print(f"PR #{number}: handoff herstart op {sha}, run {run['id']}")
                del pending[number]
        if pending:
            if time.monotonic() >= deadline:
                raise SyncError(f"Nog geen herstartbare handoff voor {sorted(pending)}. "
                                "Bewerk de PR-beschrijving voor een nieuwe korte controle.")
            time.sleep(10)


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if event["repository"]["full_name"] != REPOSITORY:
        raise SyncError("Ongeldige repository")
    github = GitHub(Api(os.environ.get("GH_TOKEN", "")))

    def rerun(run_id):
        result = subprocess.run(["gh", "api", "--method", "POST",
                                 f"repos/{REPOSITORY}/actions/runs/{int(run_id)}/rerun"])
        if result.returncode:
            raise SyncError(f"GitHub weigerde de herstart van run {run_id}. "
                            "Bewerk de PR-beschrijving voor een nieuwe korte controle.")

    refresh(event, github, rerun)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, SyncError, subprocess.CalledProcessError) as error:
        print(f"Hercontrole mislukt: {error}", file=sys.stderr)
        sys.exit(1)
