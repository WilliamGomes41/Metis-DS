"""A new compact receipt can resume from its backup without converting an old row.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

import pytest

from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from src.workflows.workflow_chain_recovery_v1 import (
    PostgresWorkflowRecoveryAdapter, backup_workflow_chain, restore_workflow_chain,
)
from tests.postgres_support import database
from tests.production_support import production_application
from tests.test_availability_repair import bind
from tests.test_review_formation_problems import SECOND, execute, received
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore
from tests.test_workflow_chain_recovery_v1 import _install_schema


def assert_compact(store, sid):
    with store._connect() as con:
        rows = con.execute(
            "SELECT snapshot_id, document_storage_version, processing_storage_version "
            "FROM workflow.documents"
        ).fetchall()
    assert rows == [{"snapshot_id": sid, "document_storage_version": 1, "processing_storage_version": 1}]


def test_new_upload_resumes_from_empty_restore_after_admission_rollback(
    tmp_path, production_console, monkeypatch,
):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "v1")
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
    source = MemorySourceStore()

    def factory(**options):
        return production_console(azure=True, immutable_source_store=source, **options)

    console, sid, author, _, calls, mode, provider = received(tmp_path, factory, monkeypatch)
    store = console.workflow_document_store
    assert_compact(store, sid)
    assert source.blobs and not calls

    # The fixture accepts the first passage and rejects evidence for the second.
    execute(console, sid, author, "initial")
    assert console.processing_status(sid)["resume_allowed"]
    assert "source_formation_incomplete" in console.publication_readiness(sid)["blockers"]
    objects = console.snapshot_objects(sid)
    assert len(calls) == 3
    original = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(store.config))
    before = original.export_state()
    archive = tmp_path / "workflow.zip"
    backup_workflow_chain(archive, database=original, source_store=source)

    with database(store.config.dsn) as target:
        _install_schema(target.dsn)
        restored = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(target))
        restored.assert_empty()
        # Exercise the database binding itself, independently of ZIP checksums.
        broken = deepcopy(before)
        inputs = broken["formation_recovery"]["tables"]["document_inputs"]
        inputs[0]["refs"]["extraction_hash"] = "0" * 64
        with pytest.raises(PublicationChainRecoveryError, match="workflow_database_restore_failed") as failure:
            restored.restore_state(broken)
        assert "formation_evidence_active_binding_changed" in str(failure.value.__cause__)
        restored.assert_empty()

        blobs = MemorySourceStore()
        result = restore_workflow_chain(archive, database=restored, source_store=blobs)
        assert result["ok"] and result["workflow_integrity"]["ok"]
        assert blobs.blobs == source.blobs
        assert restored.export_state()["formation_recovery"] == before["formation_recovery"]

        monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "legacy")
        app = production_application(tmp_path / "restored", target, azure=True,
                                     immutable_source_store=blobs, processing_binder=lambda console: None)
        restarted = app.state.operations_kernel
        bind(restarted, provider)
        current = restarted.workflow_document_store
        assert_compact(current, sid)
        assert current.get_envelope(sid) == store.get_envelope(sid)
        assert current.processing_history_input(sid) == store.processing_history_input(sid)
        assert restarted.snapshot_objects(sid) == objects
        assert restarted.processing_status(sid)["resume_allowed"]
        assert len(calls) == 3

        mode["broken"] = False
        revision = restarted.objects_revision(sid)
        attempt = execute(restarted, sid, author, "resume")
        assert attempt["kind"] == "resume"
        assert not restarted.processing_status(sid)["formation_incomplete"]
        assert "source_formation_incomplete" not in restarted.publication_readiness(sid)["blockers"]
        assert not restarted.publication_readiness(sid)["publish_allowed"]
        same, fresh = restarted.reserve_source_selection(
            actor_id=author, snapshot_id=sid, command_id="resume", expected_revision=revision)
        assert not fresh and same["attempt_id"] == attempt["attempt_id"]
        assert len(calls) == 4 and [b["text"] for b in calls[-1]["source_blocks"]] == [SECOND]
        assert_compact(current, sid)


def test_recovery_requires_both_storage_versions_for_every_document():
    from src.workflows import formation_recovery_v1 as recovery

    documents = [{"snapshot_id": sid} for sid in ("native", "other")]
    rows = [dict.fromkeys(recovery.DOCUMENT_COLUMNS) | doc | {
        "document_storage_version": 1, "processing_storage_version": 1,
    } for doc in documents]
    section = {"version": 9, "documents": rows, "document_context_count": 0,
               "tables": {table: [] for table in recovery.TABLES + recovery.FACT_TABLES}}
    state = {"workflow_tables": {"documents": documents}, "formation_recovery": section}
    assert recovery.validate(state) == section

    for column in ("document_storage_version", "processing_storage_version"):
        for invalid in (0, None, 2, True, 1.0, "1"):
            rows[1][column] = invalid
            with pytest.raises(PublicationChainRecoveryError, match="storage_unsupported"):
                recovery.validate(state)
        rows[1][column] = 1

    del state["formation_recovery"]
    with pytest.raises(PublicationChainRecoveryError, match="missing_reexport_required"):
        recovery.validate(state)


def test_recovery_rejects_an_inline_document_before_export_or_upgrade():
    from unittest.mock import Mock
    from src.workflows import formation_recovery_v1 as recovery

    con = Mock()
    con.execute.return_value.fetchone.return_value = {"name": "workflow.formation_evidence_roots"}
    con.execute.return_value.fetchall.return_value = [
        {"snapshot_id": "old", "document_storage_version": 0, "processing_storage_version": 1}
    ]
    with pytest.raises(PublicationChainRecoveryError, match="storage_unsupported"):
        recovery.export(con)

    tables = {name: [] for name in recovery.TABLES + recovery.FACT_TABLES
              if not any(name in added for added in recovery.TABLES_ADDED.values())}
    section = {"version": 1, "documents": [{"snapshot_id": "old"}], "tables": tables}
    with pytest.raises(PublicationChainRecoveryError, match="storage_unsupported"):
        recovery.upgrade_legacy({"formation_recovery": section})
