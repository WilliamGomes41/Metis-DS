"""Review and correction through both PostgreSQL production consoles.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale restart rollback
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from functools import wraps

import pytest

from src.console_error import ConsoleError
from src.review import review_authorization_v1
from tests.test_a09_source_repair import PASSWORD, ROOT, setup_repair
from tests.test_publication_chain_recovery_v1 import FakeBlobStore


@pytest.fixture(params=[False, True], ids=["durable", "azure"])
def candidate(request, tmp_path, production_console):
    azure = request.param
    blobs = FakeBlobStore() if azure else None

    def factory():
        return production_console(
            root=ROOT, azure=azure, immutable_source_store=blobs,
            processing_binder=lambda console: None,
            source_store=tmp_path / "sources", runtime=tmp_path / "runtime",
        )

    return setup_repair(tmp_path, factory=factory, production_console=production_console)


@pytest.fixture(params=["review_object", "correct_object"])
def operation(candidate, request):
    console, sid, obj, reviewer, fresh = candidate
    command = dict(
        actor_id=reviewer["account_id"], snapshot_id=sid, object_id=obj["object_id"],
        expected_revision=console.objects_revision(sid),
    )
    if request.param == "review_object":
        command.update(decision="reject", comment="Kandidaat afgewezen.")
    else:
        command["patch"] = {"reason": "Hercontrole", "operations": [
            {"op": "set", "path": "content.clean_text", "value": obj["content"]["clean_text"]},
        ]}
    return request.param, command


def observe(monkeypatch, console, names):
    calls = []

    def spy(name, original):
        @wraps(original)
        def record(*args, **kwargs):
            calls.append(name)
            return original(*args, **kwargs)
        return record

    for name in names:
        owner = review_authorization_v1 if name == "require_human_reviewer" else console
        monkeypatch.setattr(owner, name, spy(name, getattr(owner, name)))
    return calls


def test_decision_order_and_stale_replay(candidate, operation, monkeypatch):
    console, sid, _, _, fresh = candidate
    name, command = operation
    steps = {
        "review_object": [
            "_apply_review_submission", "_review_with_repair_gate", "_review_with_follow_up",
            "_apply_review_decision", "require_human_reviewer", "_commit_prepared_store",
            "_append_audit_evidence",
        ],
        "correct_object": [
            "_correct_source_bound_object", "_validate_source_bound_patch",
            "_correct_object_revision", "_commit_prepared_store",
        ],
    }
    calls = observe(monkeypatch, console, steps[name])
    before = console.workflow_review_store.read_events()
    getattr(console, name)(**command)
    assert calls == steps[name]
    restarted = fresh()
    events = restarted.workflow_review_store.read_events()
    assert [event["event_type"] for event in events[len(before):]] == {
        "review_object": ["clinical_review_reject", "review_audit_evidence"],
        "correct_object": ["revision_created", "quality_object_corrected"],
    }[name]
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        getattr(restarted, name)(**command)
    assert restarted.workflow_review_store.read_events() == events


@pytest.mark.parametrize("role", ["reviewer", "publisher"])
def test_unauthorized_actor_cannot_commit(candidate, operation, monkeypatch, role):
    console, sid, _, _, fresh = candidate
    name, command = operation
    other = console.create_account(username="other", password=PASSWORD, roles=(role,))
    before = console.workflow_review_store.read_events()
    calls = observe(monkeypatch, console, ["_commit_prepared_store"])
    error = "reviewer_not_named_on_snapshot"
    if role == "publisher":
        error = "reviewer_role_required" if name == "review_object" else "correction_role_required"
    with pytest.raises(ConsoleError, match=error):
        getattr(console, name)(**{**command, "actor_id": other["account_id"]})
    assert calls == []
    restarted = fresh()
    assert restarted.objects_revision(sid) == command["expected_revision"]
    assert restarted.workflow_review_store.read_events() == before


def test_internal_failure_rolls_back_without_retry(candidate, operation, monkeypatch):
    console, sid, obj, _, fresh = candidate
    name, command = operation
    before = console.workflow_review_store.read_events()
    write = console._commit_prepared_store
    writes = []

    def fail_after_write(*args, **kwargs):
        write(*args, **kwargs)
        writes.append(sid)
        raise TypeError("injected after write")

    monkeypatch.setattr(console, "_commit_prepared_store", fail_after_write)
    with pytest.raises(TypeError, match="injected after write"):
        getattr(console, name)(**command)
    assert writes == [sid]
    restarted = fresh()
    assert restarted.objects_revision(sid) == command["expected_revision"]
    assert restarted._current_object(sid, obj["object_id"]) == obj
    assert restarted.workflow_review_store.read_events() == before


@pytest.mark.parametrize("field", ["repair", "repair_spec"])
def test_ordinary_review_stops_at_forged_repair(candidate, monkeypatch, field):
    console, sid, obj, reviewer, fresh = candidate
    revision = console.objects_revision(sid)
    events = console.workflow_review_store.read_events()
    calls = observe(monkeypatch, console, [
        "_review_with_repair_gate", "_review_with_follow_up", "_apply_review_decision",
        "_commit_prepared_store", "_append_audit_evidence",
    ])
    with pytest.raises(ConsoleError, match="structured_repair_required"):
        console.review_object(
            actor_id=reviewer["account_id"], snapshot_id=sid, object_id=obj["object_id"],
            expected_revision=revision, decision="reject", comment="Afwijzen", **{field: {}},
        )
    assert calls == ["_review_with_repair_gate"]
    restarted = fresh()
    assert restarted.objects_revision(sid) == revision
    assert restarted.workflow_review_store.read_events() == events


def test_each_constructor_participates_once_on_restart(candidate, monkeypatch):
    console, sid, _, _, fresh = candidate
    owners = [cls for cls in type(console).__mro__ if cls is not object and "__init__" in vars(cls)]
    calls = []

    def track(owner, init):
        @wraps(init)
        def record(self, *args, **kwargs):
            calls.append(owner)
            return init(self, *args, **kwargs)
        return record

    for owner in owners:
        monkeypatch.setattr(owner, "__init__", track(owner, owner.__init__))
    restarted = fresh()
    assert calls == owners
    assert restarted.objects_revision(sid) == console.objects_revision(sid)


def test_unbound_text_stops_before_revision_and_audit(candidate, monkeypatch):
    console, sid, obj, reviewer, fresh = candidate
    revision = console.objects_revision(sid)
    before = console.workflow_review_store.read_events()
    calls = observe(monkeypatch, console, [
        "_validate_source_bound_patch", "_correct_object_revision", "_commit_prepared_store",
    ])
    with pytest.raises(ConsoleError, match="correction_not_source_bound"):
        console.correct_object(
            actor_id=reviewer["account_id"], snapshot_id=sid, object_id=obj["object_id"],
            expected_revision=revision,
            patch={"reason": "Hercontrole", "operations": [
                {"op": "set", "path": "content.clean_text", "value": "Deze tekst ontbreekt in de bron."},
            ]},
        )
    assert calls == ["_validate_source_bound_patch"]
    restarted = fresh()
    assert restarted.objects_revision(sid) == revision
    assert restarted._current_object(sid, obj["object_id"]) == obj
    assert restarted.workflow_review_store.read_events() == before


@pytest.mark.parametrize("method", ["review_object", "approve_second_review", "reject_second_review"])
@pytest.mark.parametrize("field", ["username", "display_name"])
def test_forbidden_reviewer_cannot_record_a_decision(candidate, monkeypatch, method, field):
    console, sid, obj, reviewer, fresh = candidate
    actor = reviewer["account_id"]
    revision = console.objects_revision(sid)
    events = console.workflow_review_store.read_events()
    bindings = console.object_review_bindings(sid)
    require_role = console._require_role
    checks = []

    def forbidden_account(account_id, role, **kwargs):
        account = require_role(account_id, role, **kwargs)
        checks.append((account_id, role))
        return {**account, field: "  GroK\t BOT  "}

    # Account creation already rejects these names. Exercise the decision boundary
    # with a forbidden identity returned after a successful real role lookup.
    monkeypatch.setattr(console, "_require_role", forbidden_account)
    command = dict(actor_id=actor, snapshot_id=sid, object_id=obj["object_id"],
                   expected_revision=revision)
    if method != "approve_second_review":
        command["comment"] = "Afgewezen."
    if method == "review_object":
        command["decision"] = "reject"
    with pytest.raises(ConsoleError) as error:
        getattr(console, method)(**command)
    assert error.value.code == "forbidden_reviewer_identity"
    assert checks == [(actor, "reviewer")] * (3 if method == "review_object" else 1)
    restarted = fresh()
    assert restarted.objects_revision(sid) == revision
    assert restarted.object_review_bindings(sid) == bindings
    assert restarted.workflow_review_store.read_events() == events
