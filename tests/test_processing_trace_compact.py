"""HTTP evidence for separately stored processing attempts.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from fastapi.testclient import TestClient

from src.vorming import processing_trace_v1, source_selection_ui_v1
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.operational_document_inputs_v1 import OperationalDocumentInputs
from src.vorming.source_processing_dispatch_v1 import SourceProcessingDispatcher
from tests.decision_graph_native_support import receive_tree, reserve_tree_source
from tests.production_support import restart_production
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_availability_repair import accounts, bind, login, provider

TRACE = '/inzicht/document/verwerkingsspoor'


def compact_document(production_console, monkeypatch):
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', 'v1')
    monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    monkeypatch.setattr(SourceProcessingDispatcher, 'notify', lambda *args: False)
    console = production_console(processing_binder=bind_fixture_selections)
    actor, reviewer = accounts(console)
    bind(console, provider)
    sid = receive_tree(console, actor, reviewer, 'trace')
    attempt = reserve_tree_source(console, actor, sid, 'private-command')
    assert '_document_inputs' in console._envelope(sid)
    return restart_production(console), sid, attempt['attempt_id']


def test_compact_trace_after_restart(production_console, production_app, monkeypatch):
    console, sid, attempt_id = compact_document(production_console, monkeypatch)
    monkeypatch.setattr(source_selection_ui_v1, 'MAX_CHECKPOINTS', 1)
    monkeypatch.setattr(processing_trace_v1, 'MAX_CHECKPOINTS', 1)
    with console.workflow_document_store._connect() as con:
        first = {'task_id': 'a' * 64, 'phase': 'initial', 'index': 1, 'status': 'completed'}
        second = {'task_id': 'b' * 64, 'phase': 'initial', 'index': 2, 'status': 'not_started'}
        FormationTaskStore.checkpoint(con, attempt_id, 'model_request', {'formation_timings': [first]})
        FormationTaskStore.checkpoint(con, attempt_id, 'model_response', {
            'formation_timings': [{**first, 'checkpoint_after_seconds': 0.25}], 'text': 'private-page'})
        FormationTaskStore.checkpoint(con, attempt_id, 'formation_accounted', {'formation_timings': [second]})
    before = console._processing_history_envelope(sid)
    stored = before['processing_attempts'][0]['diagnostic'].get('checkpoints', [])

    def forbidden(*args, **kwargs):
        raise AssertionError('trace must not reconstruct the processing history')

    with TestClient(production_app(console), base_url='https://testserver') as client:
        login(client)
        with monkeypatch.context() as patch:
            patch.setattr(console.workflow_document_store, 'processing_history_input', forbidden)
            response = client.get(TRACE, params={'document': sid, 'attempt': attempt_id})
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        trace = response.json()
        assert trace['selection'] == {'status': 'selected', 'attempt_id': attempt_id}
        assert [row['attempt_id'] for row in trace['attempts']] == [attempt_id]
        assert trace['attempts'][0]['dispatch_state'] == 'pending'
        assert [event['phase'] for event in trace['attempts'][0]['checkpoints']] == ['formation_accounted']
        assert trace['attempts'][0]['omitted_checkpoints'] == 2 + len(stored)
        timings = trace['attempts'][0]['formation_timings']
        assert [(row['index'], row['status']) for row in timings] == [(1, 'completed'), (2, 'not_started')]
        assert timings[0]['checkpoint_after_seconds'] == 0.25
        assert 'private-command' not in response.text
        assert 'private-page' not in response.text
    assert console._processing_history_envelope(sid) == before


def test_compact_trace_rechecks_assignment(production_console, production_app, monkeypatch):
    console, sid, attempt_id = compact_document(production_console, monkeypatch)
    store = console.workflow_document_store
    read = store.processing_trace_input
    with TestClient(production_app(console), base_url='https://testserver') as client:
        login(client, 'reviewer')
        assert client.get(TRACE, params={'document': sid}).status_code == 200

        def revoke_during_read(*args, **kwargs):
            result = read(*args, **kwargs)
            current = store.get_envelope(sid)
            monkeypatch.setattr(store, 'get_envelope', lambda snapshot_id: {**current, 'named_reviewers': []})
            return result

        monkeypatch.setattr(store, 'processing_trace_input', revoke_during_read)
        denied = client.get(TRACE, params={'document': sid})
        assert denied.status_code in {400, 403}
        assert 'reviewer_not_named_on_snapshot' in denied.text
        assert attempt_id not in denied.text


def test_semantic_trace_skips_proposal(tmp_path, production_console, monkeypatch):
    from tests.test_recoverable_formation_v1 import system

    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', 'v1')
    monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, sid, *_ = system(tmp_path, production_console=production_console)
    header = console._envelope(sid)
    assert header['_document_inputs']['formation_variant'] == 'semantic'
    assessment = OperationalDocumentInputs.formation_input(console.workflow_document_store, header)
    assert 'proposal' in assessment['semantic_replay']
    read = FormationTaskStore.read_archive_inputs

    def metadata_only(store, reference, **options):
        assert set(options['roles']) == {'identity', 'meta', 'provider'}
        return read(store, reference, **options)

    monkeypatch.setattr(FormationTaskStore, 'read_archive_inputs', metadata_only)
    data = console.workflow_document_store.processing_trace_input(header, attempts=64, checkpoints=128)
    artifacts = processing_trace_v1.processing_trace(data)['artifacts']
    assert artifacts['formation_incomplete'] is True
    assert artifacts['semantic_validation'] == 'passed'
    assert artifacts['semantic_identity_hash']
    assert 'proposal' not in data['semantic_replay']
