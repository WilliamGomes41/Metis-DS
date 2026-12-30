"""#616 durable request-to-attempt evidence, never another workflow authority.

# release-control-evidence: scope/belofte opslag concurrent stale interrupt retry version-compat recovery
# release-control-evidence: toegang beschikbaarheid kwaliteit metrics slop releasebewijs
"""
from tests.decision_graph_native_support import receive_tree
from tests.semantic_fixture_support import bind_fixture_selections
from copy import deepcopy
from hashlib import sha256
import json

import pytest
from fastapi.testclient import TestClient

from src.vorming.source_processing_dispatch_v1 import SourceProcessingDispatcher
from tests.test_source_dispatch_hardening import console, receive
from tests.test_availability_repair import accounts, bind, provider, login
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401


def test_http_origin_survives_restart_duplicate_and_read_only_export(console, tmp_path, monkeypatch, *, production_app):
    actor, reviewer = accounts(console)
    bind(console, provider)
    # The HTTP command that starts background work is preparing the source for annotation.
    sid = receive_tree(console, actor, reviewer, 'trace')
    other_sid = receive(console, actor, reviewer, 'trace-other')
    monkeypatch.setattr(SourceProcessingDispatcher, 'notify', lambda *args: False)
    app = production_app(console)
    with TestClient(app, base_url='https://testserver') as client:
        login(client)
        data = {'document': sid, 'command_id': 'private-command',
                'expected_revision': console.objects_revision(sid)}
        response = client.post('/annotations/source', data=data, follow_redirects=False)
        assert response.status_code == 303
        request_id = response.headers['x-metis-request-id']
        attempt = deepcopy(console._processing_history_envelope(sid)['processing_attempts'][-1])
        assert attempt['diagnostic']['origin_request_id'] == request_id
        duplicate = client.post('/annotations/source', data=data, follow_redirects=False)
        assert duplicate.headers['x-metis-request-id'] != request_id
        assert console._processing_history_envelope(sid)['processing_attempts'] == [attempt]
        before = deepcopy(console._processing_history_envelope(sid))
        def forbidden(*args, **kwargs):
            raise AssertionError('diagnostic read must not reconstruct or process')
        monkeypatch.setattr(console, '_read_source_fragments', forbidden)
        monkeypatch.setattr(console, '_fragments_and_spec', forbidden)
        monkeypatch.setattr(console, 'snapshot_objects', forbidden)
        exported = client.get('/inzicht/document/verwerkingsspoor', params={'document':sid})
        assert exported.status_code == 200
        assert exported.headers['cache-control'] == 'no-store'
        trace = exported.json()
        assert trace['attempts'][0]['origin_request_id'] == request_id
        assert trace['attempts'][0]['dispatch_state'] == 'pending'
        assert trace['domain_completion'] == 'not_assessed'
        assert 'private-command' not in json.dumps(trace)
        for selector in ({'attempt': attempt['attempt_id']}, {'origin_request': request_id}):
            response = client.get('/inzicht/document/verwerkingsspoor', params={'document': other_sid, **selector})
            assert response.status_code == 200
            assert response.json()['selection'] == {'status': 'not_found', 'attempt_id': None}
            assert response.json()['attempts'] == []
        assert console._processing_history_envelope(sid) == before
    restarted = restart(console)
    assert restarted._processing_history_envelope(sid)['processing_attempts'] == [attempt]
    from src.vorming.processing_trace_v1 import processing_trace
    assert processing_trace(restarted._processing_history_envelope(sid))['attempts'][0]['origin_request_id'] == request_id


def restart(console):
    from tests.production_support import restart_production
    return restart_production(console)


def test_checkpoint_restart_and_retry_reuses_exact_extraction(console, monkeypatch):
    from src.operations_console_v1 import ConsoleError
    from src.vorming.processing_trace_v1 import processing_trace
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'reuse')
    def fail(*args):
        raise ConsoleError('processing_dependency_failed')
    bind(console, fail)
    first, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
        command_id='first', expected_revision=console.objects_revision(sid))
    with pytest.raises(ConsoleError):
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=first)
    stopped = restart(console)
    before = deepcopy(stopped._processing_history_envelope(sid))
    original = before['processing_attempts'][0]
    assert original['state'] == 'failed'
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    store = FormationTaskStore(stopped.workflow_document_store)
    retained_hash = original['diagnostic']['staged_extraction_hash']
    assert store.retained_extraction(before, retained_hash)['record_hash'] == retained_hash
    bind(stopped, provider)
    def forbidden(*args, **kwargs):
        raise AssertionError('committed extraction must be reused')
    monkeypatch.setattr(stopped, '_extract', forbidden)
    second, _ = stopped.reserve_source_selection(actor_id=actor, snapshot_id=sid,
        command_id='second', expected_revision=stopped.objects_revision(sid))
    stopped.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=second)
    after = restart(stopped)._processing_history_envelope(sid)
    assert after['processing_attempts'][0] == original
    latest = after['processing_attempts'][-1]
    assert latest['state'] == 'succeeded' and latest['retry_of'] == first['attempt_id']
    assert 'extraction_reused' in [c['phase'] for c in store.diagnostic(latest)['checkpoints']]
    assert after['prepared_source_extraction']['record_hash'] == retained_hash
    trace = processing_trace(after)
    assert trace['attempts'][-1]['extraction_checkpoint_hash'] == retained_hash
    assert trace['domain_completion'] == 'not_assessed'


def fail_write(console, monkeypatch):
    # PostgreSQL failure occurs AFTER real SQL writes but BEFORE outer commit.
    # The local adapter control fails before write; it is not SQL rollback proof.
    if hasattr(console, 'workflow_document_store'):
        original = console.workflow_document_store.write_bundle
        def broken(*args, **kwargs):
            original(*args, **kwargs)
            raise OSError('private storage failure')
        monkeypatch.setattr(console.workflow_document_store, 'write_bundle', broken)
    else:
        def broken(*args, **kwargs):
            raise OSError('private storage failure')
        monkeypatch.setattr(console, '_commit_prepared_store', broken)


def test_failed_reservation_does_not_persist_attempt_or_accepted_observation(console, monkeypatch):
    from src.request_diagnostics_v1 import _LOGGER
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'reserve-failure')
    records = []
    monkeypatch.setattr(_LOGGER, 'info', lambda fmt, msg: records.append(json.loads(msg)))
    fail_write(console, monkeypatch)
    with pytest.raises(OSError, match='private storage failure'):
        console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
            command_id='not-accepted', expected_revision=console.objects_revision(sid))
    assert restart(console)._processing_history_envelope(sid).get('processing_attempts', []) == []
    assert not any(r['event'] == 'processing_reserved' for r in records)


def fail_checkpoint(console):
    with console.workflow_document_store._connect() as con:
        con.execute("""CREATE FUNCTION reject_checkpoint() RETURNS trigger LANGUAGE plpgsql AS $$
                       BEGIN RAISE EXCEPTION 'private storage failure'; END $$""")
        con.execute("CREATE TRIGGER reject_checkpoint AFTER INSERT ON workflow.processing_checkpoints "
                    "FOR EACH ROW EXECUTE FUNCTION reject_checkpoint()")


def test_failed_checkpoint_rolls_back_without_success_observation(console, monkeypatch):
    from src.operations_console_v1 import ConsoleError
    from src.request_diagnostics_v1 import _LOGGER
    actor, reviewer = accounts(console)
    from src.vorming.source_processing_dispatch_v1 import claim
    bind(console, provider)
    sid = receive(console, actor, reviewer, 'checkpoint-failure')
    attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
        command_id='accepted', expected_revision=console.objects_revision(sid))
    assert claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    def checkpoints():
        with console.workflow_document_store._connect() as con:
            return con.execute("SELECT phase, payload FROM workflow.processing_checkpoints "
                               "WHERE attempt_id=%s ORDER BY phase, payload", (attempt['attempt_id'],)).fetchall()

    initial = checkpoints()
    before = deepcopy(console._processing_history_envelope(sid))
    records = []
    monkeypatch.setattr(_LOGGER, 'info', lambda fmt, msg: records.append(json.loads(msg)))
    fail_checkpoint(console)
    with pytest.raises(ConsoleError, match='processing_diagnostic_write_failed'):
        console._diagnostic_writer(sid, attempt['attempt_id'])('model_request', {'provider_evidence':{'private':'never-log'}})
    assert restart(console)._processing_history_envelope(sid) == before
    assert checkpoints() == initial
    assert not any(r['event'] == 'processing_checkpoint' for r in records)


def test_two_runtimes_claim_once_and_trace_hides_claim_token(console):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from src.vorming.source_processing_dispatch_v1 import claim
    from src.vorming.processing_trace_v1 import processing_trace
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'claims')
    attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
        command_id='claim-once', expected_revision=console.objects_revision(sid))
    readers = [restart(console), restart(console)]
    barrier = Barrier(2)
    def run(reader):
        barrier.wait(timeout=5)
        return claim(reader, snapshot_id=sid, attempt_id=attempt['attempt_id'], actor_id=actor)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, readers))
    assert sum(result is not None for result in results) == 1
    stored = restart(console)._processing_history_envelope(sid)
    trace = processing_trace(stored)
    token = stored['processing_attempts'][0]['dispatch']['token']
    assert trace['attempts'][0]['dispatch_state'] == 'claimed'
    assert trace['attempts'][0]['execution_runtime']['runtime_id']
    assert token not in json.dumps(trace)


def test_export_authorization_and_observer_failure_do_not_change_command(console, monkeypatch, *, production_app):
    from src.request_diagnostics_v1 import _LOGGER
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'permissions')
    monkeypatch.setattr(SourceProcessingDispatcher, 'notify', lambda *args: False)
    outsider = console.create_account(username='outsider', password='fixture-only', roles=('reviewer',))
    def broken(*args):
        raise OSError('private telemetry failure')
    monkeypatch.setattr(_LOGGER, 'info', broken)
    bind(console, provider)
    app = production_app(console)
    with TestClient(app, base_url='https://testserver') as client:
        denied = client.get('/inzicht/document/verwerkingsspoor', params={'document':sid}, follow_redirects=False)
        assert denied.status_code in (303, 401)
        login(client, 'outsider')
        denied = client.get('/inzicht/document/verwerkingsspoor', params={'document':sid})
        assert denied.status_code == 400  # existing ConsoleError mapping for unassigned reviewers
        assert 'processing-trace-v1' not in denied.text
        login(client)
        attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
            command_id='works-without-logs', expected_revision=console.objects_revision(sid))
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
        assert client.get('/inzicht/document/verwerkingsspoor', params={'document':sid}).json()['attempts'][-1]['stored_state'] == 'succeeded'


def _crash_worker(root, config, actor, sid, attempt, reached):
    from tests.production_support import production_application
    from tests.test_availability_repair import bind
    child = production_application(root, config, processing_binder=lambda console: None).state.operations_kernel
    def blocked(*args):
        reached.set()  # existing extraction/checkpoint has committed before model I/O
        import time
        time.sleep(30)
        raise RuntimeError('test process should have been terminated')
    bind(child, blocked)
    child.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)


def test_process_death_preserves_origin_and_checkpoint_then_authorized_retry(console, monkeypatch, *, production_app):
    import multiprocessing
    from datetime import timedelta
    from src.vorming.processing_retry_v1 import expire_running, now
    from src.vorming.processing_trace_v1 import processing_trace, processing_incident
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'crash')
    bind(console, provider)
    monkeypatch.setattr(SourceProcessingDispatcher, 'notify', lambda *args: False)
    app = production_app(console)
    with TestClient(app, base_url='https://testserver') as client:
        login(client)
        origin = 'a' * 32
        with monkeypatch.context() as historical_request:
            historical_request.setattr('src.request_diagnostics_v1.current_request_id', lambda: origin)
            console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id='crash-command',
                                             expected_revision=console.objects_revision(sid))
    attempt = deepcopy(console._processing_history_envelope(sid)['processing_attempts'][-1])
    ctx = multiprocessing.get_context('spawn'); reached = ctx.Event()
    config = console.workflow_document_store.config if hasattr(console, 'workflow_document_store') else None
    process = ctx.Process(target=_crash_worker, args=(console.root, config, actor, sid, attempt, reached))
    process.start()
    try:
        assert reached.wait(15), 'child never reached the actual post-checkpoint provider boundary'
        process.terminate(); process.join(5)
        assert not process.is_alive() and process.exitcode != 0
        recovered = restart(console)
        frozen = deepcopy(recovered._processing_history_envelope(sid))
        trace = processing_trace(frozen)
        assert trace['attempts'][0]['origin_request_id'] == origin
        assert trace['attempts'][0]['stored_state'] == 'running'
        assert trace['attempts'][0]['execution_runtime']['runtime_id'] != trace['attempts'][0]['origin_runtime']['runtime_id']
        assert trace['attempts'][0]['extraction_checkpoint_hash'] == trace['artifacts']['extraction_record_hash']
        assert 'terminal_durable_result_not_recorded' in processing_incident(trace)['missing_evidence']
        assert recovered._processing_history_envelope(sid) == frozen
        # Invoke existing expiry/transaction owner with a controlled test clock.
        with recovered._reprocessing_transaction(sid):
            expired = deepcopy(recovered._processing_command_envelope(sid))
            expire_running(expired, now()+timedelta(days=1))
            recovered._commit_prepared_store(envelopes={sid:expired}, snapshot_id=sid)
        bind(recovered, provider)
        def forbidden(*args, **kwargs):
            raise AssertionError('retry must reuse committed extraction')
        monkeypatch.setattr(recovered, '_extract', forbidden)
        retry, _ = recovered.reserve_source_selection(actor_id=actor, snapshot_id=sid,
            command_id='after-crash', expected_revision=recovered.objects_revision(sid))
        recovered.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=retry)
        final = restart(recovered)._processing_history_envelope(sid)
        assert final['processing_attempts'][0]['diagnostic']['origin_request_id'] == origin
        assert final['processing_attempts'][-1]['state'] == 'succeeded'
        assert final['processing_attempts'][-1]['retry_of'] == attempt['attempt_id']
        assert final['prepared_source_extraction']['record_hash'] == frozen['processing_attempts'][0]['diagnostic']['staged_extraction_hash']
    finally:
        if process.is_alive():
            process.terminate(); process.join(5)


def test_expired_diagnostic_read_is_nonmutating_and_late_writer_remains_fenced(console):
    from datetime import timedelta
    from src.vorming.processing_retry_v1 import now
    from src.operations_console_v1 import ConsoleError
    from src.vorming.processing_trace_v1 import processing_trace, processing_incident
    actor, reviewer = accounts(console)
    sid = receive(console, actor, reviewer, 'expired')
    attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid,
        command_id='expires', expected_revision=console.objects_revision(sid))
    with console._reprocessing_transaction(sid):
        expired = deepcopy(console._processing_command_envelope(sid))
        expired['processing_attempts'][0]['expires_at'] = (now()-timedelta(seconds=1)).isoformat()
        console._commit_prepared_store(envelopes={sid:expired}, snapshot_id=sid)
    fresh = restart(console)
    before = deepcopy(fresh._processing_history_envelope(sid))
    incident = processing_incident(processing_trace(before))
    assert incident['assessment']['stored_state'] == 'running'
    assert 'attempt_deadline_elapsed_reconcile_existing_authority' in incident['missing_evidence']
    with pytest.raises(ConsoleError, match='processing_attempt_expired'):
        fresh._diagnostic_writer(sid, attempt['attempt_id'])('model_response', {})
    assert restart(fresh)._processing_history_envelope(sid) == before


def recorded_attempt():
    return {'attempt_id':'pa_'+'a'*32, 'command_id':'private-command', 'source_hash':'b'*64,
        'source_version':'private-version', 'expected_revision':'private-revision', 'state':'succeeded',
        'started_at':'2026-10-14T08:00:00Z', 'expires_at':'2026-10-14T09:00:00Z',
        'diagnostic':{'origin_request_id':'c'*32, 'provider_evidence':{'text':'private-source'},
            'checkpoints':[{'phase':'model_request','at':'2026-10-14T08:00:01Z'}]}}


def test_offline_projection_is_bounded_redacted_and_never_guesses_latest_attempt():
    from src.vorming.processing_trace_v1 import processing_trace, processing_incident
    attempt = recorded_attempt()
    attempt['diagnostic']['checkpoints'] *= 150
    envelope = {'snapshot_id':'snap-'+'d'*16+'-'+'e'*8, 'sha256':'b'*64,
                'processing_attempts':[deepcopy(attempt) for _ in range(70)]}
    for i, row in enumerate(envelope['processing_attempts']):
        row['attempt_id'] = 'pa_'+f'{i:032x}'
    before = deepcopy(envelope)
    trace = processing_trace(envelope)
    assert len(trace['attempts']) == 64 and trace['omitted_attempts'] == 6
    assert len(trace['attempts'][0]['checkpoints']) == 128
    assert trace['attempts'][0]['omitted_checkpoints'] == 22
    assert 'private' not in json.dumps(trace)
    assert envelope == before
    assert processing_incident(trace)['selected_attempt_id'] is None
    chosen = processing_incident(trace, selected_attempt='pa_'+f'{69:032x}')
    assert chosen['selected_attempt_id'] == 'pa_'+f'{69:032x}'
    assert 'attempt_history_truncated' in chosen['missing_evidence']
    assert chosen['domain_completion'] == 'not_assessed'
    with pytest.raises(ValueError):
        processing_incident(trace, selected_request='private-input')


def test_matching_operational_observations_are_not_durable_commit_proof(monkeypatch):
    from src.vorming.processing_trace_v1 import processing_trace, processing_incident, observe
    from src.request_diagnostics_v1 import _LOGGER
    attempt = recorded_attempt()
    trace = processing_trace({'snapshot_id':'snap-'+'d'*16+'-'+'e'*8,
        'sha256':'b'*64, 'processing_attempts':[attempt]})
    rows = []
    monkeypatch.setattr(_LOGGER, 'info', lambda fmt, msg: rows.append(json.loads(msg)))
    observe('processing_finished', trace['snapshot_id'], attempt)
    assert rows[0]['observation_kind'] == 'non_authoritative_operation_return'
    assert 'private' not in json.dumps(rows)
    wrong = dict(rows[0], source_hash='f'*64)
    joined = processing_incident(trace, [wrong, rows[0]])
    assert len(joined['observations']) == 1
    assert joined['assessment']['cause'] == 'unknown'
    assert joined['assessment']['stored_state'] == 'succeeded'
    assert joined['domain_completion'] == 'not_assessed'
    legacy = recorded_attempt(); legacy['diagnostic'].pop('origin_request_id')
    old = processing_trace({'processing_attempts':[legacy]})
    assert 'origin_request_not_recorded' in processing_incident(old)['missing_evidence']


def test_processing_only_cli_exports_redacted_trace_without_browser(tmp_path):
    import subprocess
    import sys
    from src.vorming.processing_trace_v1 import processing_trace
    trace = processing_trace({'processing_attempts':[recorded_attempt()]})
    trace['secret'] = 'private-content'
    source = tmp_path / 'processing.json'; source.write_text(json.dumps(trace))
    output = tmp_path / 'incident'
    result = subprocess.run([sys.executable, 'scripts/export_section_incident.py',
        '--processing', str(source), '--output', str(output)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    data = json.loads((output/'incident.json').read_text())
    assert data['processing']['selected_attempt_id'] == 'pa_'+'a'*32
    assert 'private' not in (output/'incident.json').read_text()
    assert len(data['input_sha256']['processing']) == 64
    assert 'Stored processing state: succeeded' in (output/'summary.txt').read_text()


def test_semantic_resume_trace_keeps_completed_candidate_and_targets_only_open_work(console, monkeypatch, *, production_app, production_console):
    from tests.test_recoverable_formation_v1 import system
    from tests.test_recommendation_coverage_v1 import FIRST, SECOND
    from src.vorming.processing_trace_v1 import processing_trace
    state, sid, actor, reviewer, calls, mode, make, bind_semantics = system(
        console.root, make_console=lambda: restart(console), production_console=production_console)
    before = state.snapshot_objects(sid)
    complete = next(o for o in before if o['content']['clean_text'] == FIRST)
    from src.telemetry.hub import HUB
    monkeypatch.setattr(HUB, 'record', lambda payload: None)
    initial = processing_trace(state._processing_history_envelope(sid))
    assert initial['artifacts']['formation_incomplete'] is True
    current = make(); bind_semantics(current); mode['broken'] = False
    def forbidden(*args, **kwargs):
        raise AssertionError('resume must retain extraction')
    monkeypatch.setattr(current, '_extract', forbidden)
    monkeypatch.setattr(SourceProcessingDispatcher, 'notify', lambda *args: False)
    app = production_app(current)
    with TestClient(app, base_url='https://testserver') as client:
        assert client.post('/login', data={'username':'author', 'password':'strong-test-password'}, follow_redirects=False).status_code == 303
        origin = 'b' * 32
        with monkeypatch.context() as historical_request:
            historical_request.setattr('src.request_diagnostics_v1.current_request_id', lambda: origin)
            attempt, fresh = current.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id='targeted-resume',
                                                               expected_revision=current.objects_revision(sid))
        assert fresh
        assert attempt['kind'] == 'resume'
        current.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
        from src.review.review_ledger import read_events
        params = {'document': sid, 'origin_request': origin}
        def stored():
            return deepcopy(current._processing_history_envelope(sid)), current.objects_revision(sid), read_events(current._ledger_path)
        before_reads = stored()
        trace = client.get('/inzicht/document/verwerkingsspoor', params=params).json()
        assert trace['selection'] == {'status': 'selected', 'attempt_id': attempt['attempt_id']}
        recorded = trace['attempts'][-1]
        from src.vorming.pre_review_semantic_v1 import semantic_contract_version
        contract = semantic_contract_version(field_contract_v3=True)
        contract_digest = sha256(contract.encode()).hexdigest()
        assert recorded['executed_contract_version'] == contract
        assert recorded['semantic_contract_version'] == (contract if len(contract) <= 512 else None)
        assert recorded['executed_contract_sha256'] == contract_digest
        assert recorded['origin_request_id'] == params['origin_request']
        assert recorded['stored_state'] == 'succeeded'
        diagnosis = client.get('/inzicht/document', params=params)
        assert diagnosis.status_code == 200
        assert contract_digest in diagnosis.text and recorded['expected_revision_sha256'] in diagnosis.text
        assert f'value="{attempt["attempt_id"]}" selected' in diagnosis.text
        # A caller's header must not override the exact query or supply a selector.
        spoofed = {'X-Metis-Attempt-Id': 'pa_' + 'f' * 32}
        exact = client.get('/inzicht/document/verwerkingsspoor',
                           params={'document': sid, 'attempt': attempt['attempt_id']}, headers=spoofed).json()
        assert exact['selection'] == trace['selection']
        header_only = client.get('/inzicht/document/verwerkingsspoor', params={'document': sid}, headers=spoofed)
        assert 'selection' not in header_only.json()
        assert stored() == before_reads
        assert trace['artifacts']['semantic_identity_hash']
        # The last task's write time reaches the trace through the formation_accounted checkpoint.
        timings = trace['attempts'][-1]['formation_timings']
        assert timings and all(row['checkpoint_after_seconds'] is not None for row in timings)
    final = make()
    assert next(o for o in final.snapshot_objects(sid) if o['object_id'] == complete['object_id']) == complete
    assert len(calls) == 3
    assert [b['text'] for b in json.loads(calls[-1]['input'][1]['content'])['source_blocks']] == [SECOND]


def test_background_phases_do_not_reopen_finished_http_evidence(console, monkeypatch, *, production_app):
    from threading import Event
    from src.request_diagnostics_v1 import _LOGGER
    from tests.test_availability_repair import drain
    from src.vorming import human_annotation_v1 as annotations
    actor, reviewer = accounts(console)
    sid = receive_tree(console, actor, reviewer, 'background')
    entered, release = Event(), Event()
    inherited_metrics = []
    original = annotations.source_record
    def blocked(*args, **kwargs):
        from src.console_performance_v1 import _CURRENT as performance_current
        inherited_metrics.append(performance_current.get())
        entered.set(); assert release.wait(10)
        return original(*args, **kwargs)
    monkeypatch.setattr(annotations, "source_record", blocked)
    events = []
    monkeypatch.setattr(_LOGGER, 'info', lambda fmt, msg: events.append(json.loads(msg)))
    app = production_app(console)
    with TestClient(app, base_url='https://testserver') as client:
        login(client)
        response = client.post('/annotations/source', data={'document':sid,
            'command_id':'separate-http-work', 'expected_revision':console.objects_revision(sid)}, follow_redirects=False)
        rid = response.headers['x-metis-request-id']
        try:
            assert entered.wait(3)
            assert any(r['event'] == 'request_finished' and r.get('request_id') == rid for r in events)
        finally:
            release.set()
        drain(client, app)
    http = [r for r in events if r.get('request_id') == rid and r['event'] in
            {'request_started','phase_started','request_running','response_started','response_completed','request_finished'}]
    assert http[-1]['event'] == 'request_finished'
    assert inherited_metrics == [None]
    assert any(r['event'] == 'processing_finished' and r['request_id'] == rid for r in events)
    assert restart(console)._processing_history_envelope(sid)['processing_attempts'][-1]['diagnostic']['origin_request_id'] == rid


def test_trace_exports_checkpoint_size_and_task_timings_without_text():
    from src.vorming.processing_trace_v1 import processing_trace
    attempt = recorded_attempt()
    attempt['diagnostic']['checkpoints'][0]['bytes'] = 52_000
    attempt['diagnostic']['formation_timings'] = [
        {'task_id': 'f'*64, 'phase': 'initial', 'status': 'completed', 'index': 1, 'planned': 130,
         'checkpoint_before_seconds': 1.2, 'provider_seconds': 61.5, 'validation_seconds': 4.1,
         'checkpoint_after_seconds': 1.4, 'note': 'private-source'},
        {'task_id': 'private', 'phase': 'private', 'provider_seconds': 'private'}]
    envelope = {'snapshot_id':'snap-'+'d'*16+'-'+'e'*8, 'sha256':'b'*64, 'processing_attempts':[attempt]}
    row = processing_trace(envelope)['attempts'][0]
    assert row['checkpoints'][0]['bytes'] == 52_000
    assert row['formation_timings'][0] == {'task_id': 'f'*64, 'phase': 'initial', 'status': 'completed', 'index': 1,
        'planned': 130, 'checkpoint_before_seconds': 1.2, 'transport_seconds': None, 'provider_seconds': 61.5,
        'validation_seconds': 4.1, 'checkpoint_after_seconds': 1.4}
    assert row['formation_timings'][1]['task_id'] is None and row['formation_timings'][1]['provider_seconds'] is None
    assert 'private' not in json.dumps(row)


def test_checkpoint_records_the_size_it_asked_to_persist():
    from src.vorming.attempt_diagnostics_v1 import checkpoint
    attempt = {}
    checkpoint(attempt, 'model_request', {'current_task': {'task_id': 'x'}})
    checkpoint(attempt, 'proposal_received', {'provider_evidence': {'tasks': ['y'] * 1000}})
    small, large = (row['bytes'] for row in attempt['diagnostic']['checkpoints'])
    assert 0 < small < large


def test_cleaned_trace_keeps_planned_tasks_and_timings():
    from src.vorming.processing_trace_v1 import processing_trace, clean_trace
    attempt = recorded_attempt()
    attempt['diagnostic']['formation_timings'] = [{'task_id': 'f'*64, 'phase': 'initial', 'status': 'completed',
                                                   'index': 1, 'planned': 130, 'provider_seconds': 61.5}]
    envelope = {'snapshot_id':'snap-'+'d'*16+'-'+'e'*8, 'sha256':'b'*64, 'processing_attempts':[attempt],
                'semantic_replay': {'provider_evidence': {'formation_progress': {'planned_task_count': 130}}}}
    cleaned = clean_trace(processing_trace(envelope))
    assert cleaned['artifacts']['formation_progress']['planned_task_count'] == 130
    assert cleaned['attempts'][0]['formation_timings'][0]['provider_seconds'] == 61.5


@pytest.mark.pure_function
def test_attempt_selection_uses_only_retained_document_evidence():
    from src.settings.document_evidence_v1 import _attempt_evidence_html
    from src.vorming.pre_review_semantic_v1 import semantic_contract_version
    from src.vorming.processing_trace_v1 import clean_trace, processing_trace, select_processing_attempt

    contract = semantic_contract_version(field_contract_v3=True)
    executed = dict(recorded_attempt(), semantic_contract_version=contract,
                    reserved_semantic_contract_version='older.reservation')
    legacy = dict(recorded_attempt(), attempt_id='pa_' + 'd' * 32,
                  reserved_semantic_contract_version=contract, diagnostic={'origin_request_id': 'e' * 32})
    envelope = {'processing_attempts': [executed, legacy]}
    trace = processing_trace(envelope)
    selected = select_processing_attempt(envelope, origin_request='c' * 32)
    assert selected['attempt'] == trace['attempts'][0]
    assert len(contract) > 512
    assert selected['attempt']['semantic_contract_version'] is None
    assert selected['attempt']['executed_contract_version'] == contract
    assert selected['attempt']['reserved_contract_sha256'] == sha256(b'older.reservation').hexdigest()
    assert selected['attempt']['executed_contract_sha256'] == sha256(contract.encode()).hexdigest()
    offline = clean_trace(trace)['attempts'][0]
    assert offline['executed_contract_sha256'] == selected['attempt']['executed_contract_sha256']
    assert offline['executed_contract_version'] == contract
    assert offline['semantic_contract_version'] is None
    legacy_row = select_processing_attempt(envelope, attempt=legacy['attempt_id'])['attempt']
    assert legacy_row['executed_contract_status'] == 'unknown'
    assert legacy_row['executed_contract_sha256'] is None
    assert legacy_row['reserved_contract_sha256'] == selected['attempt']['executed_contract_sha256']
    assert trace['attempts'][1]['executed_contract_version'] is None
    html, _ = _attempt_evidence_html(envelope, 'document', attempt=legacy['attempt_id'], origin_request=None)
    assert '<dt>Gebruikt contract (SHA-256)</dt><dd>Niet vastgelegd</dd>' in html
    assert 'Volledige versie van het gebruikte contract' not in html
    failed = dict(legacy, state='failed')
    failed_row = processing_trace({'processing_attempts': [executed, failed]})['attempts'][1]
    assert failed_row['executed_contract_status'] == 'unknown'
    assert failed_row['executed_contract_version'] is None
    assert failed_row['executed_contract_sha256'] is None
    assert failed_row['reserved_contract_sha256'] == legacy_row['reserved_contract_sha256']
    assert select_processing_attempt(envelope, attempt='pa_' + 'f' * 32) == {'status': 'not_found'}
    assert select_processing_attempt(envelope, attempt=legacy['attempt_id'], origin_request='e' * 32) == {
        'status': 'invalid_selector'}
    legacy['diagnostic']['origin_request_id'] = 'c' * 32
    assert select_processing_attempt(envelope, origin_request='c' * 32) == {'status': 'ambiguous'}
    html, _ = _attempt_evidence_html(envelope, 'document', attempt=None, origin_request='c' * 32)
    assert 'Meer dan één poging komt overeen' in html
    envelope['processing_attempts'] = [executed] * 64 + [legacy]
    assert select_processing_attempt(envelope, origin_request='e' * 32) == {'status': 'history_truncated'}
    html, _ = _attempt_evidence_html(envelope, 'document', attempt=None, origin_request='e' * 32)
    assert 'De beschikbare poginghistorie is begrensd' in html
    assert select_processing_attempt(envelope, attempt=legacy['attempt_id'])['attempt']['attempt_id'] == legacy['attempt_id']
