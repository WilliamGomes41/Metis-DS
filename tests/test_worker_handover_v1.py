"""#840: one durable command, replaceable workers on native PostgreSQL.
# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import asyncio
import json
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.vorming.processing_retry_v1 import now
from src.vorming.source_processing_dispatch_v1 import SourceProcessingDispatcher, claim, pending
from src.vorming.pre_review_semantic_v1 import bind_pre_review_semantic_processing
from src.vorming.source_bound_fields_v3 import MODE
from tests.production_support import restart_production
from tests.test_d5_4_review_interaction_evidence import _system
from tests.test_recommendation_context_v3 import response_for


def setup_command(tmp_path, production_console, monkeypatch, request_hook=None, *, reserve=True, storage=None):
    console, users, _, _ = _system(tmp_path, production_console=production_console)
    actor = users['researcher']['account_id']
    sid = console.receive_source(actor_id=actor, filename='handover.html', content_type='text/html',
        data=b'<html><body><h1>Een</h1><p>Gebruik geen zalf.</p><h1>Twee</h1><p>Controleer dagelijks de huid.</p><h1>Drie</h1><p>Was dagelijks de handen.</p></body></html>',
        ingest_kind='new', title='Overdracht', version='1', date='2026-10-25', live_url='', class_='richtlijn', family='test',
        named_reviewers=[users['reviewer_a']['account_id']])['snapshot_id']
    header = console._envelope(sid)
    assert storage in (None, 'v1')
    assert header['_document_inputs']['layout'] == 1 and header['processing_storage'] == 'task-v1'
    calls = []
    def provider(_url, _headers, payload, _timeout):
        request = json.loads(payload['input'][1]['content'])
        text = request['source_blocks'][0]['text']
        calls.append(text)
        if request_hook is not None:
            request_hook(text)
        return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text',
            'text':json.dumps(response_for(payload,text))}]}]}
    def bind(target):
        bind_pre_review_semantic_processing(target, environ={'METIS_PASSAGE_FORMATION_MODE':MODE,
            'METIS_LLM_API_KEY':'fixture','METIS_LLM_MODEL':'test'}, post_json=provider)
    bind(console)
    attempt = None
    if reserve:
        attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id='one-start',
            expected_revision=console.objects_revision(sid))
    return console, actor, sid, attempt, calls, bind


def test_dispatcher_finishes_same_command_after_handover_and_kernel_restart(
        tmp_path, production_console, monkeypatch, *, production_app):
    from src.telemetry.hub import HUB
    from src.vorming.pre_review_semantic_v1 import semantic_contract_version
    from src.vorming.processing_trace_v1 import select_processing_attempt
    from tests.test_d5_4_review_interaction_evidence import PASSWORD

    console, actor, sid, _, calls, bind = setup_command(tmp_path, production_console, monkeypatch, reserve=False)
    monkeypatch.setattr(HUB, 'record', lambda payload: None)
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': 'researcher.d54', 'password': PASSWORD},
                       follow_redirects=False).status_code == 303
    origin_request = 'b' * 32
    with monkeypatch.context() as reservation:
        reservation.setattr('src.request_diagnostics_v1.current_request_id', lambda: origin_request)
        attempt, _ = console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id='one-start',
                                                       expected_revision=console.objects_revision(sid))
    monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.WORKER_SECONDS', 0, raising=False)
    console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    handed = stored_attempts(console, sid)[-1]
    assert handed['state'] == 'running' and handed['dispatch']['state'] == 'pending'
    assert len(calls) == 1
    with console.workflow_document_store._connect() as con:
        first = con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE attempt_id=%s',
                            (attempt['attempt_id'],)).fetchone()
    restarted = restart_production(console); bind(restarted)
    monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.WORKER_SECONDS', 240)
    def forbidden(*args, **kwargs):
        raise AssertionError('Worker transfer must reuse source preparation')
    monkeypatch.setattr(restarted, '_extract', forbidden)
    monkeypatch.setattr('src.vorming.source_reconstruction_v1._with_status', forbidden)
    async def deliver():
        dispatcher = SourceProcessingDispatcher(restarted)
        await dispatcher.scan()
        await asyncio.gather(*tuple(dispatcher.workers))
        await dispatcher.stop()
    asyncio.run(deliver())
    final = restarted._processing_history_envelope(sid)
    assert len(final['processing_attempts']) == 1
    done = final['processing_attempts'][0]
    assert done['state'] == 'succeeded'
    for key in ('attempt_id','command_id','expected_revision','expires_at','started_at'):
        assert done[key] == attempt[key]
    assert done['dispatch']['budget_expires_at'] == handed['dispatch']['budget_expires_at']
    assert done['dispatch']['claim_number'] == 2
    assert calls == ['Gebruik geen zalf.', 'Controleer dagelijks de huid.', 'Was dagelijks de handen.']
    with restarted.workflow_document_store._connect() as con:
        assert con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE result_hash=%s AND attempt_id=%s',
            (first['result_hash'], attempt['attempt_id'])).fetchone() == first
    assert len(final['quality_processing_runs']) == 1
    assert final['processing_storage'] == 'task-v1'
    selection = select_processing_attempt(final, attempt=done['attempt_id'])
    assert selection['status'] == 'selected'
    evidence = selection['attempt']
    contract = semantic_contract_version(field_contract_v3=True)
    assert evidence['executed_contract_sha256'] == sha256(contract.encode()).hexdigest()
    assert evidence['expected_revision_sha256'] == sha256(attempt['expected_revision'].encode()).hexdigest()
    assert evidence['origin_request_id'] == origin_request
    assert select_processing_attempt(final, origin_request=origin_request) == selection
    for selector in ({'attempt': done['attempt_id']}, {'origin_request': origin_request}):
        trace = client.get('/inzicht/document/verwerkingsspoor', params={'document': sid, **selector})
        assert trace.status_code == 200
        assert trace.json()['selection'] == {'status': 'selected', 'attempt_id': done['attempt_id']}


def stored_attempts(console, sid):
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    with console.workflow_document_store._connect() as con:
        return FormationTaskStore.attempts(con, sid, include_versions=True)


def test_missing_native_attempt_never_uses_legacy_writer(tmp_path, production_console, monkeypatch):
    console, _, sid, attempt, *_ = setup_command(tmp_path, production_console, monkeypatch, storage='v1')
    before = stored_attempts(console, sid)
    with pytest.raises(ConsoleError, match='processing_attempt_not_active'):
        console._diagnostic_writer(sid, 'absent')
    with pytest.raises(ConsoleError, match='processing_attempt_not_active'):
        console._record_processing_failure(sid, 'absent', ConsoleError('processing_old_worker'))
    assert stored_attempts(console, sid) == before
    assert claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id']) is not None


@pytest.mark.parametrize('storage', ['v1'])
def test_lease_reclaim_fences_previous_checkpoint_failure_and_execution(tmp_path, production_console, monkeypatch, storage):
    from src.vorming.formation_checkpoint_v1 import TaskCheckpointWriter
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch, storage=storage)
    first = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    stale = TaskCheckpointWriter(console, sid, first)
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,lease_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    assert pending(console)[0][0] == sid
    second = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    assert second['dispatch']['token'] != first['dispatch']['token']
    before = stored_attempts(console, sid)
    with pytest.raises(ConsoleError, match='processing_command_conflict'):
        stale('stale-write', {})
    console._record_processing_failure(sid, attempt['attempt_id'], ConsoleError('processing_old_worker'), claim_token=stale.claim_token)
    assert stored_attempts(console, sid) == before
    assert before[-1]['state'] == 'running' and before[-1]['dispatch']['token'] == second['dispatch']['token']
    with pytest.raises(ConsoleError, match='processing_command_conflict'):
        console._execute_source_attempt(actor_id=actor, snapshot_id=sid, attempt=first, deadline=10**12)
    assert calls == []


def test_two_claimers_have_one_owner(tmp_path, production_console, monkeypatch):
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    other = restart_production(console); bind(other)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda c: claim(c, snapshot_id=sid, attempt_id=attempt['attempt_id']), (console, other)))
    assert sum(r is not None for r in results) == 1
    assert calls == []


@pytest.mark.parametrize('boundary,code', [
    ('deadline','processing_attempt_expired'), ('budget','source_task_budget_exhausted'),
    ('authorization','researcher_role_required'), ('configuration','processing_configuration_changed')])
def test_discovery_blocks_real_limits_without_new_start_or_provider(tmp_path, production_console, monkeypatch, boundary, code):
    from src.vorming.source_selection_v1 import summary_projection
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    past = (now()-timedelta(seconds=1)).isoformat()
    with console.workflow_document_store._connect() as con:
        if boundary == 'authorization':
            con.execute('UPDATE workflow.accounts SET roles=ARRAY[\'publisher\']::text[] WHERE account_id=%s', (actor,))
        else:
            record = deepcopy(attempt)
            if boundary == 'deadline':
                record['expires_at'] = past
            elif boundary == 'budget':
                record['dispatch']['budget_expires_at'] = past
            else:
                record['processing_configuration']['model'] = 'other-model'
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            con.execute('UPDATE workflow.processing_attempts SET payload=%s::jsonb WHERE attempt_id=%s',
                (json.dumps(record), attempt['attempt_id']))
    assert pending(console) == []
    stored = console._processing_history_envelope(sid)
    final = stored['processing_attempts'][-1]
    assert len(stored['processing_attempts']) == 1
    assert final['state'] == ('incomplete_budget' if boundary == 'budget' else 'failed')
    assert final['dispatch']['state'] == 'blocked'
    assert final['dispatch']['blocked_reason'] == code
    assert final['dispatch']['required_action']
    assert calls == [] and console.snapshot_objects(sid) == []
    projected = summary_projection(console, envelope=stored, observations={})
    assert projected['state'] == 'vastgelopen'
    assert projected['blocked_reason'] == code and projected['required_action']


def test_actual_claim_rechecks_authorization_and_persists_stop(tmp_path, production_console, monkeypatch):
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    assert pending(console)
    with console.workflow_document_store._connect() as con:
        con.execute('UPDATE workflow.accounts SET roles=ARRAY[\'publisher\']::text[] WHERE account_id=%s', (actor,))
    with pytest.raises(ConsoleError, match='researcher_role_required'):
        claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    final = stored_attempts(console, sid)[-1]
    assert final['dispatch']['state'] == 'blocked' and calls == []


def test_budget_not_reset_by_claim_and_next_call_stops_on_real_boundary(tmp_path, production_console, monkeypatch):
    from src.vorming.formation_checkpoint_v1 import TaskCheckpointWriter
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    claimed = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    writer = TaskCheckpointWriter(console, sid, claimed)
    assert writer.before_task() > 0
    budget = stored_attempts(console, sid)[-1]['dispatch']['budget_expires_at']
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,worker_until}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    writer.committed_this_worker = True
    from src.vorming.worker_handover_v1 import WorkerHandover
    with pytest.raises(WorkerHandover):
        writer.before_task()
    second = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    assert second['dispatch']['budget_expires_at'] == budget
    current = TaskCheckpointWriter(console, sid, second)
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,budget_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    with pytest.raises(ConsoleError, match='source_task_budget_exhausted'):
        current.before_task()
    assert calls == []


def test_rollback_does_not_publish_partial_claim(tmp_path, production_console, monkeypatch):
    from src.vorming.worker_handover_v1 import locked
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    before = deepcopy(stored_attempts(console, sid)[-1])
    with pytest.raises(RuntimeError, match='rollback'):
        with locked(console, sid, attempt['attempt_id']) as (_, _, _, active):
            active['dispatch'].update(state='claimed', token='uncommitted')
            raise RuntimeError('rollback')
    assert stored_attempts(console, sid)[-1] == before


def test_claim_and_summary_roll_back_together(tmp_path, production_console, monkeypatch):
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    console, _, sid, attempt, *_ = setup_command(tmp_path, production_console, monkeypatch, storage='v1')

    def state(con):
        return con.execute(
            'SELECT a.payload,a.record_version,s.payload AS summary,i.payload AS compact '
            'FROM workflow.processing_attempts a JOIN workflow.processing_document_summaries s USING(snapshot_id) '
            'JOIN workflow.processing_attempt_inputs i USING(attempt_id) WHERE a.attempt_id=%s',
            (attempt['attempt_id'],)).fetchone()

    with console.workflow_document_store._connect() as con:
        before = state(con)
    summarize = FormationTaskStore.checkpoint_summary

    def interrupt(con, snapshot_id, active):
        summarize(con, snapshot_id, active)
        updated = state(con)
        assert updated['record_version'] == before['record_version'] + 1
        assert updated['summary'] != before['summary']
        raise RuntimeError('interrupt after summary')

    monkeypatch.setattr(FormationTaskStore, 'checkpoint_summary', staticmethod(interrupt))
    with pytest.raises(RuntimeError, match='interrupt after summary'):
        claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    with console.workflow_document_store._connect() as con:
        assert state(con) == before


def test_sigkill_then_new_worker_reclaims_same_command_without_human_start(tmp_path, production_console, monkeypatch):
    import subprocess
    import sys
    import time
    from pathlib import Path
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    marker = tmp_path/'first-committed'
    command = [sys.executable, '-m', 'tests.formation_process_probe', str(console.root),
        console.workflow_document_store.config.dsn, sid, attempt['attempt_id'], actor, 'crash', str(marker)]
    with (tmp_path/'worker.log').open('w') as log:
        child = subprocess.Popen(command, stdout=log, stderr=log)
        try:
            until = time.monotonic()+20
            while not marker.exists() and child.poll() is None and time.monotonic() < until:
                time.sleep(.02)
            assert marker.exists(), (tmp_path/'worker.log').read_text()
        finally:
            child.kill(); child.wait(timeout=5)
    with console.workflow_document_store._connect() as con:
        first = con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE attempt_id=%s',
                            (attempt['attempt_id'],)).fetchone()
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,lease_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    discovered = pending(console)
    assert len(discovered) == 1 and discovered[0][1]['attempt_id'] == attempt['attempt_id']
    command[8] = 'resume'
    done = subprocess.run(command, capture_output=True, text=True, timeout=25)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.splitlines()[-1])['state'] == 'succeeded'
    all_calls = [json.loads(line) for line in Path(str(marker)+'.calls').read_text().splitlines()]
    assert all_calls.count('Gebruik geen zalf.') == 1 and len(all_calls) == 4
    final = console._processing_history_envelope(sid)
    assert len(final['processing_attempts']) == 1
    assert final['processing_attempts'][0]['expires_at'] == attempt['expires_at']
    with console.workflow_document_store._connect() as con:
        assert con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE result_hash=%s AND attempt_id=%s',
            (first['result_hash'], attempt['attempt_id'])).fetchone() == first


@pytest.mark.parametrize("claimed", [False, True])
def test_reextraction_requires_current_claim_before_source_read(tmp_path, production_console, monkeypatch, claimed):
    console, actor, sid, attempt, calls, _ = setup_command(tmp_path, production_console, monkeypatch, storage="v1")
    aid = attempt["attempt_id"]
    if claimed:
        claim(console, snapshot_id=sid, attempt_id=aid)
    before = stored_attempts(console, sid)
    store = console.workflow_document_store
    original = console._processing_command_envelope

    def without_marker(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pop("processing_storage", None)
        return result

    monkeypatch.setattr(console, "_processing_command_envelope", without_marker)
    monkeypatch.setattr(store, "source_input", lambda *_: pytest.fail("unowned stored source read"))
    monkeypatch.setattr(console, "_verified_source_bytes", lambda *_: pytest.fail("unowned source read"))
    with pytest.raises(ConsoleError, match="processing_command_conflict"):
        console.reextract_unpublished(actor_id=actor, snapshot_id=sid, _attempt_id=aid,
                                      _claim_token="obsolete" if claimed else None)
    assert not calls
    assert stored_attempts(console, sid) == before


@pytest.mark.parametrize("without_marker", [pytest.param(False, id=pytest.HIDDEN_PARAM), True])
def test_old_worker_cannot_activate_after_claim_changes_after_final_validation(
        tmp_path, production_console, monkeypatch, without_marker):
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    if without_marker:
        from src.vorming import reextraction_v1
        activate = reextraction_v1._activate

        def activate_without_marker(console, source, *args, **kwargs):
            source.envelope.pop("processing_storage", None)
            return activate(console, source, *args, **kwargs)

        monkeypatch.setattr(reextraction_v1, "_activate", activate_without_marker)
    original = console._fragments_and_spec
    stolen = []
    def prepared(*args, **kwargs):
        result = original(*args, **kwargs)
        with console.workflow_document_store._connect() as con:
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,token}','\"new-owner\"'::jsonb) WHERE attempt_id=%s",
                (attempt['attempt_id'],))
        stolen.append(True)
        return result
    monkeypatch.setattr(console, '_fragments_and_spec', prepared)
    with pytest.raises(ConsoleError, match='processing_command_conflict'):
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert stolen == [True] and len(calls) == 3
    assert console.snapshot_objects(sid) == []
    assert stored_attempts(console, sid)[0]['state'] == 'running'
    assert stored_attempts(console, sid)[0]['dispatch']['token'] == 'new-owner'


def test_late_expired_worker_failure_requeues_instead_of_ending_command(tmp_path, production_console, monkeypatch):
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    first = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,lease_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    console._record_processing_failure(sid, attempt['attempt_id'], ConsoleError('processing_worker_lease_expired'),
        claim_token=first['dispatch']['token'])
    final = stored_attempts(console, sid)[0]
    assert final['state'] == 'running' and final['dispatch']['state'] == 'pending'
    assert claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id']) is not None


def test_source_selection_reads_show_waiting_and_blocked_without_mutation(tmp_path, production_console, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.production_support import application_for
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    # No lifespan startup: this specifically exercises readonly HTTP routes.
    client = TestClient(application_for(console), base_url='https://testserver')
    assert client.post('/login', data={'username':'researcher.d54','password':'d54-secret'}, follow_redirects=False).status_code == 303
    before = deepcopy(console._processing_history_envelope(sid))
    response = client.get('/source-selection', params={'document':sid})
    assert response.status_code == 200
    assert 'wacht op uitvoering' not in response.text and 'lopende verwerking' in response.text
    assert '<button class="btn-primary">Hervatten</button>' not in response.text
    assert console._processing_history_envelope(sid) == before and calls == []
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    assert pending(console) == []
    before = deepcopy(console._processing_history_envelope(sid))
    for params in ({}, {'document':sid}):
        response = client.get('/source-selection', params=params)
        assert response.status_code == 200
        assert 'Vormingsproblemen' not in response.text and 'Bekijk status bouwopdrachten' in response.text
    assert console._processing_history_envelope(sid) == before and calls == []


def test_shutdown_signal_hands_over_after_commit_without_failing_command(tmp_path, production_console, monkeypatch):
    from threading import Event
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    stop = Event()
    original = __import__('src.vorming.formation_checkpoint_v1', fromlist=['TaskCheckpointWriter']).TaskCheckpointWriter.commit_task
    def committed(writer, **kwargs):
        original(writer, **kwargs)
        stop.set()
    monkeypatch.setattr('src.vorming.formation_checkpoint_v1.TaskCheckpointWriter.commit_task', committed)
    receipt = console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt, _dispatch_stop=stop)
    assert receipt['snapshot_id'] == sid
    assert len(calls) == 1
    stored = stored_attempts(console, sid)[0]
    assert stored['state'] == 'running' and stored['dispatch']['state'] == 'pending'
    assert len(pending(console)) == 1


def test_revocation_during_running_worker_prevents_next_call_and_activation(tmp_path, production_console, monkeypatch):
    from src.vorming.formation_checkpoint_v1 import TaskCheckpointWriter
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    original = TaskCheckpointWriter.commit_task
    def committed(writer, **kwargs):
        original(writer, **kwargs)
        with console.workflow_document_store._connect() as con:
            con.execute('UPDATE workflow.accounts SET roles=ARRAY[\'publisher\']::text[] WHERE account_id=%s', (actor,))
    monkeypatch.setattr(TaskCheckpointWriter, 'commit_task', committed)
    with pytest.raises(ConsoleError, match='researcher_role_required'):
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert len(calls) == 1 and console.snapshot_objects(sid) == []
    stored = stored_attempts(console, sid)[0]
    assert stored['dispatch']['state'] == 'blocked' and stored['error_code'] == 'researcher_role_required'
    with console.workflow_document_store._connect() as con:
        assert con.execute('SELECT count(*) AS n FROM workflow.formation_task_results WHERE attempt_id=%s',
                           (attempt['attempt_id'],)).fetchone()['n'] == 1


def test_worker_task_allowance_cannot_outlive_lease(tmp_path, production_console, monkeypatch):
    import time
    from datetime import datetime
    from src.vorming.formation_checkpoint_v1 import TaskCheckpointWriter
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    seen = []
    def inspect_deadline(**kwargs):
        active = kwargs['attempt']
        lease_left = (datetime.fromisoformat(active['dispatch']['lease_expires_at'])-now()).total_seconds()
        hard_left = (datetime.fromisoformat(active['expires_at'])-now()).total_seconds()
        assert 0 < kwargs['deadline']-time.monotonic() <= hard_left+.1
        allowed = TaskCheckpointWriter(console, sid, active).before_task()
        assert 0 < allowed <= lease_left-4
        seen.append(True)
    monkeypatch.setattr(console, '_execute_source_attempt', inspect_deadline)
    console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert seen == [True] and calls == []


def test_live_worker_renews_lease_during_long_preparation_without_extending_deadline(tmp_path, production_console, monkeypatch):
    from datetime import datetime
    from threading import Event
    from src.vorming import worker_handover_v1 as handover
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    monkeypatch.setattr('src.vorming.worker_handover_v1.HEARTBEAT_SECONDS', .05)
    renewed = Event()
    original_renew = handover.renew
    def observed_renew(*args, **kwargs):
        result = original_renew(*args, **kwargs)
        if result:
            renewed.set()
        return result
    monkeypatch.setattr(handover,'renew',observed_renew)
    original = console._fragments_and_spec
    def long_preparation(*args, **kwargs):
        initial_lease = now()+timedelta(seconds=30)
        # The live heartbeat uses document -> attempt locks. The fixture must
        # use the same owner; direct attempt UPDATE locks in reverse via its trigger.
        with handover.locked(console, sid, attempt['attempt_id']) as (_, _, _, active):
            active['dispatch']['lease_expires_at'] = initial_lease.isoformat()
        # Await a real committed heartbeat, rather than assuming CI can renew
        # and read PostgreSQL inside an artificial half-second lease.
        renewed.clear()
        assert renewed.wait(10), 'worker did not commit a lease heartbeat during preparation'
        stored = stored_attempts(console, sid)[0]
        assert datetime.fromisoformat(stored['dispatch']['lease_expires_at']) > initial_lease
        assert stored['dispatch']['heartbeat_at']
        assert stored['expires_at'] == attempt['expires_at']
        return original(*args, **kwargs)
    monkeypatch.setattr(console, '_fragments_and_spec', long_preparation)
    console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert len(calls) == 3
    final = stored_attempts(console, sid)[0]
    assert final['state'] == 'succeeded' and final['expires_at'] == attempt['expires_at']
    assert not any(t.name == 'source-worker-lease' and t.is_alive() for t in __import__('threading').enumerate())


def test_heartbeat_cannot_revive_expired_or_replaced_claim(tmp_path, production_console, monkeypatch):
    from src.vorming.worker_handover_v1 import renew
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    first = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,lease_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    assert not renew(console, sid, first)
    assert pending(console)
    second = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    before = deepcopy(stored_attempts(console, sid)[0])
    assert not renew(console, sid, first)
    after = stored_attempts(console, sid)[0]
    assert after == before  # Even record_version must remain unchanged for the stale heartbeat.
    assert second['dispatch']['token'] == after['dispatch']['token']


def test_handover_does_not_restart_initial_and_recovery_passes(tmp_path, production_console, monkeypatch):
    def rejected(text):
        if text == 'Gebruik geen zalf.':
            raise ConsoleError('pre_review_llm_response_invalid')
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch, request_hook=rejected)
    monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.WORKER_SECONDS', 0)
    console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert calls == ['Gebruik geen zalf.', 'Controleer dagelijks de huid.']
    monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.WORKER_SECONDS', 240)
    console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
    assert calls.count('Gebruik geen zalf.') == 2, 'Worker transfer must not renew the one initial + one recovery policy'
    assert calls.count('Controleer dagelijks de huid.') == calls.count('Was dagelijks de handen.') == 1
    candidates = [o for o in console.snapshot_objects(sid) if o.get('proposed_object_type') == 'recommendation']
    assert {o['content']['clean_text'] for o in candidates} == {'Controleer dagelijks de huid.', 'Was dagelijks de handen.'}
    assert console.processing_status(sid)['formation_incomplete']
    assert 'source_formation_incomplete' in console.publication_readiness(sid)['blockers']
    assert not console.publication_readiness(sid)['publish_allowed']


def test_late_import_does_not_capture_a_temporary_test_clock():
    import subprocess
    import sys
    script = '''
from datetime import datetime, timezone
import src.vorming.processing_retry_v1 as clock
actual = clock.now
clock.now = lambda: datetime(2000, 1, 1, tzinfo=timezone.utc)
import src.vorming.formation_checkpoint_v1 as checkpoints
import src.vorming.worker_handover_v1 as workers
clock.now = actual
assert abs((checkpoints.now()-actual()).total_seconds()) < 1
assert abs((workers.now()-actual()).total_seconds()) < 1
'''
    completed = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=20)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize('path', ['discovery', 'claim', 'heartbeat', 'execution'])
@pytest.mark.parametrize('progress', [False, True])
def test_budget_stop_counts_the_same_on_every_worker_path(tmp_path, production_console, monkeypatch, path, progress):
    from src.vorming.processing_retry_v1 import _retry_budget_attempts
    from src.vorming.worker_handover_v1 import renew
    console, actor, sid, attempt, calls, bind = setup_command(tmp_path, production_console, monkeypatch)
    if progress:
        monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.WORKER_SECONDS', 0)
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)
        assert len(calls) == 1
    claimed = None
    if path in {'heartbeat', 'execution'}:
        claimed = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    with console.workflow_document_store._connect() as con:
        results = con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE attempt_id=%s',
            (attempt['attempt_id'],)).fetchall()
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("UPDATE workflow.processing_attempts SET payload=jsonb_set(payload,'{dispatch,budget_expires_at}',%s::jsonb) WHERE attempt_id=%s",
            (json.dumps((now()-timedelta(seconds=1)).isoformat()), attempt['attempt_id']))
    if path == 'discovery':
        assert pending(console) == []
    elif path == 'claim':
        with pytest.raises(ConsoleError, match='source_task_budget_exhausted'):
            claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
    elif path == 'heartbeat':
        assert not renew(console, sid, claimed)
    else:
        console._record_processing_failure(sid, attempt['attempt_id'], ConsoleError('source_task_budget_exhausted'),
            claim_token=claimed['dispatch']['token'])
    final = stored_attempts(console, sid)[0]
    assert final['state'] == 'incomplete_budget'
    assert final['stop_reason'] == 'budget_exhausted'
    assert final['formation_progress_made'] is progress
    assert len(_retry_budget_attempts([final])) == (0 if progress else 1)
    assert final['dispatch']['state'] == 'blocked' and final['dispatch']['blocked_reason'] == 'source_task_budget_exhausted'
    assert final['expires_at'] == attempt['expires_at']
    assert len(calls) == (1 if progress else 0)
    assert console.snapshot_objects(sid) == []
    with console.workflow_document_store._connect() as con:
        assert con.execute('SELECT result_hash,payload FROM workflow.formation_task_results WHERE attempt_id=%s',
            (attempt['attempt_id'],)).fetchall() == results


@pytest.mark.parametrize('broken_log', [False, True])
def test_heartbeat_distinguishes_retry_recovery_and_lease_loss(monkeypatch, caplog, broken_log):
    from threading import Event
    from src.vorming import worker_handover_v1 as handover

    lost = Event()
    renewals = []
    monkeypatch.setattr('src.vorming.processing_trace_v1.monotonic', lambda: len(renewals) * 30)

    def renew(console, sid, attempt):
        renewals.append(sid)
        if len(renewals) in {1, 2, 4}:
            raise ConnectionError('private connection details')
        if len(renewals) == 3:
            return True
        lost.set()
        return False

    if broken_log:
        def unavailable(*args, **kwargs):
            raise OSError('private telemetry failure')
        monkeypatch.setattr(handover.LOG, 'warning', unavailable)
        monkeypatch.setattr(handover.LOG, 'info', unavailable)
    monkeypatch.setattr(handover, 'renew', renew)
    monkeypatch.setattr(handover, 'HEARTBEAT_SECONDS', .001)
    attempt = {'attempt_id': 'pa_' + '1' * 32, 'dispatch': {'version': 'source-dispatch-v3'}}
    with caplog.at_level('INFO', logger=handover.__name__):
        with handover.worker_execution(None, console=None, sid='private source', attempt=attempt):
            assert lost.wait(5)
    assert len(renewals) == 5
    if broken_log:
        return
    messages = [m for m in caplog.messages if m.startswith('source_worker_lease_')]
    assert [m.split()[0] for m in messages] == [
        'source_worker_lease_renewal_failed', 'source_worker_lease_renewal_failed',
        'source_worker_lease_renewal_recovered', 'source_worker_lease_renewal_failed',
        'source_worker_lease_lost',
    ]
    assert 'consecutive_failures=2' in messages[1] and 'seconds_since_success=unknown' in messages[1]
    assert 'consecutive_failures=1' in messages[3] and 'seconds_since_success=30' in messages[3]
    assert 'private' not in caplog.text


def test_checkpoint_requires_evidence_storage(tmp_path, production_console, monkeypatch):
    console, _, sid, attempt, calls, _ = setup_command(tmp_path, production_console, monkeypatch, storage='v1')
    before = stored_attempts(console, sid)
    monkeypatch.setattr('src.workflows.formation_evidence_v1.available', lambda con: False)
    with pytest.raises(ConsoleError, match='formation_evidence_storage_required'):
        console._diagnostic_writer(sid, attempt['attempt_id'])
    assert stored_attempts(console, sid) == before
    assert not calls


@pytest.mark.parametrize("storage_pair", [pytest.param((1, "task-v1"), id="v1")])
def test_partial_task_write_preserves_ingest_observations(tmp_path, production_console, monkeypatch, storage_pair):
    from src.workflows.formation_task_store_v1 import FormationTaskStore

    console, _, sid, *_ = setup_command(tmp_path, production_console, monkeypatch, reserve=False)
    header = console.workflow_document_store.get_envelope(sid)
    assert (header["_document_inputs"]["layout"], header["processing_storage"]) == storage_pair
    store = console.workflow_document_store
    times = {"started_at": "2026-10-25T10:00:00Z", "finished_at": "2026-10-25T10:01:00Z"}
    first = dict(times, attempt_id="first", command_id="ingest", kind="ingest", state="succeeded")
    later = dict(first, attempt_id="later", command_id="retry", kind="retry",
                 started_at="2026-10-25T10:02:00Z", state="running", finished_at=None)
    with store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        FormationTaskStore.save_attempts(con, sid, [first])
        FormationTaskStore.save_attempts(con, sid, [later])
        summary = con.execute("SELECT payload FROM workflow.processing_document_summaries WHERE snapshot_id=%s",
                              (sid,)).fetchone()["payload"]
    assert summary["processing_attempts"][0]["attempt_id"] == "later"
    assert summary["ingest_observations"] == [times]


@pytest.mark.parametrize("storage_pair", [pytest.param((1, "task-v1"), id="v1")])
def test_worker_reads_compact_attempt_except_at_checkpoint(tmp_path, production_console, monkeypatch, storage_pair):
    from src.workflows.formation_task_store_v1 import FormationTaskStore

    console, _, sid, attempt, *_ = setup_command(tmp_path, production_console, monkeypatch)
    header = console.workflow_document_store.get_envelope(sid)
    assert (header["_document_inputs"]["layout"], header["processing_storage"]) == storage_pair
    store = console.workflow_document_store
    tasks = FormationTaskStore(store)
    aid = attempt["attempt_id"]
    with store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        con.execute("""UPDATE workflow.processing_attempts
                       SET payload=jsonb_set(payload,'{diagnostic,archive_only}','true')
                       WHERE attempt_id=%s""", (aid,))
    for selected in (None, aid):
        compact = tasks.native_attempt(sid, selected)
        assert compact["attempt_id"] == aid and compact["dispatch"] == attempt["dispatch"]
        assert "archive_only" not in compact["diagnostic"]
    assert tasks.native_attempt(sid, aid, for_checkpoint=True)["diagnostic"]["archive_only"] is True


@pytest.mark.parametrize("damage", ["missing", "stale"])
def test_invalid_compact_attempt_never_falls_back_to_archive(tmp_path, production_console, monkeypatch, damage):
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    console, _, sid, attempt, *_ = setup_command(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    aid = attempt["attempt_id"]
    with store._connect() as con:
        # Simulate a pre-index row or interrupted backfill in this disposable database.
        con.execute("ALTER TABLE workflow.processing_attempt_inputs DISABLE TRIGGER guard_processing_attempt_input")
        if damage == "missing":
            con.execute("DELETE FROM workflow.processing_attempt_inputs WHERE attempt_id=%s", (aid,))
        else:
            con.execute("UPDATE workflow.processing_attempt_inputs SET record_version=record_version+1 WHERE attempt_id=%s", (aid,))
        con.execute("ALTER TABLE workflow.processing_attempt_inputs ENABLE TRIGGER guard_processing_attempt_input")
    tasks = FormationTaskStore(store)
    with pytest.raises(ConsoleError, match="document_inputs_attempt_index_incomplete"):
        tasks.native_attempt(sid, aid)
    assert tasks.native_attempt(sid, aid, for_checkpoint=True)["attempt_id"] == aid

    later = dict(attempt, attempt_id="other", command_id="other", kind="retry")
    with pytest.raises(WorkflowDocumentStoreError, match="document_inputs_attempt_index_incomplete"):
        with store._connect() as con:
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            FormationTaskStore.save_attempts(con, sid, [later])
    assert tasks.native_attempt(sid, "other") is None
