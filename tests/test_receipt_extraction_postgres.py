"""Resume a failed compact upload from its verified extraction.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang beschikbaarheid kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming.source_extraction_record_v1 import extraction_record
from src.workflows.formation_task_store_v1 import FormationTaskStore
from tests.test_availability_repair import accounts, bind, login, provider, state, upload
from tests.test_review_formation_problems import execute


@pytest.mark.parametrize("checkpoint", ["retained", "missing", "different"])
def test_retry_after_provider_failure(tmp_path, production_console, production_app, monkeypatch, checkpoint):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "v1")
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
    first = state(tmp_path, production_console=production_console)
    author, reviewer = accounts(first)

    def unavailable(*args):
        raise ConsoleError("pre_review_llm_connection_failed")

    bind(first, unavailable)
    with TestClient(production_app(first), base_url="https://testserver") as client:
        login(client)
        assert upload(client, reviewer).status_code == 303
    card, = first.list_document_cards()
    sid = card["snapshot_id"]
    with pytest.raises(ConsoleError, match="pre_review_llm_connection_failed"):
        execute(first, sid, author, "first")
    assert not first.snapshot_objects(sid)
    assert first._envelope(sid)["_document_inputs"]["layout"] == 1
    failed, = first._processing_history_envelope(sid)["processing_attempts"]
    reference = failed["diagnostic"]["staged_extraction_hash"]
    assert failed["kind"] == "ingest" and failed["state"] == "failed"
    if checkpoint != "retained":
        with first.workflow_document_store._connect() as con:
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            replacement = "0" * 64
            if checkpoint == "different":
                store = FormationTaskStore(first.workflow_document_store)
                original = store.retained_extraction(first._envelope(sid), reference)
                other = extraction_record(original["source"], [], original["extractor_contract"])
                replacement = other["record_hash"]
                assert replacement != reference
                store._immutable(con, "prepared_extraction_versions", "record_hash", replacement,
                                 ["snapshot_id"], [sid], other)
            con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,"
                        "'{diagnostic,staged_extraction_hash}',to_jsonb(%s::text)) WHERE attempt_id=%s",
                        (replacement, failed["attempt_id"]))

    restarted = state(tmp_path, production_console=production_console)
    calls = []
    reads = []
    query = psycopg.Connection.execute

    def trace(connection, sql, *args, **kwargs):
        if not calls and isinstance(sql, str):
            statement = " ".join(sql.lower().split())
            if statement.startswith("select") and "workflow.prepared_extraction_versions" in statement:
                reads.append(statement)
        return query(connection, sql, *args, **kwargs)

    monkeypatch.setattr(psycopg.Connection, "execute", trace)

    def observe(*args):
        calls.append(True)
        return provider(*args)

    def forbidden(*args, **kwargs):
        pytest.fail("A retained extraction must not be repeated")

    bind(restarted, observe)
    monkeypatch.setattr(restarted, "_extract", forbidden)
    if checkpoint != "retained":
        with pytest.raises(ConsoleError, match="formation_extraction_required"):
            execute(restarted, sid, author, "second")
        assert not calls and not restarted.snapshot_objects(sid)
        return

    second = execute(restarted, sid, author, "second")
    assert second["kind"] == "resume" and second["retry_of"] == failed["attempt_id"]
    assert second["diagnostic"]["staged_extraction_hash"] == reference
    assert second["diagnostic"]["validator_input_ref"] == failed["diagnostic"]["validator_input_ref"]
    assert calls and restarted.snapshot_objects(sid)
    assert len(reads) == 1, reads
    history = restarted._processing_history_envelope(sid)
    assert [a["state"] for a in history["processing_attempts"]] == ["failed", "succeeded"]
    assert history["prepared_source_extraction"]["record_hash"] == reference
