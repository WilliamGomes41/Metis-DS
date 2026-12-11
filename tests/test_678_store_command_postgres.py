"""#678 Storeopdracht: one owner per durable command in the R+ review topology.

U1: bounded commands never reload shared maps; one captured batch workspace is
    reused by every member (constant in batch size for the legacy m2 command).
U2: a nested level joins with a savepoint; a caught nested fault leaves no
    phantom ledger line and no mirror written inside the open transaction.
U3 (B1): disk mirrors are written only after the commit or rollback.
U4: the original error survives a failing recovery; a failing mirror rebuild
    after a commit does not fail the committed command.
Foreign consoles MAG NIET join an open command.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from tests.ko_review_fixture_support import affirmative_assessment
import json
import logging
import pathlib
import threading
from copy import deepcopy

import pytest

from src.operations_console_v1 import ConsoleError
from src.workflows import review_mutation_v1 as review_mutation
from src.workflows.reprocessing_transaction_v1 import reprocessing_transaction
from src.review.proportionate_review_v1 import _batch_type
from src.review.review_ledger import append_event
from src.workflows import workflow_documents_cutover_v1 as documents_cutover
from src.workflows import workflow_review_cutover_v1 as rc
from src.workflows.workflow_transaction_v1 import workflow_transaction_active
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401
from tests.test_r2_rollback_remirror_postgres import (
    _approve, _assert_review_authority_without_mirrors, _console, _inject_fault, _setup, _state,
)


def _count_reloads(monkeypatch, console):
    calls = []
    original = console.workflow_document_store.list_envelopes

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(console.workflow_document_store, "list_envelopes", counting)
    return calls


def _spy_mirror_writes_inside_transaction(monkeypatch, console):
    """Record every disk-mirror write that happens while a transaction is open."""
    inside = []
    mirror_paths = {console._ledger_path.resolve(), (console.runtime / "publish_authorizations.json").resolve(),
                    (console.runtime / "envelopes.json").resolve()}

    def is_mirror(path):
        path = pathlib.Path(path).resolve()
        return path in mirror_paths or path.parent == (console.runtime / "objects").resolve()

    import os
    original_os_open = os.open

    def os_open_spy(path, flags, *args, **kwargs):
        if not isinstance(path, int) and workflow_transaction_active() and is_mirror(path):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                inside.append(("os.open", pathlib.Path(path).name))
        return original_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", os_open_spy)
    original_open = pathlib.Path.open

    def open_spy(self, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "awx+") and workflow_transaction_active() and is_mirror(self):
            inside.append(("append", self.name))
        return original_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", open_spy)
    return inside


def _assert_document_authority_without_mirrors(console, sid):
    assert not (console.runtime / "objects" / f"{sid}.jsonl").exists()
    assert not (console.runtime / "envelopes.json").exists()
    assert console._load_objects(sid) == console.workflow_document_store.list_document_objects(sid)
    assert console._envelope(sid) == console.workflow_document_store.get_envelope(sid)


def test_u1_bounded_approve_has_no_shared_map_reload(workflow_postgres, tmp_path, monkeypatch):
    console, rid, sid, (obj_a, _obj_b) = _setup(tmp_path, workflow_postgres)
    reloads = _count_reloads(monkeypatch, console)
    _approve(console, rid, sid, obj_a)
    print("U1_APPROVE_RELOADS", len(reloads))
    assert reloads == [], 'A bounded Review command must not reload shared document maps'


@pytest.mark.parametrize('batch_size', [1, 2])
def test_u1_batch_reloads_constant_in_k(workflow_postgres, tmp_path, monkeypatch, batch_size):
    console, rid, sid, queue = _setup(tmp_path, workflow_postgres)
    selected = queue[:batch_size]
    reloads = _count_reloads(monkeypatch, console)
    store = console.workflow_document_store
    selected_ids = {obj['object_id'] for obj in selected}
    before_unselected = {obj['object_id']: obj for obj in
        store.review_command_current_heads(sid, [obj['object_id'] for obj in queue])
        if obj['object_id'] not in selected_ids}
    captures, original = [], store.review_command_window
    def capture(snapshot_id, object_ids):
        assert workflow_transaction_active(), 'Legacy batch capture must use its actual command transaction'
        captures.append((snapshot_id, set(object_ids)))
        return original(snapshot_id, object_ids)
    monkeypatch.setattr(store, 'review_command_window', capture)
    result = console.batch_review_normal_risk(
        actor_id=rid, snapshot_id=sid, object_ids=[obj["object_id"] for obj in selected],
        expected_revision=console.objects_revision(sid),
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    print("U1_BATCH_RELOADS", len(reloads), "CAPTURES", len(captures), "k", len(selected))
    assert reloads == [], 'A bounded batch must not reload shared document maps'
    assert len(captures) == 1, 'Every member must reuse one captured legacy command workspace'
    assert captures[0][0] == sid
    assert {obj['object_id'] for obj in selected} <= captures[0][1]
    assert {obj['object_id'] for obj in result} == {obj['object_id'] for obj in selected}
    assert all(obj['governance']['validation_status'] == 'approved' for obj in result)
    persisted = store.review_command_current_heads(sid, [obj['object_id'] for obj in queue])
    assert {obj['object_id']: obj for obj in persisted if obj['object_id'] not in selected_ids} == before_unselected
    assert all(obj['governance']['validation_status'] == 'approved' for obj in persisted
               if obj['object_id'] in selected_ids)
    _assert_review_authority_without_mirrors(console)
    _assert_document_authority_without_mirrors(console, sid)


def test_u3_no_mirror_write_inside_open_transaction_on_approve(workflow_postgres, tmp_path, monkeypatch):
    console, rid, sid, (obj_a, _obj_b) = _setup(tmp_path, workflow_postgres)
    inside = _spy_mirror_writes_inside_transaction(monkeypatch, console)
    _approve(console, rid, sid, obj_a)
    print("U3_APPROVE_INSIDE", inside)
    assert inside == [], f"mirror written inside the open transaction: {inside}"
    _assert_review_authority_without_mirrors(console)
    _assert_document_authority_without_mirrors(console, sid)


def test_u2_caught_nested_fault_writes_no_mirror_inside_transaction(workflow_postgres, tmp_path, monkeypatch):
    console, rid, sid, (obj_a, obj_b) = _setup(tmp_path, workflow_postgres)
    inside = _spy_mirror_writes_inside_transaction(monkeypatch, console)
    with review_mutation.atomic_snapshot_mutation(console, sid):
        try:
            with review_mutation.atomic_snapshot_mutation(console, sid):
                _approve(console, rid, sid, obj_a)
                raise RuntimeError("u2_caught_inner")
        except RuntimeError as exc:
            assert str(exc) == "u2_caught_inner"
        _approve(console, rid, sid, obj_b)
    print("U2_CAUGHT_INSIDE", inside)
    assert inside == [], f"mirror written inside the open transaction: {inside}"
    approved = {b["object_id"] for rows in console.workflow_review_store.read_bindings().values() for b in rows}
    assert obj_b["object_id"] in approved and obj_a["object_id"] not in approved
    _assert_review_authority_without_mirrors(console)
    _assert_document_authority_without_mirrors(console, sid)


def test_u2_unbuffered_event_in_failed_participant_leaves_no_phantom_ledger_line(workflow_postgres, tmp_path):
    console, rid, sid, _queue = _setup(tmp_path, workflow_postgres)
    with console._reprocessing_transaction(sid):
        try:
            with console._reprocessing_transaction(sid):
                append_event(console._ledger_path, event_type="u2_phantom_probe", object_id="probe",
                             object_version="1.0.0", actor="bert", details={"snapshot_id": sid})
                raise RuntimeError("u2_participant_fault")
        except RuntimeError:
            pass
    events = console.workflow_review_store.read_events()
    assert not [e for e in events if e.get("event_type") == "u2_phantom_probe"]
    _assert_review_authority_without_mirrors(console)


def test_u3_reprocessing_rollback_leaves_no_uncommitted_envelope_mirror(workflow_postgres, tmp_path):
    """S14 (#708): a commit inside a reprocessing command that later fails MAG NIET
    leave the uncommitted envelope in the disk mirror."""
    console, _rid, sid, _queue = _setup(tmp_path, workflow_postgres)
    before = deepcopy(console.workflow_document_store.get_envelope(sid))
    with pytest.raises(RuntimeError, match="^u3_outer_fault$"):
        with console._reprocessing_transaction(sid):
            changed = deepcopy(console._envelope(sid))
            changed["title"] = "Begrippen (uncommitted)"
            console._commit_prepared_store(envelopes={sid: changed}, snapshot_id=sid)
            raise RuntimeError("u3_outer_fault")
    assert console.workflow_document_store.get_envelope(sid) == before
    assert console._envelope(sid) == before
    assert not (console.runtime / "envelopes.json").exists()
    _assert_review_authority_without_mirrors(console)


def test_u4_correct_object_original_error_survives_failing_recovery(workflow_postgres, tmp_path, monkeypatch):
    console, rid, sid, (_obj_a, obj_b) = _setup(tmp_path, workflow_postgres)
    from src.review.deterministic_review_repair_v1 import REPAIR_SOURCE_UNITS
    units = console.source_units(snapshot_id=sid, object_id=obj_b["object_id"])
    before = _state(console, sid)
    flag = threading.Event()
    _inject_fault(monkeypatch, flag)
    # Source resolution now uses the existing prepared commit entry point.
    # Inject after its actual native write as well as the serial legacy owner.
    prepared = console.workflow_document_store.apply_prepared_review_changes

    def fail_prepared(*args, **kwargs):
        prepared(*args, **kwargs)
        flag.set()
        raise RuntimeError("r2_injected_fault")

    monkeypatch.setattr(console.workflow_document_store, "apply_prepared_review_changes", fail_prepared)

    def failing_remirror():
        raise RuntimeError("remirror_down")

    monkeypatch.setattr(console, "_refresh_review_runtime", failing_remirror)
    with pytest.raises(RuntimeError, match="^r2_injected_fault$"):
        console.submit_review_resolution(
            actor_id=rid, snapshot_id=sid, object_id=obj_b["object_id"],
            expected_revision=console.objects_revision(sid),
            suitability="nee", comment="Herstel deze bronselectie.",
            repair_kind=REPAIR_SOURCE_UNITS,
            source_unit_ids=[units[0]["unit_id"]],
        )
    assert flag.is_set()
    assert _state(console, sid) == before
    assert _state(_console(tmp_path, workflow_postgres), sid) == before


def test_u4_inaccessible_mirror_does_not_affect_committed_command(workflow_postgres, tmp_path, monkeypatch, caplog):
    console, rid, sid, (obj_a, _obj_b) = _setup(tmp_path, workflow_postgres)
    from src import operations_console_v1 as operations
    original = operations._atomic_write
    bindings_path = (console.runtime / "publish_authorizations.json").resolve()

    def failing_write(path, *args, **kwargs):
        if pathlib.Path(path).resolve() == bindings_path:
            raise RuntimeError("mirror_disk_down")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(operations, "_atomic_write", failing_write)
    caplog.set_level(logging.WARNING, logger="src.workflows.workflow_review_cutover_v1")
    rows = _approve(console, rid, sid, obj_a)
    assert any(row["object_id"] == obj_a["object_id"] for row in rows)
    approved = {b["object_id"] for b in console.workflow_review_store.read_bindings().get(sid, [])}
    assert obj_a["object_id"] in approved
    messages = [r.getMessage() for r in caplog.records]
    print("U4_AFTER_COMMIT", messages)
    assert not any("remirror" in m for m in messages)
    assert not any("mirror_disk_down" in m for m in messages), "warning MAG NIET carry exception text"


def _foreign_console(root, config, runtime):
    from tests.complete_workflow_support import complete_console
    return complete_console(root, config, runtime=runtime)


@pytest.mark.parametrize("operation", [
    pytest.param(review_mutation.atomic_snapshot_mutation, id="review"),
    pytest.param(reprocessing_transaction, id="reprocessing"),
])
def test_foreign_console_cannot_join_open_command(workflow_postgres, tmp_path, operation):
    """Another console MAG NIET borrow this command's connection. It gets its own
    runtime here: on a shared runtime the pre-#678 code self-deadlocks on store.lock."""
    console, _rid, sid, _queue = _setup(tmp_path, workflow_postgres)
    other = _foreign_console(tmp_path, workflow_postgres, tmp_path / "runtime-other")
    before = _state(console, sid)
    entered = []
    with pytest.raises(ConsoleError, match="store_command_foreign_owner"):
        with review_mutation.atomic_snapshot_mutation(console, sid):
            with operation(other, sid):
                entered.append(sid)
    assert entered == [], "the foreign console MAG NIET enter the open command"
    assert _state(console, sid) == before
    _assert_review_authority_without_mirrors(console)


def test_successful_nested_approve_commits_once_and_mirrors_after(workflow_postgres, tmp_path, monkeypatch):
    console, rid, sid, (obj_a, _obj_b) = _setup(tmp_path, workflow_postgres)
    events_before = console.workflow_review_store.read_events()
    with review_mutation.atomic_snapshot_mutation(console, sid):
        with review_mutation.atomic_snapshot_mutation(console, sid):
            _approve(console, rid, sid, obj_a)
    events = console.workflow_review_store.read_events()[len(events_before):]
    assert [e.get("event_type") for e in events].count("clinical_review_approve") == 1
    _assert_review_authority_without_mirrors(console)
    _assert_document_authority_without_mirrors(console, sid)
    assert _batch_type(obj_a)


def test_u2_failed_participant_refresh_poisons_the_command(workflow_postgres, tmp_path, monkeypatch):
    """Codex P1 on #739: when the refresh after a caught participant fault fails,
    the owner MAG NIET commit the stale in-process state; the command rolls back."""
    console, rid, sid, (obj_a, obj_b) = _setup(tmp_path, workflow_postgres)
    before = _state(console, sid)
    original = console.workflow_review_store.read_bindings
    armed = []

    def failing_after_fault(*args, **kwargs):
        if armed:
            raise RuntimeError("read_bindings_down")
        return original(*args, **kwargs)

    monkeypatch.setattr(console.workflow_review_store, "read_bindings", failing_after_fault)
    with pytest.raises(ConsoleError, match="store_command_participant_refresh_failed"):
        with review_mutation.atomic_snapshot_mutation(console, sid):
            try:
                with review_mutation.atomic_snapshot_mutation(console, sid):
                    _approve(console, rid, sid, obj_a)
                    armed.append(1)
                    raise RuntimeError("u2_caught_inner")
            except RuntimeError as exc:
                assert str(exc) == "u2_caught_inner"
            armed.clear()
    assert _state(_console(tmp_path, workflow_postgres), sid) == before
