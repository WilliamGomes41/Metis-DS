"""Aggregate evidence for B8 in disposable PostgreSQL databases.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.historical_document_inputs import seed_compact_history
import json

import psycopg
import pytest

from scripts.storage_inventory import inventory, summarize
from tests.postgres_support import database
from tests.test_review_formation_problems import received, execute


@pytest.mark.parametrize("layout", ["legacy", "v1"])
def test_new_writer_and_explicit_cutover(tmp_path, production_console, complete_postgres, monkeypatch, layout):
    from tests.historical_receipt_support import historical_receipt
    if layout == "legacy":
        historical_receipt(monkeypatch, tasks=True)
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", layout)
    console, sid, author, *_ = received(tmp_path, production_console, monkeypatch)
    execute(console, sid, author, "operational-inputs")
    store = console.workflow_document_store
    with psycopg.connect(complete_postgres.dsn) as con:
        before = inventory(con)
        if layout == "legacy":
            assert before["documents"]["0"]["1"] == 1
            assert before["blockers"] == ["outside_target"]
        else:
            assert before["documents"]["1"]["1"] == 1
            assert not before["blockers"]
        assert con.execute("SHOW transaction_read_only").fetchone() == ("on",)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            con.execute("DELETE FROM workflow.documents WHERE false")
        con.rollback()
        if layout == "legacy":
            seed_compact_history(store, sid)
        after = inventory(con)
        assert after["total"] == before["total"] == 1
        assert after["documents"]["1"]["1"] == 1
        assert not after["blockers"]
        assert sid not in json.dumps(after)


def test_mixed_history_counts_each_snapshot_once(postgres_template):
    with database(postgres_template[0]) as config, psycopg.connect(config.dsn) as con:
        con.execute("""
            CREATE SCHEMA workflow;
            CREATE TABLE workflow.documents(snapshot_id text, document_storage_version int,
                processing_storage_version int, envelope_payload jsonb);
            CREATE TABLE workflow.document_inputs(snapshot_id text);
            CREATE TABLE workflow.processing_attempts(attempt_id int, snapshot_id text, payload jsonb);
            CREATE TABLE workflow.processing_attempt_inputs(attempt_id int, snapshot_id text, payload jsonb);
            INSERT INTO workflow.documents VALUES
                ('old',0,NULL,'{"processing_attempts":[{"state":"running"},
                    {"state":"running","expires_at":"2000-01-01T00:00:00Z"}]}'),
                ('task',0,1,'{}'),('compact',1,1,'{}'),('zero',0,0,'{}'),
                ('odd',NULL,42,'{}'),('broken',1,1,'{}');
            INSERT INTO workflow.document_inputs VALUES ('compact');
            INSERT INTO workflow.processing_attempts VALUES
                (1,'task','{"state":"running"}'), (2,'task','{"state":"running"}'),
                (3,'compact','{"state":"done"}'), (4,'broken','{}');
            INSERT INTO workflow.processing_attempt_inputs VALUES (3,'compact','{"state":"running"}');
        """)
        con.commit()
        result = inventory(con)
        assert result["total"] == 6
        assert result["document_storage_version"] == {"NULL": 1, "0": 3, "1": 2, "other": 0}
        assert result["processing_storage_version"] == {"NULL": 1, "0": 1, "1": 3, "other": 1}
        assert result["documents"]["NULL"]["other"] == 1
        assert result["running_attempts"]["0"]["NULL"] == 1
        assert result["running_attempts"]["0"]["1"] == 2
        assert result["running_attempts"]["1"]["1"] == 1
        assert set(result["blockers"]) == {
            "incomplete_inputs", "unverified_combination", "active_attempts", "outside_target"}


@pytest.mark.parametrize("pair", [(1, None), (1, 0), (0, 0), (None, 1), (2, 1), (0, -1)])
def test_unverified_combinations_stop_retirement(pair):
    assert "unverified_combination" in summarize(1, [(*pair, 1, 0, 0, 0)])["blockers"]


def test_missing_or_inconsistent_population_blocks_retirement():
    assert summarize(0, [])["blockers"] == ["empty_inventory"]
    assert summarize(2, [(1, 1, 1, 0, 0, 0)])["blockers"] == ["count_mismatch"]


@pytest.mark.parametrize("native", [False, True])
def test_summary_attempt_selection(tmp_path, production_console, monkeypatch, native):
    from tests.historical_receipt_support import historical_receipt
    historical_receipt(monkeypatch, tasks=native)
    console, sid, actor, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store

    def summary():
        row = next(r for r in store.list_document_summaries() if r["snapshot_id"] == sid)
        return row["latest_processing_state"], row["latest_processing_expires_at"]

    assert summary() == (None, None)
    attempt, _ = console.reserve_source_selection(actor_id=actor,
        snapshot_id=sid, command_id="summary", expected_revision=console.objects_revision(sid))
    with psycopg.connect(store.config.dsn) as con:
        version = con.execute("SELECT processing_storage_version FROM workflow.documents "
                              "WHERE snapshot_id=%s", (sid,)).fetchone()[0]
    assert version == (1 if native else None)
    assert summary() == ("running", attempt["expires_at"])
    if not native:
        envelope = store.get_envelope(sid)
        envelope["processing_attempts"].insert(0, {"state": "failed", "attempt_id": "previous"})
        from tests.historical_receipt_support import seed_archive_fields
        seed_archive_fields(store, sid, processing_attempts=envelope["processing_attempts"])
        assert summary() == ("running", attempt["expires_at"])


def test_stored_processing_blocked_uses_summary_only():
    from src.operations_console_v1 import stored_processing_blocked

    # Only the overview projection is authoritative, even with stale embedded history.
    summary = {"processing_attempts": [{"state": "failed"}], "latest_processing_state": "running",
               "latest_processing_expires_at": "2099-01-01T00:00:00Z"}
    assert not stored_processing_blocked(summary)
    assert stored_processing_blocked({**summary, "latest_processing_expires_at": "2000-01-01T00:00:00Z"})
    assert stored_processing_blocked({"latest_processing_state": "interrupted"})
    assert stored_processing_blocked({"latest_processing_state": "failed"})
    assert stored_processing_blocked({"processing_blocker": "processing_dependency_failed"})
    assert not stored_processing_blocked({})


def test_cards_and_summary_reject_inconsistent_reviewers(tmp_path, production_console, monkeypatch):
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    console, sid, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    readers = (store.list_document_cards, store.list_document_summaries)
    for read in readers:
        assert read()[0]["named_reviewers"]
    with psycopg.connect(store.config.dsn) as con:
        assert con.execute("DELETE FROM workflow.document_reviewers WHERE snapshot_id=%s", (sid,)).rowcount == 1
    for read in readers:
        with pytest.raises(WorkflowDocumentStoreError, match="workflow_document_reviewers_authority_mismatch"):
            read()


def receive_other(console, actor, reviewer):
    console.receive_source(
        actor_id=actor, filename='other.html', content_type='text/html', ingest_kind='new',
        data=b'<html><body><p>Another document outside the requested page.</p></body></html>',
        title='Other', version='1', date='2026-10-25', live_url='', class_='richtlijn',
        family='fixture', named_reviewers=[reviewer],
    )


@pytest.mark.parametrize("layout", ["inline", "tasks", "compact"])
def test_read_projections_share_one_envelope(tmp_path, production_console, monkeypatch, layout):
    from tests.historical_receipt_support import historical_receipt
    if layout != "compact":
        historical_receipt(monkeypatch, tasks=layout == "tasks")
    console, sid, actor, reviewer, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    if layout != "compact":
        historical_receipt(monkeypatch, tasks=layout == "tasks")
    receive_other(console, actor, reviewer)
    first, outside = store.list_document_summaries()
    other = store.get_envelope(outside["snapshot_id"])
    store.write_bundle(envelope=dict(other, title="Unreadable", named_reviewers=[], publication_eligibility="blocked_pending_review"))
    sid = first["snapshot_id"]
    attempt, _ = console.reserve_source_selection(
        actor_id=actor, snapshot_id=sid, command_id="measure-reads",
        expected_revision=console.objects_revision(sid),
    )
    # Count evaluations of the real function in this test's disposable database.
    with psycopg.connect(store.config.dsn, autocommit=True) as con:
        versions = con.execute(
            "SELECT document_storage_version, processing_storage_version FROM workflow.documents WHERE snapshot_id=%s",
            (sid,),
        ).fetchone()
        assert versions == {"inline": (0, None), "tasks": (0, 1), "compact": (1, 1)}[layout]
        con.execute("""
            CREATE SEQUENCE workflow.envelope_reads MINVALUE 0 START 0;
            ALTER FUNCTION workflow.current_document_envelope(workflow.documents) RENAME TO measured_envelope;
            CREATE FUNCTION workflow.current_document_envelope(d workflow.documents)
            RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
            BEGIN
                IF d.title = 'Unreadable' THEN
                    RAISE EXCEPTION 'document_inputs_required';
                END IF;
                PERFORM nextval('workflow.envelope_reads');
                RETURN workflow.measured_envelope(d);
            END $$;
        """)

        def count():
            return con.execute("SELECT last_value FROM workflow.envelope_reads").fetchone()[0]

        con.execute("SELECT nextval('workflow.envelope_reads')")
        card = store.list_document_cards([sid])[0]
        cards = count()
        summary = store.list_document_summaries(limit=1)[0]
        summaries = count() - cards
        status = store.document_processing_inputs([sid])[sid]
        statuses = count() - cards - summaries
        monkeypatch.setattr(console, 'review_card_read_mode', 'legacy', raising=False)
        assert console.review_workboard_summaries(reviewer) == {}
        assert count() == cards + summaries + statuses
        with pytest.raises(psycopg.errors.RaiseException, match="document_inputs_required"):
            con.execute("SELECT workflow.current_document_envelope(d) FROM workflow.documents d WHERE snapshot_id=%s",
                        (outside["snapshot_id"],))
    assert card["named_reviewers"] == summary["named_reviewers"] == status["named_reviewers"] == [reviewer]
    assert summary["latest_processing_state"] == "running"
    assert summary["latest_processing_expires_at"] == attempt["expires_at"]
    assert (cards, summaries, statuses) == (1, 1, 1)
    if layout == "inline":
        assert status["processing_attempts"] is None
    else:
        latest = status["processing_attempts"][-1]
        assert latest["state"] == "running" and latest["attempt_id"] == attempt["attempt_id"]
        assert "diagnostic" not in latest


def test_bundle_rejects_implicit_attempt_migration(tmp_path, production_console, monkeypatch):
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
    from tests.historical_receipt_support import historical_receipt, cutover_attempts

    historical_receipt(monkeypatch, tasks=False)
    console, sid, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    original = store.get_envelope(sid)
    with pytest.raises(WorkflowDocumentStoreError, match="processing_storage_compatible_writer_required"):
        store.write_bundle(envelope=dict(original, processing_storage="task-v1"))
    assert store.get_envelope(sid) == original
    cutover_attempts(console, sid)
    assert store.document_processing_inputs([sid])[sid]["processing_attempts"] == []
    with pytest.raises(WorkflowDocumentStoreError, match="processing_storage_compatible_writer_required"):
        store.write_bundle(envelope=original)
    assert store.get_envelope(sid)["processing_storage"] == "task-v1"


@pytest.mark.parametrize("running", [False, True])
def test_overview_keeps_both_documents_but_only_task_storage_can_retry(tmp_path, production_console, monkeypatch, running):
    from datetime import datetime, timedelta
    from tests.production_support import restart_production
    from src.console_read_operations_v1 import DocumentOverviewInputs
    from tests.historical_receipt_support import historical_receipt

    historical_receipt(monkeypatch, tasks=False)
    console, sid, actor, reviewer, *_ = received(tmp_path, production_console, monkeypatch)
    if running:
        attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
            command_id="history", expected_revision=console.objects_revision(sid))
    receive_other(console, actor, reviewer)
    console = restart_production(console)
    page = DocumentOverviewInputs(console.workflow_document_store.list_document_summaries(), console)
    page.select([row["snapshot_id"] for row in page.documents])
    assert not page.metadata_partial and not page.missing_snapshots
    assert len(page.processing) == 2
    for row in page.documents:
        status, _ = page.status_and_diagnostics(row)
        assert status["retry_allowed"] is (row["snapshot_id"] != sid)
        if running and row["snapshot_id"] == sid:
            assert status["state"] == "running"
            future = datetime.fromisoformat(attempt["expires_at"]) + timedelta(seconds=1)
            monkeypatch.setattr("src.vorming.processing_retry_v1.now", lambda: future)
            expired, _ = page.status_and_diagnostics(row)
            assert expired["state"] == "expired" and not expired["retry_allowed"]


@pytest.mark.parametrize("operation", ["source", "build"])
def test_annotation_command_requires_explicit_cutover(tmp_path, production_console, monkeypatch, operation):
    from src.console_error import ConsoleError
    from src.vorming import human_annotation_build_v1 as build, human_annotation_source_v1 as source
    from tests.historical_receipt_support import historical_receipt, cutover_attempts
    from tests.test_annotation_source_background_postgres import received as annotation_receipt
    from tests.test_human_annotation_build_postgres import saved_source, closing

    historical_receipt(monkeypatch, tasks=False)
    if operation == "source":
        console, account, _, sid = annotation_receipt(production_console, tmp_path)
        actor = account["account_id"]
        command = dict(snapshot_id=sid, command_id="annotation-source", expected_revision=console.objects_revision(sid))
        issue = source.reserve
    else:
        console, actor, sid, _ = saved_source(production_console, tmp_path)
        command = closing(build.overview(console, actor_id=actor, snapshot_id=sid))
        issue = build.finalize

    store = console.workflow_document_store
    original = store.get_envelope(sid)
    with pytest.raises(ConsoleError, match="processing_storage_compatible_writer_required"):
        issue(console, actor_id=actor, **command)
    assert store.get_envelope(sid) == original
    with store._connect() as con:
        for table in ("processing_attempts", "annotation_seals", "annotation_build_commands"):
            assert not con.execute(f"SELECT 1 FROM workflow.{table} WHERE snapshot_id=%s", (sid,)).fetchone()
    cutover_attempts(console, sid)
    issue(console, actor_id=actor, **command)
    attempt, = store.get_envelope(sid)["processing_attempts"]
    assert attempt["command_id"] == command["command_id"]


def test_archived_attempts_are_read_only(tmp_path, production_console, monkeypatch):
    from tests.historical_receipt_support import historical_receipt
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    historical_receipt(monkeypatch, tasks=False)
    console, sid, actor, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    original = store.get_envelope(sid)
    with pytest.raises(WorkflowDocumentStoreError, match="processing_storage_compatible_writer_required"):
        store.write_bundle(envelope=dict(original, processing_attempts=[{"state": "running"}]))
    assert store.get_envelope(sid) == original
    console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id="archive",
                                     expected_revision=console.objects_revision(sid))
    before = store.get_envelope(sid)
    assert before["processing_attempts"]
    with pytest.raises(WorkflowDocumentStoreError, match="processing_storage_compatible_writer_required"):
        store.write_bundle(envelope=dict(before, title="Rejected", processing_attempts=[]))
    assert store.get_envelope(sid) == before
    metadata = dict(before, title="Renamed")
    del metadata["processing_attempts"]
    store.write_bundle(envelope=metadata)
    assert store.get_envelope(sid) == dict(before, title="Renamed")


def test_registration_cannot_create_inline_receipt(tmp_path, production_console, monkeypatch):
    from src.ingest import document_registration_v1
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    def reject(console, envelope):
        store = console.workflow_document_store
        sid = envelope["snapshot_id"]
        with pytest.raises(WorkflowDocumentStoreError, match="document_inputs_admission_required"):
            store.write_bundle(envelope=envelope)
        assert store.get_envelope(sid) is None
        with pytest.raises(WorkflowDocumentStoreError, match="processing_storage_compatible_writer_required"):
            store.write_bundle(envelope=dict(envelope, processing_storage=None), document_storage_admission=True)
        assert store.get_envelope(sid) is None
        return create(console, envelope)

    create = document_registration_v1.create_registration
    monkeypatch.setattr(document_registration_v1, "create_registration", reject)
    console, sid, *_ = received(tmp_path, production_console, monkeypatch)
    assert console._envelope(sid)["_document_inputs"]["layout"] == 1


def test_archived_status_does_not_read_inline_attempts(tmp_path, production_console, monkeypatch):
    from tests.historical_receipt_support import historical_receipt, seed_archive_fields
    historical_receipt(monkeypatch, tasks=False)
    console, sid, _, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    seed_archive_fields(store, sid, processing_attempts=[
        {"state": "running", "expires_at": "2026-10-25T10:00:00Z"},
        {"state": "failed", "expires_at": "2026-10-26T10:00:00Z"},
    ])
    expected, = store.list_document_cards([sid])
    assert "processing_blocker" not in expected
    # Keep the trigger-built summary, hide archived history from metadata reads.
    with store._connect() as con:
        con.execute("""
            ALTER FUNCTION workflow.current_document_envelope(workflow.documents) RENAME TO complete_document;
            CREATE FUNCTION workflow.current_document_envelope(d workflow.documents)
            RETURNS jsonb LANGUAGE SQL STABLE AS $$
                SELECT workflow.complete_document(d) - 'processing_attempts'
            $$;
        """)
    summary, = store.list_document_summaries(limit=1)
    assert summary["latest_processing_state"] == "failed"
    assert summary["latest_processing_expires_at"] == "2026-10-26T10:00:00Z"
    assert store.list_document_cards([sid]) == [expected]


def test_missing_archive_summary_cannot_hide_work(tmp_path, production_console, monkeypatch):
    from tests.historical_receipt_support import historical_receipt
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    historical_receipt(monkeypatch, tasks=False)
    console, sid, actor, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id="archive",
                                     expected_revision=console.objects_revision(sid))
    with store._connect() as con:
        con.execute("ALTER TABLE workflow.documents DISABLE TRIGGER refresh_source_selection_summary")
        con.execute("UPDATE workflow.documents SET source_selection_summary=NULL WHERE snapshot_id=%s", (sid,))
        con.execute("SET CONSTRAINTS ALL IMMEDIATE")
        con.execute("ALTER TABLE workflow.documents ENABLE TRIGGER refresh_source_selection_summary")
    for read in (store.list_document_cards, store.list_document_summaries):
        with pytest.raises(WorkflowDocumentStoreError, match="workflow_source_summary_backfill_required"):
            read()
