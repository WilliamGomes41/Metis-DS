"""Issue metadata must be authoritative for both consumers, including on an unchanged PR."""
from types import SimpleNamespace
import pytest
from scripts import linear_github_sync as sync

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs


def issue(number, *labels):
    return {"number": number, "labels": [{"name": name} for name in labels]}


def labeled(name, actor=138479018, action="labeled"):
    return {"event": action, "label": {"name": name}, "actor": {"id": actor}}


def registry(rows, history):
    return SimpleNamespace(
        registration_issues=lambda identifier: rows,
        issue=lambda number: next(row for row in rows if row["number"] == number),
        registration_events=lambda number: history.get(number, []),
        binding_admin=lambda actor: actor.get("id") == 138479018,
    )


def test_authorized_binding_is_shared_and_needs_no_code_commit():
    gh = registry([issue(1337, "ready-for-agent", "linear:MET-212")],
                  {1337: [labeled("linear:MET-212")]})
    expected = [sync.Binding(1337, "MET-212")]
    assert sync.issue_bindings([], gh, identifier="MET-212") == expected
    assert sync.issue_bindings([], gh) == expected
    sha = "a" * 40
    body = ('Closes #1337\nFixes MET-212\n<!-- metis-linear-handoff-v1\n'
            '{"version":1,"linear_issue":"MET-212","head":"' + sha +
            '","remaining_work":false,"next_step":"Review","evidence":[]}\n-->')
    with pytest.raises(sync.SyncError):
        sync.validate_pr_handoff(body, sha, [], branch="codex/1337")
    sync.validate_pr_handoff(body, sha, expected, branch="codex/1337")


@pytest.mark.parametrize("event", [[], [labeled("linear:MET-212", actor=999)],
                                    [labeled("linear:MET-212", action="unlabeled")]])
def test_live_label_requires_current_authorized_assignment(event):
    gh = registry([issue(1337, "linear:MET-212")], {1337: event})
    with pytest.raises(sync.SyncError):
        sync.issue_bindings([], gh, identifier="MET-212")


def test_second_issue_and_two_ids_on_one_issue_fail_closed():
    gh = registry([issue(1337, "linear:MET-212"), issue(1346, "linear:MET-212")],
                  {i: [labeled("linear:MET-212")] for i in [1337, 1346]})
    with pytest.raises(sync.SyncError):
        sync.issue_bindings([], gh)
    gh = registry([issue(1337, "linear:MET-212", "linear:MET-213")], {})
    with pytest.raises(sync.SyncError):
        sync.issue_bindings([], gh, identifier="MET-212")


def test_migration_removal_and_correction_do_not_resurrect_legacy():
    legacy = [sync.Binding(17, "MET-1")]
    rows = [issue(17, "linear:MET-2")]
    events = {17: [labeled("linear:MET-2")]}
    gh = registry(rows, events)
    assert sync.issue_bindings(legacy, gh, "MET-1") == []
    assert sync.issue_bindings(legacy, gh) == [sync.Binding(17, "MET-2")]
    rows[0] = issue(17)
    events[17].append(labeled("linear:MET-2", action="unlabeled"))
    assert sync.issue_bindings(legacy, gh, "MET-1") == []
    assert sync.issue_bindings(legacy, gh, "MET-2") == []
    rows[0] = issue(17, "linear:MET-3")
    events[17].append(labeled("linear:MET-3"))
    assert sync.issue_bindings(legacy, gh) == [sync.Binding(17, "MET-3")]


def test_conflicts_with_historical_pair_fail_for_both_consumers():
    legacy = [sync.Binding(17, "MET-2")]
    gh = registry([issue(17), issue(22, "linear:MET-2")], {22: [labeled("linear:MET-2")]})
    for target in [None, "MET-2"]:
        with pytest.raises(sync.SyncError, match="zowel #17 als #22"):
            sync.issue_bindings(legacy, gh, target)


def test_removing_a_second_label_requires_authority():
    gh = registry([issue(17, "linear:MET-2")],
                  {17: [labeled("linear:MET-2"), labeled("linear:MET-3"),
                        labeled("linear:MET-3", actor=999, action="unlabeled")]})
    with pytest.raises(sync.SyncError, match="repositorybeheerder"):
        sync.issue_bindings([], gh, "MET-2")


def test_only_handoff_for_affected_open_pr_and_exact_head_is_rerun(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(sync.__file__).parent))
    import recheck_handoff as recheck

    sha = "a" * 40
    head = {"sha": sha, "ref": "feature", "repo": {"full_name": sync.REPOSITORY}}
    prs = [{"number": number, "head": head, "state": "open", "body": f"Fixes MET-{met}"}
           for number, met in ((1345, 212), (1300, 100))]
    run = {"id": 333, "head_sha": sha, "head_branch": "feature", "head_repository": head["repo"],
           "status": "completed", "pull_requests": [{"number": 1345}]}

    def read(path):
        if path.endswith("/pulls/1345"):
            return prs[0]
        assert "/actions/workflows/pr-handoff.yml/runs?" in path and "head_sha=" + sha in path
        return {"workflow_runs": [dict(run, id=331, head_sha="b"*40),
                                  dict(run, id=332, pull_requests=[{"number": 1300}]), run]}

    gh = SimpleNamespace(pages=lambda path: prs, api=SimpleNamespace(github=read))
    event = {"action": "unlabeled", "issue": issue(1337), "label": {"name": "linear:MET-212"}}
    requested = []
    recheck.refresh(event, gh, requested.append)
    assert requested == [333]
    event["label"]["name"] = "documentation"
    recheck.refresh(event, gh, requested.append)
    assert requested == [333]


def test_untrusted_registration_does_not_authorize_legacy_reassignment():
    old = [sync.Binding(17, "MET-1")]
    gh = registry([issue(17, "linear:MET-2")], {17: [labeled("linear:MET-2", actor=999)]})
    for target in ["MET-1", "MET-2", None]:
        with pytest.raises(sync.SyncError, match="repositorybeheerder"):
            sync.issue_bindings(old, gh, target)


def test_permission_lookup_checks_the_identity_and_admin_role():
    actor = {"id": 321, "login": "maintainer"}
    result = {"user": {"id": 321}, "permission": "write"}
    gh = sync.GitHub(SimpleNamespace(github=lambda path: result))
    assert not gh.binding_admin(actor)
    result["permission"] = "admin"
    assert gh.binding_admin(actor)
    result["user"]["id"] = 123
    assert not gh.binding_admin(actor)
    assert not gh.binding_admin({})


def test_changed_binding_blocks_the_pending_linear_write():
    from tests.test_linear_github_sync import GitHub, Linear
    gh = GitHub()
    linear = Linear()

    def revoked(binding):
        raise sync.SyncError(f"{binding.linear_issue} ingetrokken")

    with pytest.raises(sync.SyncError, match="ingetrokken"):
        sync.reconcile([sync.Binding(729, "MET-36")], gh, linear, apply=True, verify_binding=revoked)
    assert linear.writes == []


def test_recheck_job_reads_only_main_and_never_uses_linear_secret():
    from pathlib import Path
    import yaml
    path = Path(sync.__file__).resolve().parents[1] / ".github/workflows/linear-github-sync.yml"
    workflow = yaml.safe_load(path.read_text())
    events = workflow.get("on", workflow.get(True))
    assert {"labeled", "unlabeled"} <= set(events["issues"]["types"])
    job = workflow["jobs"]["recheck-handoff"]
    assert job["permissions"] == {"contents":"read","pull-requests":"read","actions":"write"}
    checkout, refresh = job["steps"]
    assert checkout["with"] == {"ref": "refs/heads/main", "persist-credentials": False}
    assert refresh["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert refresh["run"] == "python3 scripts/recheck_handoff.py"
