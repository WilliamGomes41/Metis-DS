"""Document readers must not substitute history or a different snapshot.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from types import SimpleNamespace

import pytest

from src.console_error import ConsoleError
from src.documents import test_document_deletion_v1 as deletion
from src.operations_console_v1 import OperationsConsole
from src.review.source_context_commands_v1 import confirm_source_group, reset_source_group
from src.vorming.source_selection_ui_v1 import render_source_accountability
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from tests.characterization.overview_support import guideline_document
from tests.test_b6_source_group_command import _document, _by_text, _command, FIRST
from tests.test_review_command_bounded_http_v1 import physical_state


def forbidden(*args, **kwargs):
    pytest.fail("unexpected alternative read or write")


@pytest.mark.parametrize("route", ["current", "inventory", "reset"])
@pytest.mark.parametrize("missing", [True, False])
def test_unavailable_store_never_reads_alternative_inputs(route, missing):
    account = {"account_id": "reviewer", "roles": ["reviewer"]}
    console = SimpleNamespace(
        _document_reads=lambda: None,
        _require_role=lambda *_: account,
        _envelope=lambda sid: {"snapshot_id": sid, "named_reviewers": ["reviewer"]},
        _load_objects=forbidden, snapshot_objects_and_revision=forbidden,
        _store_write_lock=forbidden,
    )
    if not missing:
        console.workflow_document_store = None
    with pytest.raises(ConsoleError, match="workflow_document_unavailable"):
        if route == "current":
            OperationsConsole._read_current_objects(console, "sid")
        elif route == "inventory":
            render_source_accountability(console, account, "sid")
        else:
            reset_source_group(console, actor_id="reviewer", snapshot_id="sid", group_command_id="group",
                               reason="reset", command_id="reset", expected_revision="revision")


def test_current_objects_accepts_empty_but_never_caches_a_failed_read():
    reads = SimpleNamespace(current_objects={})
    store = SimpleNamespace()
    console = SimpleNamespace(_document_reads=lambda: reads, _load_objects=forbidden,
                              workflow_document_store=store)

    def read():
        return OperationsConsole._read_current_objects(console, "sid", envelope={"snapshot_id": "sid"})

    with pytest.raises(ConsoleError, match="workflow_document_unavailable"):
        read()

    def failed(sid):
        raise WorkflowDocumentStoreError("offline")

    store.current_document_objects = failed
    with pytest.raises(ConsoleError, match="workflow_document_unavailable") as error:
        read()
    assert isinstance(error.value.__cause__, WorkflowDocumentStoreError)
    assert reads.current_objects == {}
    def broken(sid):
        raise AttributeError("broken current projection")

    store.current_document_objects = broken
    with pytest.raises(AttributeError, match="broken current projection"):
        read()
    assert reads.current_objects == {}
    store.current_document_objects = lambda sid: []
    assert read() == []
    assert reads.current_objects == {"sid": []}


def test_reset_uses_only_recorded_predecessors_and_keeps_state(tmp_path, production_console, monkeypatch):
    console, sid, reviewer = _document(tmp_path, production_console=production_console)
    member = _by_text(console, sid, FIRST)
    confirm_source_group(console, **_command(console, sid, reviewer, ids=[member["object_id"]]))
    before = physical_state(console, sid)
    events = console.workflow_review_store.read_events()
    revision = console.objects_revision(sid)

    def failed(snapshot_id, identities):
        assert snapshot_id == sid
        assert identities == [(member["object_id"], member["object_version"])]
        raise WorkflowDocumentStoreError("offline")

    def broken(snapshot_id, identities):
        raise AttributeError("broken history")

    for reader, error_type, code in [
        (failed, ConsoleError, "workflow_document_unavailable"),
        (lambda *_: [], ConsoleError, "source_group_members_changed"),
        (broken, AttributeError, "broken history"),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(console.workflow_document_store, "review_command_versions", reader)
            with pytest.raises(error_type, match=code):
                reset_source_group(console, actor_id=reviewer, snapshot_id=sid, group_command_id="group-1",
                                   reason="reset", command_id="reset", expected_revision=revision)
        assert physical_state(console, sid) == before
        assert console.workflow_review_store.read_events() == events


def test_inventory_rechecks_revoked_role_and_refuses_read_failure(tmp_path, production_console, monkeypatch):
    console, sid, account = guideline_document(tmp_path, production_console=production_console)
    before = physical_state(console, sid)

    def failed(*args, **kwargs):
        raise WorkflowDocumentStoreError("offline")

    monkeypatch.setattr(console.workflow_document_store, "review_document_input", failed)
    monkeypatch.setattr(console, "snapshot_objects_and_revision", forbidden)
    with pytest.raises(ConsoleError, match="workflow_document_unavailable"):
        render_source_accountability(console, account, sid)
    console.workflow_identity_store.update_roles(account["account_id"], ["publisher"])
    with pytest.raises(ConsoleError, match="reviewer_role_required"):
        render_source_accountability(console, account, sid)
    assert physical_state(console, sid) == before


def test_ingest_and_deletion_keep_their_specific_refusals(monkeypatch):
    console = SimpleNamespace(_require_role=lambda *_: None, ingest=forbidden)
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "v1")
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
    with pytest.raises(ConsoleError, match="document_inputs_postgres_required"):
        OperationsConsole.ingest(
            console, actor_id="researcher", ingest_kind="new", title="Bron", version="1.0",
            date="2026-01-01", live_url="", class_="richtlijn", family="Test", named_reviewers=[],
        )
    monkeypatch.setenv("CONSOLE_TEST_DOCUMENT_DELETION", "on")
    with pytest.raises(ConsoleError, match="test_document_deletion_database_mismatch"):
        deletion._authorize(console, "publisher")
