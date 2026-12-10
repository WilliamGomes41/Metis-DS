"""Proof for #963: repository-owned projection, never completion authority."""
import copy
import json
import subprocess
from pathlib import Path

import pytest

from scripts import linear_github_sync as sync

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs

TEAM = "2766ee91-9cc4-449b-92db-12ce6593d76a"
SHA = "a" * 40


def handoff(**changes):
    value = {"version": 1, "linear_issue": "MET-36", "head": SHA,
             "remaining_work": True, "next_step": "Meet de bestaande bronopdracht.", "evidence": []}
    value.update(changes)
    return "<!-- metis-linear-handoff-v1\n" + json.dumps(value) + "\n-->"


def test_annotation_workprocess_implementation_has_its_own_work_package():
    bindings = sync.load_bindings()
    assert sync.Binding(1239, "MET-170") in bindings
    body = "Part of MET-170.\n" + handoff(linear_issue="MET-170")
    sync.validate_pr_handoff(body, bindings, branch="feat/annoteren-werkproces")


def test_incident_pr_handoff_is_supported_by_repository_bindings():
    bindings = sync.load_bindings()
    body = "Part of MET-48.\n" + handoff(linear_issue="MET-48")
    sync.validate_pr_handoff(body, bindings, branch="chore/issue-proof")
    assert sync.Binding(974, "MET-48") in bindings


def test_meaning_reliability_design_has_valid_work_package_handoff():
    """The design and PR handoff must resolve to the same repository binding."""
    bindings = sync.load_bindings()
    assert sync.Binding(1098, "MET-109") in bindings
    body = "Part of MET-109.\n" + handoff(linear_issue="MET-109")
    sync.validate_pr_handoff(body, bindings, branch="chore/issue-proof")
    design = (Path(__file__).resolve().parents[1]
              / "docs/change-contracts/1098-betekenisbetrouwbaarheid.md").read_text()
    assert "https://github.com/WilliamGomes41/Metis-DS/issues/1098" in design
    assert "https://linear.app/metis-phoenix/issue/MET-109/" in design


def test_pr_template_sync_fix_has_closing_work_package_binding():
    """#1130 / MET-131 closes with Fixes, not Part of."""
    bindings = sync.load_bindings()
    assert sync.Binding(1130, "MET-131") in bindings
    body = "Closes #1130\nFixes MET-131\n" + handoff(linear_issue="MET-131", remaining_work=False)
    sync.validate_pr_handoff(body, bindings, branch="chore/issue-proof")


@pytest.mark.parametrize(("body", "remaining_work", "branch", "error"), [
    ("Closes #729\nFixes MET-36", True, "feat/729-slice", "resterend werk"),
    ("Part of MET-36", False, "feat/729-slice", "resterend werk"),
    ("Fixes MET-36", False, "feat/729", "GitHub-issue #729"),
    ("Closes #730\nFixes MET-36", False, "feat/729", "GitHub-issue #729"),
    ("Closes other/repo#729\nFixes MET-36", False, "feat/729", "GitHub-issue #729"),
    ("Closes #729\nPart of MET-36", True, "feat/729-slice", "GitHub-issue sluiten"),
    ("Part of MET-36", True, "feat/MET-36-slice", "Linear-ID in de branchnaam"),
    ("Part of MET-36", True, "feat/met-43-slice", "Linear-ID in de branchnaam"),
    ("Part of MET-36\nRefs #729", True, "feat/729-slice", None),
    ("Resolves #729\nCloses MET-36", False, "feat/met-36-finish", None),
    ("Fix: WilliamGomes41/Metis-DS#729\nFixes met-36", False, "feat/729-finish", None),
    # remaining_work None: the PR has no handoff block; the link alone decides.
    ("Part of MET-36\nRefs #729", None, "feat/729-slice", None),
    ("Closes #729\nFixes MET-36", None, "feat/729", None),
    ("Fixes MET-36", None, "feat/729", "GitHub-issue #729"),
    ("Part of MET-36", None, "feat/MET-36-slice", "Linear-ID in de branchnaam"),
])
def test_event_gate_checks_closing_and_partial_semantics(tmp_path, capsys, monkeypatch, body, remaining_work, branch, error):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {
        "number": 123, "base": {"sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sync.CONFIG.parents[1], text=True).strip()},
        "body": body if remaining_work is None else body + "\n" + handoff(remaining_work=remaining_work),
        "head": {"sha": SHA, "ref": branch},
    }}), encoding="utf-8")
    def read(_api, path):
        if path.endswith("/pulls/123"):
            return json.loads(event.read_text())["pull_request"]
        if path.endswith("/issues/729"):
            return {"number": 729, "labels": []}
        assert "?" in path
        return []
    monkeypatch.setenv("GITHUB_TOKEN", "offline")
    monkeypatch.setattr(sync.Api, "github", read)
    assert sync.main(["--validate-event", str(event)]) == (1 if error else 0)
    result = capsys.readouterr()
    assert error in result.err if error else "PR-koppeling met Linear geldig" in result.out


class GitHub:
    def __init__(self):
        self.issue = {"number": 729, "state": "open", "html_url": sync.REPO_URL + "/issues/729", "body": ""}
        self.comments = []
        self.prs = [{"number": 945, "state": "closed", "merged_at": "2026-10-31T00:00:00Z",
                     "body": "Part of MET-36.\n" + handoff(), "head": {"sha": SHA},
                     "html_url": sync.REPO_URL + "/pull/945"}]

    def pulls(self):
        return copy.deepcopy(self.prs)

    def issue_and_comments(self, number):
        assert number == self.issue["number"]
        return copy.deepcopy(self.issue), copy.deepcopy(self.comments)


class Linear:
    def __init__(self):
        self.issue = {"id": "uuid36", "identifier": "MET-36", "team": {"id": TEAM},
                      "updatedAt": "v1", "state": {"name": "In Progress"}, "priority": 1,
                      "assignee": {"id": "william"}, "labels": ["Nu"]}
        self.comments = []
        self.writes = []
        self.reads = 0
        self.conflict = False

    def read(self, identifier):
        assert identifier == self.issue["identifier"]
        self.reads += 1
        result = copy.deepcopy(self.issue)
        if self.conflict and self.reads > 1:
            result["updatedAt"] = "new external write"
        return result, copy.deepcopy(self.comments)

    def save_comment(self, issue_id, comment_id, body):
        assert issue_id == self.issue["id"]
        self.writes.append((comment_id, body))
        if comment_id is None:
            self.comments.append({"id": "owned-comment", "body": body})
        else:
            next(c for c in self.comments if c["id"] == comment_id)["body"] = body


@pytest.mark.parametrize(("github_issue", "linear_issue"), [
    (729, "MET-36"), (1013, "MET-57"), (1014, "MET-58"),
    (1015, "MET-59"), (1016, "MET-60"), (1017, "MET-61"),
    (1091, "MET-106"), (1237, "MET-169"),
])
def test_merge_and_closed_github_issue_never_close_linear_or_change_work_choice(
    github_issue, linear_issue,
):
    gh, linear = GitHub(), Linear()
    gh.issue.update(number=github_issue, html_url=f"{sync.REPO_URL}/issues/{github_issue}")
    gh.prs[0]["body"] = f"Part of {linear_issue}.\n" + handoff(linear_issue=linear_issue)
    linear.issue.update(id=f"uuid-{linear_issue}", identifier=linear_issue)
    binding = next(b for b in sync.load_bindings() if b.linear_issue == linear_issue)
    gh.issue["state"] = "closed"
    before = copy.deepcopy(linear.issue)
    result = sync.reconcile([binding], gh, linear, apply=True)
    assert result == {"changed": 1, "unchanged": 0}
    assert linear.issue == before
    assert len(linear.writes) == 1
    assert "gemerged" in linear.comments[0]["body"]
    assert "geen volledige oplevering" in linear.comments[0]["body"]
    assert f"GitHub #{github_issue}" in linear.comments[0]["body"]
    assert sync.reconcile([binding], gh, linear, apply=True)["changed"] == 0
    assert len(linear.writes) == 1


def test_identical_run_does_not_write_and_changed_source_updates_same_comment():
    gh, linear = GitHub(), Linear()
    sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)["changed"] == 0
    assert len(linear.writes) == 1
    gh.issue["state"] = "closed"
    sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert len(linear.comments) == 1
    assert linear.writes[-1][0] == "owned-comment"


def test_foreign_team_or_external_edit_blocks_before_mutation():
    gh, linear = GitHub(), Linear()
    linear.issue["team"]["id"] = "another team"
    with pytest.raises(sync.SyncError, match="team"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert not linear.writes
    linear.issue["team"]["id"] = TEAM
    linear.reads, linear.conflict = 0, True
    with pytest.raises(sync.SyncError, match="gewijzigd"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert not linear.writes


def test_dry_run_and_ambiguous_comment_do_not_write():
    gh, linear = GitHub(), Linear()
    sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=False)
    assert not linear.writes
    linear.comments = [{"id": str(n), "body": sync.MARKER} for n in range(2)]
    with pytest.raises(sync.SyncError, match="meerdere"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert not linear.writes


def test_handoff_gate_rejects_missing_link_wrong_target_and_invalid_block():
    bindings = [sync.Binding(729, "MET-36")]
    for body in ["Refs #729", "Part of MET-43.",
                 "Part of MET-36.\n" + handoff(linear_issue="MET-43"),
                 "Part of MET-36.\n" + handoff(next_step=""),
                 "Part of MET-36.\n<!-- metis-linear-handoff-v1 -->",
                 "Part of MET-36. Part of MET-43.\n" + handoff()]:
        with pytest.raises(sync.SyncError):
            sync.validate_pr_handoff(body, bindings, branch="chore/issue-proof")
    sync.validate_pr_handoff("Part of MET-36.\n" + handoff(), bindings, branch="chore/issue-proof")


def test_link_alone_is_enough_and_handoff_is_not_pinned_to_the_latest_commit():
    # #1387: every push or merge of main made a pinned handoff stale and the
    # required check red, while the Linear link that drives the board was intact.
    bindings = [sync.Binding(729, "MET-36")]
    sync.validate_pr_handoff("Part of MET-36.", bindings, branch="chore/issue-proof")
    sync.validate_pr_handoff("Closes #729\nFixes MET-36", bindings, branch="feat/729")
    sync.validate_pr_handoff("Part of MET-36.\n" + handoff(head="b" * 40), bindings, branch="chore/issue-proof")


def test_untrusted_handoff_cannot_supply_next_step_and_latest_trusted_one_wins():
    gh, linear = GitHub(), Linear()
    gh.comments = [{"body": handoff(next_step="untrusted action"), "author_association": "NONE",
                    "updated_at": "2026-11-02", "html_url": sync.REPO_URL + "/issues/729#issuecomment-2"},
                   {"body": handoff(next_step="controleer bronbewijs"), "author_association": "OWNER",
                    "updated_at": "2026-11-01", "html_url": sync.REPO_URL + "/issues/729#issuecomment-1"}]
    sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert "controleer bronbewijs" in linear.comments[0]["body"]
    assert "untrusted action" not in linear.comments[0]["body"]


def test_explicit_remaining_package_scope_detects_false_done_without_changing_it():
    gh, linear = GitHub(), Linear()
    gh.prs[0].update(author_association="OWNER", state="open", merged_at=None)
    linear.issue["state"] = {"name": "Done", "type": "completed"}
    before = copy.deepcopy(linear.issue)
    with pytest.raises(sync.SyncError, match="Done conflicteert"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert linear.issue == before
    assert len(linear.comments) == 1


def test_merged_receipt_with_remaining_work_warns_instead_of_failing():
    """A merged PR's remaining_work: true next to Done is a warning, not a SyncError."""
    gh, linear = GitHub(), Linear()
    gh.prs[0]["author_association"] = "OWNER"
    linear.issue["state"] = {"name": "Done", "type": "completed"}
    before = copy.deepcopy(linear.issue)
    assert sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)["changed"] == 1
    assert linear.issue == before
    assert "Waarschuwing" in linear.comments[0]["body"]
    assert "remaining_work" in linear.comments[0]["body"]


def test_no_warning_without_done_or_remaining_work():
    gh, linear = GitHub(), Linear()
    gh.prs[0]["author_association"] = "OWNER"
    sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    assert "Waarschuwing" not in linear.comments[0]["body"]


@pytest.mark.parametrize("keyword", ["Part of", "Fixes", "Closes", "Resolves", "fixes"])
def test_closing_and_partial_keywords_are_one_primary_link(keyword):
    bindings = [sync.Binding(729, "MET-36")]
    partial = keyword == "Part of"
    github_link = "Refs #729" if partial else "Closes #729"
    body = f"{github_link}\n{keyword} MET-36\n" + handoff(remaining_work=partial)
    sync.validate_pr_handoff(body, bindings, branch="chore/issue-proof")
    gh = GitHub()
    gh.prs[0]["body"] = body
    assert [p["number"] for p in sync.snapshot(bindings[0], gh, gh.pulls())["pulls"]] == [945]


def test_two_primary_links_are_rejected_even_with_mixed_keywords():
    with pytest.raises(sync.SyncError):
        sync.validate_pr_handoff("Fixes MET-36. Part of MET-43.\n" + handoff(),
                                 [sync.Binding(729, "MET-36"), sync.Binding(730, "MET-43")], branch="feat/729")


def test_stale_receipt_does_not_accuse_current_done():
    gh, linear = GitHub(), Linear()
    gh.prs[0]["author_association"] = "OWNER"
    gh.prs[0]["head"]["sha"] = "b" * 40
    linear.issue["state"] = {"name": "Done", "type": "completed"}
    assert sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)["changed"] == 1


def test_all_sources_are_preflighted_before_first_write():
    gh, linear = GitHub(), Linear()
    def failing(number):
        if number == 1:
            raise sync.SyncError("bron niet beschikbaar")
        return gh.issue, []
    gh.issue_and_comments = failing
    with pytest.raises(sync.SyncError):
        sync.reconcile([sync.Binding(729, "MET-36"), sync.Binding(1, "MET-37")], gh, linear, apply=True)
    assert not linear.writes


def test_config_rejects_duplicate_or_out_of_scope_bindings(tmp_path):
    value = {"version": 1, "repository": sync.REPOSITORY, "team_id": TEAM,
             "bindings": [{"github_issue": 729, "linear_issue": "MET-36"}]}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(value))
    assert sync.load_bindings(path) == [sync.Binding(729, "MET-36")]
    value["bindings"].append(value["bindings"][0])
    path.write_text(json.dumps(value))
    with pytest.raises(sync.SyncError):
        sync.load_bindings(path)
    value["bindings"] = [{"github_issue": 1, "linear_issue": "OTHER-1"}]
    path.write_text(json.dumps(value))
    with pytest.raises(sync.SyncError):
        sync.load_bindings(path)


def test_repository_workflow_uses_only_main_with_credentials_and_has_no_chat_host():
    import yaml
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/linear-github-sync.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert set(events) == {"schedule", "pull_request", "issues", "issue_comment", "workflow_dispatch", "label"}
    job = workflow["jobs"]["reconcile"]
    checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "refs/heads/main"
    assert checkout["with"]["persist-credentials"] is False
    assert workflow["permissions"] == {"contents": "read", "issues": "read", "pull-requests": "read"}
    assert job["concurrency"]["cancel-in-progress"] is False
    for step in job["steps"]:
        assert "github.event." not in step.get("run", "")
    assert "--apply" in str(job["steps"])
    assert "LINEAR_API_KEY" in str(job["steps"])


def test_event_runs_only_request_the_serialized_sync_on_main():
    """#974: a pending reconcile cancelled by the shared queue must not mark a PR red.

    PR, issue and comment events start the serialized reconcile on main through
    workflow_dispatch; only that small job may dispatch, and it runs no repository code.
    """
    import yaml
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/linear-github-sync.yml").read_text())
    reconcile, request = workflow["jobs"]["reconcile"], workflow["jobs"]["request-sync"]
    for event in ("pull_request", "issues", "issue_comment"):
        assert f"'{event}'" in request["if"] and f"'{event}'" not in reconcile["if"]
    # Forks krijgen geen schrijftoken; alleen PR's uit deze repository vragen de sync aan.
    assert "github.event.pull_request.head.repo.full_name == github.repository" in request["if"]
    for event in ("schedule", "workflow_dispatch"):
        assert f"'{event}'" in reconcile["if"]
    assert "github.repository == 'WilliamGomes41/Metis-DS'" in request["if"]
    assert request["permissions"] == {"actions": "write"}
    assert "concurrency" not in request
    assert not any("uses" in step for step in request["steps"])
    run = " ".join(step.get("run", "") for step in request["steps"])
    assert "gh workflow run linear-github-sync.yml" in run and "--ref main" in run
    assert "github.event." not in run
    assert reconcile["concurrency"] == {"group": "github-linear-sync-MET", "cancel-in-progress": False}


def test_pr_events_do_not_use_the_restricted_pull_request_target_trigger():
    """GitHub blokkeert pull_request_target standaard op publieke repo's (startup_failure).

    # release-control-evidence: scope/belofte
    # release-control-evidence: slop
    # release-control-evidence: releasebewijs
    """
    import yaml
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/linear-github-sync.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert "pull_request_target" not in events
    assert set(events["pull_request"]["types"]) == {
        "opened", "synchronize", "reopened", "edited", "closed", "ready_for_review"}
    request = workflow["jobs"]["request-sync"]
    assert not any("uses" in step for step in request["steps"]), "Geen checkout van PR-code"


def test_github_pagination_reads_beyond_first_hundred():
    class Api:
        def __init__(self):
            self.paths = []
        def github(self, path):
            self.paths.append(path)
            return [{"id": n} for n in range(100)] if path.endswith("&page=1") else [{"id": 100}]
    api = Api()
    assert len(sync.GitHub(api).pulls()) == 101
    assert len(api.paths) == 2 and "page=2" in api.paths[1]


def test_linear_pagination_finds_existing_comment_on_later_page():
    class Api:
        def __init__(self):
            self.cursors = []
        def linear(self, query, variables):
            self.cursors.append(variables["after"])
            page2 = variables["after"] == "next"
            return {"viewer": {"id": "bot"}, "issue": {
                "id": "uuid36", "identifier": "MET-36", "updatedAt": "v1", "team": {"id": TEAM},
                "comments": {"nodes": [{"id": "owned", "body": sync.MARKER, "user": {"id": "bot"}}] if page2 else [],
                             "pageInfo": {"hasNextPage": not page2, "endCursor": None if page2 else "next"}}}}
    api = Api()
    _, comments = sync.Linear(api).read("MET-36")
    assert api.cursors == [None, "next"]
    assert sync.owned(comments)["id"] == "owned"


def test_successful_create_with_lost_response_does_not_duplicate_on_retry():
    gh, linear = GitHub(), Linear()
    original = linear.save_comment
    def lost(*args):
        original(*args)
        raise sync.SyncError("response verloren")
    linear.save_comment = lost
    with pytest.raises(sync.SyncError, match="response verloren"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)
    linear.save_comment = original
    assert sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True)["changed"] == 0
    assert len(linear.comments) == len(linear.writes) == 1


def test_missing_credentials_and_graphql_errors_fail_without_exposing_tokens(capsys, monkeypatch):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-appear")
    assert sync.main([]) == 1
    assert "must-not-appear" not in capsys.readouterr().err
    api = sync.Api("github", "linear")
    monkeypatch.setattr(api, "_request", lambda *a: {"errors": [{"message": "secret must-not-appear"}]})
    with pytest.raises(sync.SyncError) as error:
        api.linear("query{}", {})
    assert "must-not-appear" not in str(error.value)
