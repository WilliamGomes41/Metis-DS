"""Aggregate evidence for B8 in disposable PostgreSQL databases.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json

import psycopg
import pytest

from scripts.storage_inventory import inventory, summarize
from tests.postgres_support import database
from tests.test_review_formation_problems import received, execute


@pytest.mark.parametrize("layout", ["v1"])
def test_new_writer_and_explicit_cutover(tmp_path, production_console, complete_postgres, monkeypatch, layout):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", layout)
    console, sid, author, *_ = received(tmp_path, production_console, monkeypatch)
    execute(console, sid, author, "operational-inputs")
    with psycopg.connect(complete_postgres.dsn) as con:
        before = inventory(con)
        assert before["documents"]["1"]["1"] == 1
        assert not before["blockers"]
        assert con.execute("SHOW transaction_read_only").fetchone() == ("on",)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            con.execute("DELETE FROM workflow.documents WHERE false")
        con.rollback()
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
                processing_storage_version int);
            CREATE TABLE workflow.document_inputs(snapshot_id text);
            CREATE TABLE workflow.processing_attempts(attempt_id int, snapshot_id text, record_version int);
            CREATE TABLE workflow.processing_attempt_inputs(
                attempt_id int, snapshot_id text, record_version int, state text, payload jsonb);
            INSERT INTO workflow.documents VALUES
                ('old',0,NULL),('task',0,1),('compact',1,1),('zero',0,0),('odd',NULL,42),('broken',1,1);
            INSERT INTO workflow.document_inputs VALUES ('compact');
            INSERT INTO workflow.processing_attempts VALUES
                (1,'task',1), (2,'compact',1), (3,'compact',2), (4,'broken',1);
            INSERT INTO workflow.processing_attempt_inputs VALUES
                (1,'task',1,'running','{"state":"running"}'),
                (2,'compact',1,'running','{"state":"running","expires_at":"2000-01-01T00:00:00Z"}'),
                (3,'compact',2,'running','{"state":"running"}'), (4,'broken',0,'running','{"state":"running"}');
        """)
        con.commit()
        result = inventory(con)
        assert result["total"] == 6
        assert result["document_storage_version"] == {"NULL": 1, "0": 3, "1": 2, "other": 0}
        assert result["processing_storage_version"] == {"NULL": 1, "0": 1, "1": 3, "other": 1}
        assert result["documents"]["NULL"]["other"] == 1
        assert result["running_attempts"]["0"]["NULL"] is None
        assert result["running_attempts"]["0"]["1"] is None
        assert result["running_attempts"]["1"]["1"] == 1
        assert set(result["blockers"]) == {
            "incomplete_inputs", "unverified_combination", "active_attempts", "outside_target"}


@pytest.mark.parametrize("pair", [(1, None), (1, 0), (0, 0), (None, 1), (2, 1), (0, -1)])
def test_unverified_combinations_stop_retirement(pair):
    assert "unverified_combination" in summarize(1, [(*pair, 1, 0, 0, 0)])["blockers"]


def test_missing_or_inconsistent_population_blocks_retirement():
    assert summarize(0, [])["blockers"] == ["empty_inventory"]
    assert summarize(2, [(1, 1, 1, 0, 0, 0)])["blockers"] == ["count_mismatch"]


def test_summary_attempt_selection(tmp_path, production_console, monkeypatch):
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
    assert version == 1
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


@pytest.mark.parametrize("storage_pair", [pytest.param((1, "task-v1"), id="compact")])
def test_read_projections_share_one_envelope(tmp_path, production_console, monkeypatch, storage_pair):
    console, sid, actor, reviewer, *_ = received(tmp_path, production_console, monkeypatch)
    header = console.workflow_document_store.get_envelope(sid)
    assert (header["_document_inputs"]["layout"], header["processing_storage"]) == storage_pair
    store = console.workflow_document_store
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
        assert versions == (1, 1)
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
    latest = status["processing_attempts"][-1]
    assert latest["state"] == "running" and latest["attempt_id"] == attempt["attempt_id"]
    assert "diagnostic" not in latest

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


@pytest.mark.parametrize("versions", [(0, None), (0, 1), (1, None), (1, 0), (None, 1)])
def test_envelope_refuses_non_native_layout(complete_postgres, versions):
    with psycopg.connect(complete_postgres.dsn) as con:
        with pytest.raises(psycopg.errors.RaiseException, match="document_inputs_incompatible_layout"):
            con.execute("""SELECT workflow.current_document_envelope(jsonb_populate_record(
                NULL::workflow.documents, jsonb_build_object('document_storage_version',%s::int,
                'processing_storage_version',%s::int,'envelope_payload','{}'::jsonb)))""", versions)


@pytest.mark.parametrize("processing,reason", [
    pytest.param(None, "processing_storage_compatible_writer_required", id="inline"),
    pytest.param("task-v1", "document_inputs_admission_required", id="tasks"),
])
def test_unadmitted_archive_writer_cannot_seed_document(
        tmp_path, production_console, monkeypatch, processing, reason):
    """Replay the former writer input before it attached the source to a version-zero row."""
    from src.ingest import document_registration_v1
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    register = document_registration_v1.create_registration
    rejected = []

    def attempt(console, envelope):
        store = console.workflow_document_store
        archived = dict(envelope)
        sid = archived["snapshot_id"]
        archived.pop("received_source")
        if processing is None:
            archived.pop("processing_storage")
        else:
            assert archived["processing_storage"] == processing
        with pytest.raises(WorkflowDocumentStoreError, match=reason):
            store.write_bundle(envelope=archived, objects=[], expected_revision="")
        with store._connect() as con:
            assert con.execute("SELECT 1 FROM workflow.documents WHERE snapshot_id=%s", (sid,)).fetchone() is None
        rejected.append(sid)
        return register(console, envelope)

    monkeypatch.setattr(document_registration_v1, "create_registration", attempt)
    console, sid, *_ = received(tmp_path, production_console, monkeypatch)
    assert rejected == [sid]
    header = console.workflow_document_store.get_envelope(sid)
    assert header["_document_inputs"]["layout"] == 1 and header["processing_storage"] == "task-v1"


def test_installed_triggers_use_only_operational_inputs(complete_postgres):
    from pathlib import Path

    migration = Path(__file__).resolve().parents[1] / "db/migrations/052_operational_document_triggers.sql"
    with psycopg.connect(complete_postgres.dsn) as con:
        def check_installed():
            functions = dict(con.execute("""
                SELECT DISTINCT p.proname, p.prosrc FROM pg_trigger t
                JOIN pg_proc p ON p.oid=t.tgfoid
                WHERE p.pronamespace='workflow'::regnamespace AND t.tgenabled <> 'D'
            """).fetchall())
            assert {"guard_processing_storage", "guard_active_formation_evidence",
                    "guard_annotated_document", "refresh_review_read_envelope",
                    "refresh_review_card_envelope", "refresh_source_selection_summary"} <= functions.keys()
            assert not [name for name, body in functions.items() if "envelope_payload" in body.lower()]

        check_installed()
        con.execute(migration.read_text(encoding="utf-8"))
        check_installed()


def test_legacy_insert_is_rejected(tmp_path, production_console, complete_postgres, monkeypatch):
    _, sid, *_ = received(tmp_path, production_console, monkeypatch)
    with psycopg.connect(complete_postgres.dsn) as con:
        for layout, tasks, payload, reason in (
            (0, 1, "{}", "document_inputs_incompatible_layout"),
            (1, None, None, "processing_storage_compatible_writer_required"),
            (1, 1, "{}", "document_inputs_compatible_writer_required"),
        ):
            with pytest.raises(psycopg.errors.RaiseException, match=reason):
                con.execute("""INSERT INTO workflow.documents SELECT (jsonb_populate_record(
                    NULL::workflow.documents, to_jsonb(d) || jsonb_build_object(
                        'snapshot_id','obsolete-copy','document_storage_version',%s::int,
                        'logical_document_id',NULL,'working_revision_id',NULL,'working_revision_number',NULL,
                        'processing_storage_version',%s::int,'envelope_payload',%s::jsonb))).*
                    FROM workflow.documents d WHERE snapshot_id=%s""", (layout, tasks, payload, sid))
            con.rollback()
            assert con.execute("SELECT snapshot_id FROM workflow.documents").fetchall() == [(sid,)]


def test_checkpoint_measurement_requires_current_inputs(tmp_path, production_console, monkeypatch):
    from scripts.measure_recorded_checkpoints import verify_checkpoint_storage

    console, sid, actor, *_ = received(tmp_path, production_console, monkeypatch)
    attempt, _ = console.reserve_source_selection(
        actor_id=actor, snapshot_id=sid, command_id="measure", expected_revision=console.objects_revision(sid))
    store = console.workflow_document_store
    verify_checkpoint_storage(store, sid, [attempt])
    with store._connect() as con:
        # Simulate incomplete input after an out-of-band restore in this disposable database.
        con.execute("ALTER TABLE workflow.processing_attempt_inputs DISABLE TRIGGER USER")
        con.execute("DELETE FROM workflow.processing_attempt_inputs WHERE snapshot_id=%s", (sid,))
        con.execute("ALTER TABLE workflow.processing_attempt_inputs ENABLE TRIGGER USER")
    with pytest.raises(ValueError, match="incomplete_processing_inputs"):
        verify_checkpoint_storage(store, sid, [attempt])
