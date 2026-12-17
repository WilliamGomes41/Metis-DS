"""#741: one native decision-review command owner; preserve the domain transition.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from tests.ko_review_fixture_support import affirmative_assessment
from copy import deepcopy

import psycopg
import pytest

from src.operations_console_v1 import ConsoleError
from src.review.review_ledger import append_event, read_events, register_backend, unregister_backend, verify_ledger
from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError
from src.workflows.workflow_badge_counts_postgres_v1 import (
    FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole,
    FastBadgePostgresCompleteWorkflowDurablePublicationConsole,
)
from src.workflows.workflow_transaction_v1 import workflow_transaction
from tests.complete_workflow_support import complete_console, complete_postgres  # noqa: F401
from tests.test_678_store_command_postgres import (
    _assert_document_authority_without_mirrors, _count_reloads,
    _spy_mirror_writes_inside_transaction,
)
from tests.test_decision_graph_chain import _accounts, command, complete_graph, ingest
from tests.test_durable_publication_console_v1 import MemorySourceStore
from tests.test_r2_rollback_remirror_postgres import _assert_review_authority_without_mirrors


@pytest.fixture(params=[
    FastBadgePostgresCompleteWorkflowDurablePublicationConsole,
    FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole,
], ids=["local-r-plus", "azure-r-plus"])
def prepared(request, tmp_path, complete_postgres):
    console = complete_console(tmp_path, complete_postgres, request.param,
                               immutable_source_store=MemorySourceStore())
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    return console, accounts, sid


def _state(console, sid):
    return deepcopy((console.workflow_document_store.get_envelope(sid),
        console.workflow_document_store.list_document_objects(sid),
        console.workflow_review_store.read_bindings(),
        console.workflow_review_store.read_events()))


def _mirrors(console, sid):
    _assert_review_authority_without_mirrors(console)
    _assert_document_authority_without_mirrors(console, sid)


def _update(console, accounts, sid, command_id="graph-1"):
    return console.update_decision_graph(
        **command(console, accounts, sid, command_id, graph=complete_graph(console, sid)))


def _ready_to_confirm(console, accounts, sid):
    _update(console, accounts, sid, "initial-graph")
    for obj in console.snapshot_objects(sid):
        if obj["object_type"] != "document":
            console.review_object(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                                  object_id=obj["object_id"], decision="approve", confirmed_object_type="node", assessment=affirmative_assessment(), evidence_not_applicable=True)
    _update(console, accounts, sid, "graph-1")


@pytest.mark.parametrize("action", ["graph", "confirm"])
def test_decision_command_has_one_reload_and_no_mirrors_before_commit(prepared, monkeypatch, action):
    console, accounts, sid = prepared
    if action == "confirm":
        _ready_to_confirm(console, accounts, sid)
    inside = _spy_mirror_writes_inside_transaction(monkeypatch, console)
    reloads = _count_reloads(monkeypatch, console)
    if action == "graph":
        result = _update(console, accounts, sid)
    else:
        result = console.confirm_decision_graph(**command(console, accounts, sid, "confirm-1"))
    assert result.get("idempotent") is not True
    assert inside == [], f"mirror writes inside decision command transaction: {inside}"
    assert len(reloads) == 1
    _mirrors(console, sid)


@pytest.mark.parametrize("fault", ["body", "commit", "recovery"])
def test_fault_keeps_original_error_and_rolled_back_state(prepared, monkeypatch, fault):
    console, accounts, sid = prepared
    before = _state(console, sid)
    inside = _spy_mirror_writes_inside_transaction(monkeypatch, console)
    original = console._commit_prepared_store
    if fault == "commit":
        with psycopg.connect(console.workflow_document_store.config.dsn) as con:
            con.execute("CREATE TABLE decision_parent (id integer PRIMARY KEY)")
            con.execute("CREATE TABLE decision_commit_fault (id integer REFERENCES decision_parent(id) DEFERRABLE INITIALLY DEFERRED)")

    def fail(**kwargs):
        original(**kwargs)
        assert _state(console, sid) != before
        if fault == "commit":
            with console.workflow_document_store._connect() as con:
                con.execute("INSERT INTO decision_commit_fault VALUES (1)")
        else:
            raise ConsoleError("decision_command_fault")

    monkeypatch.setattr(console, "_commit_prepared_store", fail)
    if fault == "recovery":
        def broken_recovery():
            raise OSError("decision_recovery_fault")
        monkeypatch.setattr(console, "_refresh_review_runtime", broken_recovery)
    error = psycopg.errors.ForeignKeyViolation if fault == "commit" else ConsoleError
    with pytest.raises(error, match=None if fault == "commit" else "^decision_command_fault$"):
        _update(console, accounts, sid)
    assert inside == []
    assert _state(console, sid) == before
    _mirrors(console, sid)


@pytest.mark.parametrize("boundary", ["raw", "owned"])
def test_decision_command_remains_an_independent_command(prepared, boundary):
    console, accounts, sid = prepared
    before = _state(console, sid)
    context = (workflow_transaction(console.workflow_review_store) if boundary == "raw"
               else console._store_command(sid))
    with context:
        with pytest.raises(ConsoleError, match="^decision_review_independent_transaction_required$"):
            _update(console, accounts, sid)
    assert _state(console, sid) == before
    _mirrors(console, sid)


def test_decision_command_ignores_inaccessible_mirrors(prepared, monkeypatch, caplog):
    console, accounts, sid = prepared
    from src import operations_console_v1 as operations
    original = operations._atomic_write

    def broken(path, *args, **kwargs):
        if path == (console.runtime / "envelopes.json"):
            raise RuntimeError("decision_mirror_fault")
        return original(path, *args, **kwargs)

    graph_command = command(console, accounts, sid, "graph-1", graph=complete_graph(console, sid))
    with monkeypatch.context() as patch:
        patch.setattr(operations, "_atomic_write", broken)
        result = console.update_decision_graph(**graph_command)
    assert result.get("idempotent") is not True
    events = console.workflow_review_store.read_events()
    assert any(event["event_type"] == "decision_review_command"
               and event["details"].get("command_id") == "graph-1" for event in events)
    assert not any("remirror" in record.message for record in caplog.records)
    assert console.update_decision_graph(**graph_command)["idempotent"]


def test_decision_receipt_uses_console_without_path_registration(prepared, monkeypatch, tmp_path, complete_postgres):
    console, accounts, sid = prepared
    store = console.workflow_review_store
    path = console._ledger_path.with_name("unregistered.jsonl")
    monkeypatch.setattr(console, "_ledger_path", path)
    assert store.read_events() == []
    request = command(console, accounts, sid, "fresh", graph=complete_graph(console, sid))
    assert not console.update_decision_graph(**request)["idempotent"]
    assert not path.exists()
    event, = store.read_events()
    assert event["details"]["command_id"] == "fresh"
    assert console.update_decision_graph(**request)["idempotent"]
    assert store.read_events() == [event]
    restarted = complete_console(tmp_path, complete_postgres, type(console),
                                 immutable_source_store=MemorySourceStore())
    monkeypatch.setattr(restarted, "_ledger_path", path)
    # An unrelated registration cannot supply even the nested event buffer.
    register_backend(path, object())
    try:
        assert restarted.update_decision_graph(**request)["idempotent"]
    finally:
        unregister_backend(path)
    assert restarted.workflow_review_store.read_events() == [event]
    assert not path.exists()


@pytest.mark.parametrize("failure", ["missing", "unreachable", "flush"])
def test_decision_ledger_failure_never_writes_local_receipt(prepared, monkeypatch, failure):
    console, accounts, sid = prepared
    request = command(console, accounts, sid, "fault", graph=complete_graph(console, sid))
    before = _state(console, sid)
    path = console._ledger_path.with_name("unregistered.jsonl")
    store = console.workflow_review_store

    def unreachable(*args, **kwargs):
        raise psycopg.OperationalError("synthetic unavailable")

    def flush_failure(events):
        assert events[-1]["details"]["command_id"] == "fault"
        raise WorkflowReviewStoreError("workflow_review_events_write_failed")

    with monkeypatch.context() as patch:
        patch.setattr(console, "_ledger_path", path)
        if failure == "missing":
            patch.delattr(console, "workflow_review_store")
            expected = "workflow_review_store_required_for_document_store"
        elif failure == "unreachable":
            patch.setattr(store, "_connect", unreachable)
            expected = "workflow_review_events_read_failed"
        else:
            patch.setattr(store, "_flush_buffer", flush_failure)
            expected = "workflow_review_events_write_failed"
        with pytest.raises(RuntimeError, match=f"^{expected}$"):
            console.update_decision_graph(**request)
    assert _state(console, sid) == before
    assert not path.exists()


def test_offline_review_history_keeps_chain_validation(tmp_path):
    path = tmp_path / "history.jsonl"
    events = [append_event(path, event_type="historical", object_id=str(i), object_version="1",
                           actor="synthetic", details={}) for i in range(2)]
    assert read_events(path) == events
    assert verify_ledger(path) == []
    path.write_bytes(path.read_bytes().replace(b"synthetic", b"modified", 1))
    assert verify_ledger(path) == ["event_hash_mismatch:0"]
