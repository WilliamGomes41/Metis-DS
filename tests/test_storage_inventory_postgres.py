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
            store.activate_operational_inputs(store.prepare_operational_inputs(sid))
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
        store.write_bundle(envelope=envelope)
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


@pytest.mark.parametrize("layout", ["inline", "tasks", "compact"])
def test_read_projections_share_one_envelope(tmp_path, production_console, monkeypatch, layout):
    from tests.historical_receipt_support import historical_receipt
    if layout != "compact":
        historical_receipt(monkeypatch, tasks=layout == "tasks")
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "v1" if layout == "compact" else "legacy")
    console, sid, actor, reviewer, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    if layout != "compact":
        historical_receipt(monkeypatch, tasks=layout == "tasks")
    console.receive_source(
        actor_id=actor, filename='other.html', content_type='text/html', ingest_kind='new',
        data=b'<html><body><p>Another document outside the requested page.</p></body></html>',
        title='Other', version='1', date='2026-10-25', live_url='', class_='richtlijn',
        family='fixture', named_reviewers=[reviewer],
    )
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
    assert summary["latest_processing_state"] == status["processing_attempts"][-1]["state"] == "running"
    assert summary["latest_processing_expires_at"] == attempt["expires_at"]
    assert status["processing_attempts"][-1]["attempt_id"] == attempt["attempt_id"]
    assert "diagnostic" not in status["processing_attempts"][-1]
    assert (cards, summaries, statuses) == (1, 1, 1)
