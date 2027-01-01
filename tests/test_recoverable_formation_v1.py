"""Formation failure isolation, restart, targeted recovery and publication gates.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery version-compat
# release-control-evidence: beschikbaarheid toegang kwaliteit metrics slop releasebewijs
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from tests.ko_review_fixture_support import affirmative_assessment
from copy import deepcopy
import json

import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming.pre_review_semantic_v1 import bind_pre_review_semantic_processing
from src.vorming.recoverable_formation_v1 import prepare, incomplete
from src.vorming.source_accountability_v1 import evidence_of
from tests.test_recommendation_context_v3 import response_for, source
from tests.test_recommendation_coverage_v1 import FIRST, SECOND
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401


def system(tmp_path, *, broken=True, make_console=None, containers=False, broken_first=False, production_console):
    make_console = make_console or (lambda: production_console(processing_binder=lambda console: None,
        root=tmp_path, source_store=tmp_path/'sources', runtime=tmp_path/'runtime'))
    state = make_console()
    accounts = {row['username']: row for row in state.list_accounts()}
    author = accounts.get('author') or state.create_account(username='author', password='strong-test-password', roles=('researcher',))
    reviewer = accounts.get('reviewer') or state.create_account(username='reviewer', password='strong-test-password', roles=('reviewer', 'publisher'))
    calls = []
    mode = {'broken': broken, 'dependency_failure': False}
    def provider(_url, _headers, payload, _timeout):
        calls.append(payload)
        data = json.loads(payload['input'][1]['content'])
        target = SECOND if data.get('selection_targets') else FIRST
        if mode.get('pause'):
            entered, release = mode['pause']
            entered.set()
            assert release.wait(10)
        if mode['dependency_failure']:
            raise ConsoleError('pre_review_llm_connection_failed')
        proposal = response_for(payload, target)
        if containers and target == FIRST:
            context = next(b for b in data['source_blocks'] + data['evidence_blocks'] if b['text'] == 'Bij volwassenen.')
            proposal['objects'][0]['context_evidence'] = [{'role': 'scope', 'span': {
                'block_id': context['block_id'], 'literal': context['text'], 'occurrence': 0}, 'unresolved_reason': None}]
        if mode['broken'] and target == SECOND or broken_first and target == FIRST:
            proposal['objects'][0]['field_evidence']['recommended_action']['span']['literal'] = 'invented'
        return {'id': f'call-{len(calls)}', 'status': 'completed', 'output': [
            {'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(proposal)}]}]}
    def bind(state):
        bind_pre_review_semantic_processing(state, environ={'METIS_PASSAGE_FORMATION_MODE': 'semantic-source-bound-v3',
            'METIS_LLM_API_KEY': 'fixture', 'METIS_LLM_MODEL': 'fixture'}, post_json=provider)
    bind(state)
    extra = '<p>Versie: 1</p><p>Bij volwassenen.</p>' if containers else ''
    receipt = state.ingest(actor_id=author['account_id'], filename='test.html',
        data=f'<html><body><h1>Aanbevelingen</h1>{extra}<p>{FIRST}</p><p>{SECOND}</p></body></html>'.encode(),
        content_type='text/html', ingest_kind='new', title='Test ' + tmp_path.name, version='1.0', date='2026-10-05',
        live_url='', class_='richtlijn', family='test', named_reviewers=[reviewer['account_id']])
    return state, receipt['snapshot_id'], author['account_id'], reviewer['account_id'], calls, mode, make_console, bind


def partial_story(tmp_path, make_console=None, *, production_console):
    state, sid, actor, reviewer, calls, mode, make, bind = system(tmp_path, make_console=make_console, production_console=production_console)
    before = state.snapshot_objects(sid)
    first = next(o for o in before if o['content']['clean_text'] == FIRST)
    assert first['metadata']['admission']['gate_result'] == 'allowed'
    assert any(evidence_of(o).get('text') == SECOND for o in before)
    processing = state.processing_status(sid)
    assert processing['state'] == 'succeeded'
    assert processing['formation_state'] == 'pending'
    assert processing['formation_incomplete']
    assert processing['resume_allowed']
    assert processing['formation_progress']['pending_task_count'] > 0
    assert 'source_formation_incomplete' in state.publication_readiness(sid)['blockers']
    assert not state.publication_readiness(sid)['publish_allowed']

    restarted = make(); bind(restarted)
    assert restarted.snapshot_objects(sid) == before
    assert incomplete(restarted._processing_history_envelope(sid))
    revision = restarted.objects_revision(sid)
    mode['broken'] = False
    command = dict(actor_id=actor, snapshot_id=sid, command_id='resume-1', expected_revision=revision)
    restarted.resume_formation(**command)
    assert len(calls) == 3  # no new primary call
    request = json.loads(calls[-1]['input'][1]['content'])
    assert [b['text'] for b in request['source_blocks']] == [SECOND]
    current = restarted.snapshot_objects(sid)
    assert next(o for o in current if o['object_id'] == first['object_id']) == first
    assert len([o for o in current if o.get('proposed_object_type') == 'recommendation']) == 2
    assert not incomplete(restarted._processing_history_envelope(sid))
    processing = restarted.processing_status(sid)
    assert processing['formation_state'] == 'complete'
    assert processing['formation_progress']['pending_task_count'] == 0
    resume_attempt = restarted._processing_history_envelope(sid)['processing_attempts'][-1]
    assert resume_attempt['kind'] == 'resume'
    assert resume_attempt['state'] == 'succeeded'
    assert resume_attempt['formation_progress_made'] is True
    assert 'source_formation_incomplete' not in restarted.publication_readiness(sid)['blockers']
    assert not restarted.publication_readiness(sid)['publish_allowed']  # reviews still required
    final = make(); bind(final)
    assert final.snapshot_objects(sid) == current
    assert final.resume_formation(**command)['snapshot_id'] == sid
    assert len(calls) == 3
    # Existing review authority remains exact; recovery cannot replace it.
    final.review_object(actor_id=reviewer, snapshot_id=sid, object_id=first['object_id'],
                        decision='approve', confirmed_object_type='recommendation',
                        recommendation_direction='for', recommendation_strength_level='not_stated', assessment=affirmative_assessment(), evidence_not_applicable=True)
    with pytest.raises(ConsoleError, match='pre_review_retry_existing_work'):
        final.resume_formation(**{**command, 'command_id': 'resume-reviewed',
                                'expected_revision': final.objects_revision(sid)})




def test_review_points_to_problems_with_or_without_candidate(tmp_path, monkeypatch, *, production_app, production_console):
    from fastapi.testclient import TestClient
    from src.operations_console_app import COOKIE
    # With no usable candidate the native writer records failure without activation.
    empty = production_console(root=tmp_path / 'empty', processing_binder=lambda console: None, isolated=True)
    with pytest.raises(ConsoleError, match='source_formation_incomplete'):
        system(tmp_path, broken_first=True, production_console=production_console, make_console=lambda: empty)
    row, = empty.list_envelopes()
    failed_sid = row['snapshot_id']
    assert empty.snapshot_objects(failed_sid) == []
    attempt, = empty._processing_history_envelope(failed_sid)['processing_attempts']
    assert attempt['state'] == 'failed'
    assert attempt['error_code'] == 'source_formation_incomplete'
    assert not empty.publication_readiness(failed_sid)['publish_allowed']

    # An independent candidate still exposes the open formation problem in review.
    state, sid, *_ = system(tmp_path / 'partial', production_console=production_console)
    assert incomplete(state._processing_history_envelope(sid))
    client = TestClient(production_app(state))
    client.cookies.set(COOKIE, state.authenticate('reviewer', 'strong-test-password')['token'])
    page = client.get('/review', params={'document': sid, 'task': 'contextual'}).text
    assert 'data-formation-incomplete' in page and 'Kennisvorming onvolledig' in page
    assert f'/tree?document={sid}' in page
    # The current-state projection decides, not the stored flag alone.
    real_status = state.processing_status
    for change in ({'formation_incomplete': False},):
        state.processing_status = lambda snapshot_id, change=change, **kwargs: {**real_status(snapshot_id, **kwargs), **change}
        assert 'data-formation-incomplete' not in client.get('/review', params={'document': sid, 'task': 'contextual'}).text
    state.processing_status = real_status


def test_processing_status_projects_progress_for_pre_v10_bounded_evidence(tmp_path, monkeypatch, *, production_console):
    state, sid, _, _, _, _, make, bind = system(tmp_path, production_console=production_console)
    restarted = make()
    bind(restarted)
    # Omit derived progress at the read boundary without rewriting sealed evidence.
    original = restarted._processing_envelope
    checked = []

    def without_progress(snapshot_id, **options):
        envelope = deepcopy(original(snapshot_id, **options))
        provider = envelope['semantic_replay']['provider_evidence']
        provider.pop('formation_progress', None)
        provider.pop('formation_state', None)
        checked.append(snapshot_id)
        return envelope

    monkeypatch.setattr(restarted, '_processing_envelope', without_progress)
    processing = restarted.processing_status(sid)
    assert checked == [sid]
    assert processing['formation_state'] == 'pending'
    assert processing['formation_progress']['planned_task_count'] > 0
    assert processing['formation_progress']['pending_task_count'] > 0


def test_http_recovery_and_export_are_authorized_and_explicit(tmp_path, *, production_app, production_console):
    state, sid, actor, reviewer, calls, mode, _, _ = system(tmp_path, production_console=production_console)
    from fastapi.testclient import TestClient
    from src.operations_console_app import create_console_app, COOKIE
    from src.vorming.processing_evidence_export_v1 import processing_evidence_tables
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    store = FormationTaskStore(state.workflow_document_store)
    tables, _ = processing_evidence_tables(snapshot_id=sid, revision=state.objects_revision(sid),
        envelope=state._processing_history_envelope(sid), diagnostic_reader=store.diagnostic, input_resolver=store.resolve_input, objects=state.snapshot_objects(sid))
    assert tables['formation_findings'][0]['reason_code'] == 'semantic_evidence_literal_not_found'
    assert tables['formation_findings'][0]['evidence_kind'] == 'rejected_producer_proposal_not_approved_knowledge'
    assert len(tables['formation_progress']) == 1
    assert tables['formation_progress'][0]['formation_state'] == 'pending'
    assert tables['formation_progress'][0]['pending_task_count'] > 0
    client = TestClient(production_app(state))
    command = {'snapshot_id': sid, 'command_id': 'http-resume', 'expected_revision': state.objects_revision(sid)}
    assert client.post('/tree/resume-formation', data=command, follow_redirects=False).status_code == 404
    assert len(calls) == 2
    client.cookies.set(COOKIE, state.authenticate('author', 'strong-test-password')['token'])
    page = client.get('/inzicht/document', params={'document': sid})
    assert 'Bewijs en downloads' in page.text
    assert 'Verwerkingsspoor (JSON)' in page.text
    assert 'action="/tree/resume-formation"' not in page.text
    mode['broken'] = False
    response = client.post('/tree/resume-formation', data=command, follow_redirects=False)
    assert response.status_code == 404
    assert len(calls) == 2
    from tests.test_review_formation_problems import execute
    execute(state, sid, actor, command['command_id'])
    assert len(calls) == 3


def test_recover_review_publish_restart_and_published_projection(tmp_path, complete_postgres, *, production_console):
    from src.publication.durable_publication_console_v1 import DurablePublicationConsole
    from src.product_api_v1 import create_product_app
    from src.usage_ledger_v1 import UsageLedger
    from fastapi.testclient import TestClient
    from tests.test_product_api_v1 import paths, registry, headers
    from tests.test_durable_publication_console_v1 import MemorySourceStore
    from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
    durable, source_store = PostgresCanonicalPublicationStore(complete_postgres), MemorySourceStore()
    def make():
        return production_console(processing_binder=lambda console: None, root=tmp_path, source_store=tmp_path/'sources', runtime=tmp_path/'runtime',
            immutable_source_store=source_store, canonical_publication_store=durable)
    state, sid, actor, reviewer, calls, mode, _, bind = system(tmp_path, make_console=make, containers=True, production_console=production_console)
    def product_client():
        ps = paths(tmp_path)
        return TestClient(create_product_app('real', paths=ps, tenant_registry=registry(docs=('*',)),
            canonical_publication_store=durable, immutable_source_store=source_store,
            usage_ledger=UsageLedger(ps.usage_db), api_access_mode='legacy'))
    api = product_client()
    candidate_id = next(obj['object_id'] for obj in state.snapshot_objects(sid)
                        if obj.get('proposed_object_type') == 'recommendation')
    assert api.get('/v1/knowledge/' + candidate_id, headers=headers()).status_code == 404
    assert state._projection_from_authority() == []
    assert state.publish(actor_id=reviewer, snapshot_id=sid)['status'] == 'BLOCKED'
    mode['broken'] = False
    state.resume_formation(actor_id=actor, snapshot_id=sid, command_id='recover', expected_revision=state.objects_revision(sid))
    for obj in state.snapshot_objects(sid):
        if obj.get('proposed_object_type') == 'recommendation':
            state.review_object(actor_id=reviewer, snapshot_id=sid, object_id=obj['object_id'],
                decision='approve', confirmed_object_type='recommendation', recommendation_direction='for',
                recommendation_strength_level='not_stated', assessment=affirmative_assessment(), evidence_not_applicable=True)
    assert state.publication_readiness(sid)['publication_ready']
    assert state.publish(actor_id=reviewer, snapshot_id=sid)['status'] == 'PASS'
    projection = state._projection_from_authority()
    assert len(projection) == 2
    served = api.get('/v1/knowledge/' + candidate_id, headers=headers())
    assert served.status_code == 200
    assert 'Bij volwassenen.' in json.dumps(served.json())
    containers = state.snapshot_containers(sid)
    assert {r['usage']['kind'] for r in containers['source']} == {'document_information', 'linked_context'}
    assert all(r['usage']['accounted'] for r in containers['source'])
    for r in containers['source']:
        assert api.get('/v1/knowledge/' + r['record']['object_id'], headers=headers()).status_code == 404
    restarted = make(); bind(restarted)
    assert restarted._projection_from_authority() == projection
    after_restart = product_client().get('/v1/knowledge/' + candidate_id, headers=headers())
    assert after_restart.status_code == 200
    assert {k: v for k, v in after_restart.json().items() if k != 'request_id'} == {
        k: v for k, v in served.json().items() if k != 'request_id'}
    assert not restarted.processing_status(sid)['resume_allowed']
    with pytest.raises(ConsoleError, match='pre_review_retry_existing_work'):
        restarted.resume_formation(actor_id=actor, snapshot_id=sid, command_id='published',
                                   expected_revision=restarted.objects_revision(sid))


def test_partial_restart_targeted_recovery_duplicate_and_review_guard(tmp_path, *, production_console):
    partial_story(tmp_path, production_console=production_console)


def test_postgres_partial_restart_targeted_recovery(workflow_postgres, tmp_path, *, production_console):
    from tests.test_review_batch_atomic_postgres import _console
    partial_story(tmp_path, lambda: production_console(root=tmp_path, processing_binder=lambda console: None), production_console=production_console)


def test_recovery_stale_permission_failure_and_no_silent_completion(tmp_path, *, production_console):
    state, sid, actor, reviewer, calls, mode, _, _ = system(tmp_path, production_console=production_console)
    before = state.snapshot_objects(sid)
    revision = state.objects_revision(sid)
    with pytest.raises(ConsoleError, match='snapshot_object_write_conflict'):
        state.resume_formation(actor_id=actor, snapshot_id=sid, command_id='stale', expected_revision='stale')
    outsider = state.create_account(username='outsider', password='strong-test-password', roles=('reviewer',))
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        state.resume_formation(actor_id=outsider['account_id'], snapshot_id=sid, command_id='outsider', expected_revision=revision)
    assert len(calls) == 2
    mode['dependency_failure'] = True
    state.resume_formation(actor_id=actor, snapshot_id=sid, command_id='provider-failed', expected_revision=revision)
    assert state.snapshot_objects(sid) == before
    assert incomplete(state._processing_history_envelope(sid))
    assert not state.publication_readiness(sid)['publish_allowed']


def test_failed_activation_retains_previous_bundle_and_can_restart(tmp_path, monkeypatch, *, production_console):
    state, sid, actor, _, calls, mode, make, bind = system(tmp_path, production_console=production_console)
    before = state.snapshot_objects(sid)
    revision = state.objects_revision(sid)
    original = state._commit_prepared_store
    def fail(**kwargs):
        if kwargs.get('objects'):
            raise RuntimeError('injected durable activation failure')
        return original(**kwargs)
    monkeypatch.setattr(state, '_commit_prepared_store', fail)
    mode['broken'] = False
    with pytest.raises(RuntimeError, match='injected durable'):
        state.resume_formation(actor_id=actor, snapshot_id=sid, command_id='commit-failed', expected_revision=revision)
    assert state.snapshot_objects(sid) == before
    restarted = make(); bind(restarted)
    assert restarted.snapshot_objects(sid) == before
    assert restarted._processing_history_envelope(sid)['processing_attempts'][-1]['state'] == 'failed'
    assert incomplete(restarted._processing_history_envelope(sid))


def test_concurrent_resume_cannot_overwrite_active_attempt(tmp_path, *, production_console):
    from threading import Event, Thread
    state, sid, actor, _, calls, mode, _, _ = system(tmp_path, production_console=production_console)
    revision = state.objects_revision(sid)
    entered, release = Event(), Event()
    mode.update(broken=False, pause=(entered, release))
    outcomes = []
    def work():
        try:
            outcomes.append(state.resume_formation(actor_id=actor, snapshot_id=sid,
                command_id='one', expected_revision=revision))
        except BaseException as error:
            outcomes.append(error)
    thread = Thread(target=work); thread.start()
    try:
        assert entered.wait(10)
        for command_id in ('one', 'two'):
            with pytest.raises(ConsoleError, match='processing_attempt_in_progress'):
                state.resume_formation(actor_id=actor, snapshot_id=sid, command_id=command_id,
                                       expected_revision=revision)
    finally:
        release.set(); thread.join(15)
    assert len(outcomes) == 1 and isinstance(outcomes[0], dict), outcomes
    assert len(calls) == 3


def test_invalid_candidate_quarantines_related_candidate_not_independent_one():
    texts = [FIRST, SECOND, 'Bespreek de omstandigheden']
    fragments = [{**source(t)[0], 'fragment_id': str(i), 'fragment_hash': str(i)} for i, t in enumerate(texts)]
    from src.vorming.semantic_passage_v1 import semantic_source_blocks
    blocks = semantic_source_blocks(fragments)
    payload = {'input': [{'role': 'developer', 'content': ''}, {'role': 'user', 'content': json.dumps({'source_blocks': blocks, 'evidence_blocks': blocks})}]}
    objects = [response_for(payload, t)['objects'][0] for t in texts]
    objects[0]['field_evidence']['recommended_action']['span']['literal'] = 'invented'
    proposal = {'objects': objects, 'relations': [{'source_spans': objects[1]['spans'],
        'target_spans': objects[0]['spans'], 'evidence_spans': objects[1]['spans'], 'relation_type': 'applies_if'}],
        'source_assessments': [], 'abstain_reason': None}
    data = {'fragments': fragments, 'evidence_fragments': fragments, 'document_id': 'doc',
            'allowed_candidate_block_ids': {b['block_id'] for b in blocks}, 'field_contract_v3': True}
    result, evidence = prepare(proposal, blocks=blocks, evidence_blocks=blocks, validator_input=data)
    assert result['objects'][0]['spans'][0]['block_id'] == blocks[2]['block_id']
    assert len(result['objects']) == 1 and not result['relations']
    assert {r['reason_code'] for r in evidence['rejections']} == {'semantic_evidence_literal_not_found', 'semantic_dependency_rejected'}
    rejected_by_reason = {r['reason_code']: r for r in evidence['rejections']}
    assert rejected_by_reason['semantic_evidence_literal_not_found']['proposed_object_type'] == objects[0]['proposed_object_type']
    located = rejected_by_reason['semantic_evidence_literal_not_found']['spans']
    assert located[0]['block_id'] == objects[0]['spans'][0]['block_id']
    assert type(located[0]['start']) is int and type(located[0]['end']) is int
    assert 'literal' not in located[0]
    assert rejected_by_reason['semantic_dependency_rejected']['proposed_object_type'] == objects[1]['proposed_object_type']


def _relation_case(texts):
    fragments = [{**source(t)[0], 'fragment_id': str(i), 'fragment_hash': str(i)} for i, t in enumerate(texts)]
    from src.vorming.semantic_passage_v1 import semantic_source_blocks
    blocks = semantic_source_blocks(fragments)
    payload = {'input': [{'role': 'developer', 'content': ''}, {'role': 'user', 'content': json.dumps({'source_blocks': blocks, 'evidence_blocks': blocks})}]}
    objects = [response_for(payload, t)['objects'][0] for t in texts]
    data = {'fragments': fragments, 'evidence_fragments': fragments, 'document_id': 'doc',
            'allowed_candidate_block_ids': {b['block_id'] for b in blocks}, 'field_contract_v3': True}

    def run(relations):
        proposal = {'objects': deepcopy(objects), 'relations': relations, 'source_assessments': [], 'abstain_reason': None}
        result, evidence = prepare(proposal, blocks=blocks, evidence_blocks=blocks, validator_input=data)
        kept = [o['spans'][0]['block_id'] for o in result['objects']]
        return kept, evidence['rejections']
    return objects, blocks, run


def _relation(source_obj, target_obj, *, evidence=None, target=None):
    return {'source_spans': deepcopy(source_obj['spans']), 'relation_type': 'applies_if',
            'target_spans': deepcopy(target if target is not None else target_obj['spans']),
            'evidence_spans': deepcopy(evidence if evidence is not None else source_obj['spans'])}


def _invented(spans):
    return [{**span, 'literal': 'invented'} for span in spans]


def test_relation_evidence_failure_quarantines_only_its_endpoints():
    # #909 / B5-b: exact endpoints, failing relation evidence. The relation and both endpoints
    # stay rejected; an object without a recorded dependency is retained.
    objects, blocks, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    assert run([_relation(objects[1], objects[0])])[0] == [b['block_id'] for b in blocks]
    kept, rejections = run([_relation(objects[1], objects[0], evidence=_invented(objects[1]['spans']))])
    assert kept == [blocks[2]['block_id']]
    by_kind = {(r['kind'], r['index']): r['reason_code'] for r in rejections}
    assert by_kind == {('relation', 0): 'semantic_evidence_literal_not_found',
                       ('object', 0): 'semantic_dependency_rejected',
                       ('object', 1): 'semantic_dependency_rejected'}


def test_unknown_relation_endpoint_still_quarantines_the_whole_call():
    # #909 / B5-b: an unknown endpoint cannot establish independence.
    objects, _, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    for relation in (_relation(objects[1], objects[0], target=_invented(objects[0]['spans'])),
                     _relation(objects[1], objects[0], target=[]),
                     _relation(objects[1], objects[1], evidence=_invented(objects[1]['spans']))):
        kept, rejections = run([relation])
        assert kept == []
        assert sorted(r['index'] for r in rejections if r['kind'] == 'object') == [0, 1, 2]
        assert all(r['reason_code'] == 'semantic_dependency_rejected' for r in rejections if r['kind'] == 'object')


def test_ambiguous_relation_endpoint_still_quarantines_the_whole_call():
    # #909 / B5-b: an endpoint shared by two candidates does not name one owner.
    objects, blocks, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    duplicate = deepcopy(objects[1])  # same selection, rejected on its own field evidence
    duplicate['field_evidence']['recommended_action']['span']['literal'] = 'invented'
    objects.append(duplicate)
    for relation in (_relation(objects[1], objects[0], evidence=_invented(objects[1]['spans'])),
                     _relation(objects[1], objects[1], evidence=_invented(objects[1]['spans']))):
        kept, _ = run([relation])
        assert kept == []


def _indexed(source, target, evidence):
    return {'source_object': source, 'relation_type': 'applies_if', 'target_object': target,
            'evidence_spans': deepcopy(evidence)}


def test_indexed_relation_names_its_endpoints_directly():
    # B5-h: endpoints by object index; no repeated span literal can miss an object.
    objects, blocks, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    kept, rejections = run([_indexed(1, 0, objects[1]['spans'])])
    assert kept == [b['block_id'] for b in blocks] and rejections == []
    kept, rejections = run([_indexed(1, 0, _invented(objects[1]['spans']))])
    assert kept == [blocks[2]['block_id']]
    assert sorted(r['index'] for r in rejections if r['kind'] == 'object') == [0, 1]


def test_indexed_relation_to_a_rejected_object_quarantines_only_its_endpoints():
    objects, blocks, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    objects[0]['field_evidence']['recommended_action']['span']['literal'] = 'invented'
    kept, rejections = run([_indexed(1, 0, objects[1]['spans'])])
    assert kept == [blocks[2]['block_id']]
    assert {(r['index'], r['reason_code']) for r in rejections if r['kind'] == 'object'} == {
        (0, 'semantic_evidence_literal_not_found'), (1, 'semantic_dependency_rejected')}


@pytest.mark.parametrize('source,target', [(1, 7), (1, 1), (-1, 0), (True, 0), ('1', 0)])
def test_unusable_relation_index_still_quarantines_the_whole_call(source, target):
    objects, _, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden'])
    kept, _ = run([_indexed(source, target, objects[1]['spans'])])
    assert kept == []


def test_v3_relation_schema_names_objects_by_index_and_v2_is_unchanged():
    from src.vorming.pre_review_semantic_v1 import _proposal_schema
    v3 = _proposal_schema(field_contract_v3=True)['properties']['relations']['items']
    assert v3['required'] == ['source_object', 'relation_type', 'target_object', 'evidence_spans']
    assert 'source_spans' not in v3['properties'] and v3['additionalProperties'] is False
    v2 = _proposal_schema(field_contract_v2=True)['properties']['relations']['items']
    assert v2['required'] == ['source_spans', 'relation_type', 'target_spans', 'evidence_spans']


def test_relation_evidence_failure_follows_transitive_dependants():
    # #909 / B5-b: obj2 depends on obj1 through a valid relation, so it follows obj1;
    # obj3 has no recorded dependency and is retained.
    objects, blocks, run = _relation_case([FIRST, SECOND, 'Bespreek de omstandigheden', 'Controleer de afspraken'])
    kept, rejections = run([_relation(objects[1], objects[0], evidence=_invented(objects[1]['spans'])),
                            _relation(objects[2], objects[1])])
    assert kept == [blocks[3]['block_id']]
    assert sorted(r['index'] for r in rejections if r['kind'] == 'object') == [0, 1, 2]


def test_source_assessment_diagnostic_span_does_not_close_pending():
    from src.vorming.recoverable_formation_v1 import pending_rejections
    span = {'block_id': 'b', 'start': 0, 'end': 4}
    evidence = {'formation': {'rejections': [{
        'kind': 'source_assessment',
        'reason_code': 'semantic_source_assessment_invalid',
        'spans': [],
        'evidence_span': span,
        'source_assessment_role': 'background',
    }]}, 'supplementary_calls': []}
    proposal = {'objects': [{'spans': [span]}], 'source_assessments': []}
    pending = pending_rejections(evidence, proposal)
    assert pending[0]['spans'] == []
    assert pending[0]['evidence_span'] == span


def test_conflicting_reselection_cannot_replace_primary_or_clear_itself():
    from src.vorming.recoverable_formation_v1 import restrict_supplement, pending_rejections
    primary = {'objects': [{'spans': [{'block_id': 'b', 'start': 0, 'end': 5}], 'context_evidence': []}],
               'relations': [], 'source_assessments': [], 'abstain_reason': None}
    supplement = deepcopy(primary)
    supplement['objects'][0]['context_evidence'] = [{'unresolved_reason': 'uncertain'}]
    # Include independent new work: the conflicting duplicate may not discard it.
    supplement['objects'].append({'spans': [{'block_id': 'c', 'start': 0, 'end': 5}], 'context_evidence': []})
    supplement['source_assessments'] = [{
        'span': {'block_id': 'd', 'start': 0, 'end': 5},
        'role': 'background',
        'reason': 'historical_context',
    }]
    retained, rejected = restrict_supplement(supplement, primary=primary,
        targets=[{'span': {'block_id': 'c', 'start': 0, 'end': 5}}])
    assert [o['spans'][0]['block_id'] for o in retained['objects']] == ['c']
    source_rejection = next(r for r in rejected if r['kind'] == 'source_assessment')
    assert source_rejection['source_assessment_role'] == 'background'
    evidence = {'formation': {'rejections': rejected}, 'supplementary_calls': []}
    assert pending_rejections(evidence, primary)[0]['requires_review']
    assert primary['objects'][0]['context_evidence'] == []


def test_object_outside_task_target_is_rejected_and_stays_pending():
    # #910: a task may not create candidates beyond its own target ranges.
    from src.vorming.recoverable_formation_v1 import restrict_supplement, pending_rejections
    def obj(block_id, start, end):
        return {'spans': [{'block_id': block_id, 'start': start, 'end': end}], 'context_evidence': []}
    outside, crossing, inside, dependent = obj('x', 0, 5), obj('t', 5, 15), obj('t', 0, 4), obj('t', 4, 5)
    supplement = {'objects': [outside, crossing, inside, dependent],
        'relations': [{'source_spans': dependent['spans'], 'target_spans': outside['spans'],
                       'evidence_spans': dependent['spans'], 'relation_type': 'applies_if'}],
        'source_assessments': [], 'abstain_reason': None}
    primary = {'objects': [], 'relations': [], 'source_assessments': [], 'abstain_reason': None}
    retained, rejected = restrict_supplement(supplement, primary=primary,
        targets=[{'span': {'block_id': 't', 'start': 0, 'end': 10}}])
    assert retained['objects'] == [inside] and not retained['relations']
    assert retained['abstain_reason'] is None
    by_spans = {json.dumps(r['spans']): r for r in rejected}
    assert len(by_spans) == len(rejected) == 3
    for rejected_obj in (outside, crossing):
        row = by_spans[json.dumps(rejected_obj['spans'])]
        assert row['reason_code'] == 'semantic_supplement_outside_target'
        assert row['kind'] == 'object' and not row['requires_review']
    assert by_spans[json.dumps(dependent['spans'])]['reason_code'] == 'semantic_dependency_rejected'
    # Rejection never closes source work: every rejected range remains pending.
    evidence = {'formation': {'rejections': rejected}, 'supplementary_calls': []}
    pending = pending_rejections(evidence, retained)
    assert sorted(json.dumps(r['spans']) for r in pending) == sorted(by_spans)
    assert supplement['objects'] == [outside, crossing, inside, dependent]


def test_producer_cannot_supply_approval_or_omit_unknown_failures():
    from src.vorming.semantic_passage_v1 import SemanticPassageError
    with pytest.raises(SemanticPassageError, match='semantic_proposal_invalid'):
        prepare({'objects': [], 'relations': [], 'approved': True}, blocks=[], evidence_blocks=[], validator_input={})
    assert incomplete({'semantic_replay': {'provider_evidence': {
        'formation_incomplete': True, 'pending_rejections': [{'spans': [], 'reason_code': 'unknown_scope'}]}}}, objects=[])



def test_manual_source_reset_blocks_resume_and_reextract(tmp_path, *, production_console):
    state, sid, actor, reviewer, calls, mode, make, bind = system(tmp_path, containers=True, production_console=production_console)
    assert state.processing_status(sid)['resume_allowed']
    from src.review.source_context_commands_v1 import confirm_source_context
    metadata = next(o for o in state.snapshot_objects(sid) if evidence_of(o).get('text') == 'Versie: 1')
    confirm_source_context(state, actor_id=reviewer, snapshot_id=sid, source_object_id=metadata['object_id'],
        role='reset', target_object_ids=[], reason='Bronbesluit opnieuw beoordelen', command_id='reset-metadata',
        expected_revision=state.objects_revision(sid))
    restarted = make(); bind(restarted)
    assert not restarted.processing_status(sid)['resume_allowed']
    with pytest.raises(ConsoleError, match='pre_review_retry_existing_work'):
        restarted.resume_formation(actor_id=actor, snapshot_id=sid, command_id='cannot-overwrite-reset',
            expected_revision=restarted.objects_revision(sid))
    with pytest.raises(ConsoleError, match='pre_review_retry_existing_work'):
        restarted.reextract_unpublished(actor_id=actor, snapshot_id=sid)
    assert len(calls) == 2
    assert not next(r for r in restarted.snapshot_containers(sid)['source'] if r['record']['object_id'] == metadata['object_id'])['usage']['accounted']
