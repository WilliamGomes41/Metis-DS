"""One receipt writer for web, direct and repeated commands.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from importlib.util import find_spec
import os

from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from tests.test_availability_repair import accounts, bind, login, state, upload
from tests.test_bounded_processing_lifecycle import command

SETTINGS = ("METIS_DOCUMENT_INPUT_STORAGE", "METIS_FORMATION_TASK_STORAGE")


def assert_single_receipt(console, attempts):
    with console.workflow_document_store._connect() as con:
        row, = con.execute("""
            SELECT document_storage_version, processing_storage_version,
                (SELECT count(*) FROM workflow.document_inputs i WHERE i.snapshot_id=d.snapshot_id) AS inputs,
                (SELECT count(*) FROM workflow.processing_attempts a WHERE a.snapshot_id=d.snapshot_id) AS attempts
            FROM workflow.documents d
        """).fetchall()
    assert row == dict(document_storage_version=1, processing_storage_version=1, inputs=1, attempts=attempts)


def test_web_receipt_without_settings(tmp_path, production_console, production_app, monkeypatch):
    for setting in SETTINGS:
        monkeypatch.delenv(setting, raising=False)
    console = state(tmp_path, production_console=production_console)
    _, reviewer = accounts(console)
    with TestClient(production_app(console), base_url="https://testserver") as client:
        login(client)
        first = upload(client, reviewer)
        assert first.status_code == 303
        assert_single_receipt(console, 0)
        assert upload(client, reviewer).headers["location"] == first.headers["location"]
        assert_single_receipt(console, 0)


def test_direct_ingest_ignores_retired_settings(tmp_path, production_console, monkeypatch):
    for setting in SETTINGS:
        monkeypatch.setenv(setting, "legacy")
    console = state(tmp_path, production_console=production_console)
    author, reviewer = accounts(console)
    from tests.semantic_fixture_support import bind_fixture_selections
    bind_fixture_selections(console)
    from src.ingest import document_intake_v1 as intake, document_registration_v1 as registration
    from unittest.mock import Mock
    validate = Mock(wraps=intake._prepare_upload)
    register = Mock(wraps=registration.register_source)
    write = Mock(wraps=registration._register_receipt)
    monkeypatch.setattr(intake, "_prepare_upload", validate)
    monkeypatch.setattr(intake, "register_source", register)
    monkeypatch.setattr(registration, "_register_receipt", write)
    request = command(author, reviewer)
    sid = console.ingest(**request)["snapshot_id"]
    assert console.snapshot_objects(sid)
    assert_single_receipt(console, 1)
    restarted = state(tmp_path, production_console=production_console)
    assert restarted.ingest(**request)["snapshot_id"] == sid
    assert_single_receipt(restarted, 1)
    assert validate.call_count == register.call_count == 2
    write.assert_called_once()


def test_retired_writers_stay_out_of_runtime(tmp_path, production_console, monkeypatch):
    from tests.semantic_fixture_support import bind_fixture_selections

    assert find_spec("src.ingest.initial_formation_v1") is None
    reads = []
    lookup = type(os.environ).__getitem__

    def observe(environ, key):
        if key in SETTINGS:
            reads.append(key)
        return lookup(environ, key)

    monkeypatch.setattr(type(os.environ), "__getitem__", observe)
    console = state(tmp_path, production_console=production_console)
    author, reviewer = accounts(console)
    bind_fixture_selections(console)
    console.ingest(**command(author, reviewer))
    assert_single_receipt(console, 1)
    assert not reads


def test_reviewer_cannot_reserve_direct_ingest(tmp_path, production_console):
    import pytest
    from src.console_error import ConsoleError
    from src.vorming.source_selection_v1 import reserve_selection

    console = state(tmp_path, production_console=production_console)
    author, reviewer = accounts(console)
    sid = console.receive_source(**command(author, reviewer))["snapshot_id"]
    with pytest.raises(ConsoleError) as denied:
        reserve_selection(console, actor_id=reviewer, snapshot_id=sid,
                          command_id="ingest-" + sid, expected_revision=console.objects_revision(sid))
    assert denied.value.code == "researcher_role_required"
    assert_single_receipt(console, 0)


def test_repeated_direct_ingest_reports_stored_failure_without_new_attempt(tmp_path, production_console):
    console = state(tmp_path, production_console=production_console)
    request = command(*accounts(console))
    calls = []

    def fail(*args):
        calls.append(True)
        raise ConsoleError('pre_review_llm_connection_failed')

    bind(console, fail)
    first = console.ingest(**request)
    assert calls
    initial_calls = len(calls)
    restarted = state(tmp_path, production_console=production_console)
    bind(restarted, fail)
    before = restarted._processing_history_envelope(first['snapshot_id'])
    repeated = restarted.ingest(**request)
    assert repeated['snapshot_id'] == first['snapshot_id']
    assert repeated['processing_blocker'] == first['processing_blocker'] == 'pre_review_llm_connection_failed'
    assert restarted._processing_history_envelope(first['snapshot_id']) == before
    assert_single_receipt(restarted, 1)
    assert len(calls) == initial_calls
