"""Human corrections use the actual workflow/revision/review authorities.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: beschikbaarheid
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from uuid import uuid4

import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_v1 as annotation
from src.vorming import human_annotation_build_v1 as build
from tests.production_support import restart_production
from tests.test_human_annotation_build_postgres import saved_source, closing, open_document_check
from tests.test_human_annotation_postgres import anchor, command
from tests.ko_review_fixture_support import affirmative_assessment
from src.vorming.source_bound_fields_v3 import FIELDS


def execute_build(console, actor, sid):
    open_document_check(console, actor, sid)
    receipt = build.finalize(console, actor_id=actor,
        **closing(build.overview(console, actor_id=actor, snapshot_id=sid)))
    from src.vorming.worker_handover_v1 import native_attempt
    console.execute_source_selection(actor_id=actor, snapshot_id=sid,
        attempt=native_attempt(console, sid, receipt['attempt_id']))
    return receipt


def candidate(console, sid):
    return next(obj for obj in console.snapshot_objects(sid)
                if (obj.get('metadata') or {}).get('human_annotation'))


def correction_request(console, sid, original):
    view = annotation.overview(console, actor_id=console._envelope(sid)['uploader_account_id'], snapshot_id=sid)
    saved = next(e for e in view['entries'] if e['annotation_id'] == original['annotation_id'])
    return {**deepcopy(original), 'command_id': str(uuid4()),
        'expected_revision': saved['revision'], 'expected_generation': view['generation'],
        'expected_objects_revision': view['objects_revision']}


def approve(console, sid, oid, actor):
    from src.vorming.human_annotation_projection_v1 import has_literal_support
    obj = next(o for o in console.snapshot_objects(sid) if o['object_id'] == oid)
    console.review_object(actor_id=actor, snapshot_id=sid, object_id=oid,
        decision='approve', confirmed_object_type='explanation',
        assessment=affirmative_assessment(),
        evidence_not_applicable=not has_literal_support(obj, console.review_source_fragments(sid)))


def save_second_claim(console, actor, sid, *, with_evidence=True):
    from tests.test_human_annotation_postgres import prior_guideline_card
    view = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    core = anchor(view, 'De beoordeling')
    fields = {key: {'span': None, 'missing_reason': 'not_applicable'} for key in FIELDS}
    for field, text in [('subject_span', 'De beoordeling'), ('predicate_span', 'betreft'),
                        ('supported_object', 'volwassenen')]:
        start = core['quote'].index(text)
        fields[field] = {'span': {'block_id': core['block_id'], 'start': start, 'end': start + len(text)},
                         'missing_reason': None, 'quote': text}
    fields.update(type_evidence_spans={'core': True}, support_span={'core': True})
    ranges = [core]
    if with_evidence:
        ranges.append(anchor(view, 'Onderzoek', role='evidence', function='supported_by'))
    request = command(view, ranges=ranges, status='ready')
    request['selection'].update(object_type='explanation', evidence_not_applicable=not with_evidence,
                                field_evidence=fields)
    prior_guideline_card(console, actor, request)
    return request


@pytest.mark.parametrize('storage', ['legacy', 'v1'])
def test_original_annotation_corrects_evidence_without_losing_confirmed_type(
        production_console, tmp_path, monkeypatch, storage):
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', storage)
    if storage == 'v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, sid, original = saved_source(production_console, tmp_path,
        context_function='supported_by')
    first = execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    before = candidate(console, sid)
    console.confirm_object_type(actor_id=reviewer, snapshot_id=sid,
        object_id=before['object_id'], confirmed_object_type='explanation',
        expected_revision=console.objects_revision(sid))
    before = candidate(console, sid)
    correction = {**deepcopy(original), 'command_id': str(uuid4()),
        'expected_revision': 1, 'expected_generation': 1,
        'expected_objects_revision': console.objects_revision(sid)}
    evidence = next(a for a in correction['selection']['ranges'] if a['role'] == 'evidence')
    evidence['evidence_function'] = 'explains'
    saved = annotation.save(console, actor_id=reviewer, **correction)
    assert saved['revision'] == 2
    resumed = restart_production(console)
    assert annotation.save(resumed, actor_id=reviewer, **correction) == saved
    assert candidate(resumed, sid) == before  # input save never edits source text
    second = execute_build(resumed, reviewer, sid)
    after = candidate(restart_production(resumed), sid)
    assert second['seal_id'] != first['seal_id']
    assert after['object_id'] == before['object_id']
    assert after['object_version'] != before['object_version']
    assert after['confirmed_object_type'] == 'explanation'
    assert after['metadata']['human_annotation']['annotation_id'] == original['annotation_id']
    assert after['metadata']['human_annotation']['revision'] == 2
    assert after['metadata']['revision_lineage']['previous_object_version'] == before['object_version']
    assert after['governance']['validation_status'] == 'needs_review'
    assert not any(b['valid'] for b in resumed.object_review_bindings(sid))


def test_postactivation_save_requires_exact_object_frontier(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path)
    execute_build(console, actor, sid)
    correction = {**deepcopy(original), 'command_id': str(uuid4()),
        'expected_revision': 1, 'expected_generation': 1,
        'expected_objects_revision': 'stale-frontier'}
    correction['selection']['status'] = 'draft'
    with pytest.raises(ConsoleError, match='annotation_objects_stale'):
        annotation.save(console, actor_id=actor, **correction)
    assert annotation.overview(console, actor_id=actor, snapshot_id=sid)['generation'] == 1


def test_pending_correction_revokes_only_affected_review_and_cannot_reapprove_old_version(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    second = save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    objects = {o['metadata']['human_annotation']['annotation_id']: o for o in console.snapshot_objects(sid)
               if (o.get('metadata') or {}).get('human_annotation')}
    first_id, second_id = objects[original['annotation_id']]['object_id'], objects[second['annotation_id']]['object_id']
    for oid in (first_id, second_id):
        approve(console, sid, oid, reviewer)
    untouched = next(o for o in console.snapshot_objects(sid) if o['object_id'] == second_id)
    kept_bindings = [b for b in console.object_review_bindings(sid) if b['object_id'] == second_id]
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    saved = annotation.save(console, actor_id=reviewer, **request)
    assert saved['revision'] == 2
    resumed = restart_production(console)
    assert not any(b['valid'] for b in resumed.object_review_bindings(sid) if b['object_id'] == first_id)
    assert [b for b in resumed.object_review_bindings(sid) if b['object_id'] == second_id] == kept_bindings
    with pytest.raises(ConsoleError, match='annotation_correction_pending'):
        approve(resumed, sid, first_id, reviewer)
    execute_build(resumed, reviewer, sid)
    latest = restart_production(resumed)
    assert next(o for o in latest.snapshot_objects(sid) if o['object_id'] == second_id) == untouched
    assert [b for b in latest.object_review_bindings(sid) if b['object_id'] == second_id] == kept_bindings
    assert candidate(latest, sid)['object_version'] != objects[original['annotation_id']]['object_version']


def test_repeated_unchanged_save_after_activation_preserves_version_and_approval(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    before = console.snapshot_objects(sid, include_blocked=True)
    bindings = console.object_review_bindings(sid)
    result = annotation.save(console, actor_id=reviewer, **correction_request(console, sid, original))
    assert result['revision'] == 1 and result['generation'] == 1
    assert console.snapshot_objects(sid, include_blocked=True) == before
    assert console.object_review_bindings(sid) == bindings


def test_core_change_keeps_explicit_identity_and_historical_human_evidence(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    first = execute_build(console, actor, sid)
    before = candidate(console, sid)
    request = correction_request(console, sid, original)
    view = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    extra = anchor(view, 'Alleen')
    request['selection']['ranges'].insert(1, extra)
    annotation.save(console, actor_id=actor, **request)
    execute_build(console, actor, sid)
    after = candidate(console, sid)
    assert after['object_id'] == before['object_id']
    assert after['object_version'] != before['object_version']
    assert after['content']['clean_text'] == 'De kwetsbare huid verklaart de pijn. Alleen bij klachten.'
    assert before in console.snapshot_objects(sid, include_blocked=True)
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    with console.workflow_document_store._connect() as con:
        refs = [r['proof_id'] for r in con.execute('SELECT proof_id FROM workflow.formation_evidence_roots WHERE snapshot_id=%s', (sid,)).fetchall()]
    store = FormationTaskStore(console.workflow_document_store)
    proofs = [store.read_formation_evidence({'layout':2, 'proof_id':ref}, envelope=console._envelope(sid)) for ref in refs]
    assert len(proofs) == 2
    assert any(proof['header']['capture']['annotation_seal_id'] == first['seal_id'] for proof in proofs)


@pytest.mark.parametrize('storage', ['legacy', 'v1'])
def test_corrected_human_history_restores_exactly_in_empty_database(production_console, tmp_path, monkeypatch, storage):
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', storage)
    if storage == 'v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    for function in ('explains', 'supported_by'):
        request = correction_request(console, sid, original)
        next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = function
        annotation.save(console, actor_id=actor, **request)
        execute_build(console, actor, sid)
        approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    unchanged = annotation.save(console, actor_id=reviewer, **correction_request(console, sid, original))
    assert unchanged['unchanged'] is True
    from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
    from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
    from tests.postgres_support import database, install_schema
    from tests.production_support import production_application
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config))
    state = adapter.export_state()
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        target.restore_state(state)
        restored = production_application(console.root, config, runtime=console.runtime,
            source_store=console.source_store).state.operations_kernel
        assert target.export_state()['formation_recovery'] == state['formation_recovery']
        assert restored.snapshot_objects(sid, include_blocked=True) == console.snapshot_objects(sid, include_blocked=True)
        assert restored.object_review_bindings(sid) == console.object_review_bindings(sid)
        assert annotation.overview(restored, actor_id=actor, snapshot_id=sid) == annotation.overview(console, actor_id=actor, snapshot_id=sid)


def test_duplicate_concurrent_corrections_and_real_transaction_rollback(production_console, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda c: annotation.save(c, actor_id=reviewer, **request), [console, restart_production(console)]))
    assert results[0] == results[1]
    with pytest.raises(ConsoleError, match='annotation_objects_stale|annotation_write_conflict'):
        annotation.save(restart_production(console), actor_id=reviewer, **{**request, 'command_id': str(uuid4())})
    execute_build(console, reviewer, sid)
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    before = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    bindings = console.object_review_bindings(sid)
    request = correction_request(console, sid, original)
    request['selection']['status'] = 'draft'
    commit = console._commit_prepared_store
    def failed_commit(**kwargs):
        result = commit(**kwargs)
        # Real SQL exception after nested writes, before the save owner's commit.
        with console.workflow_document_store._connect() as con:
            con.execute('SELECT 1/0')
        return result
    monkeypatch.setattr(console, '_commit_prepared_store', failed_commit)
    import psycopg
    with pytest.raises(psycopg.Error):
        annotation.save(console, actor_id=reviewer, **request)
    resumed = restart_production(console)
    assert annotation.overview(resumed, actor_id=actor, snapshot_id=sid) == before
    assert resumed.object_review_bindings(sid) == bindings


@pytest.mark.parametrize('option', ['uploader_sole', 'one_other'])
def test_correct_review_publish_serving_and_published_immutability(production_console, tmp_path, option):
    from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore, _complete_review
    console, actor, sid, original = saved_source(production_console, tmp_path, review_option=option,
        source_status='established', context_function='supported_by', immutable_source_store=MemorySourceStore())
    chosen = deepcopy(console._envelope(sid)['review_configuration'])
    execute_build(console, actor, sid)
    reviewer = actor if option == 'uploader_sole' else chosen['reviewers'][0]
    _complete_review(console, {'reviewer': {'account_id': reviewer}}, {'snapshot_id': sid})
    assert console.publication_readiness(sid)['publication_ready']
    oid = candidate(console, sid)['object_id']
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=reviewer, **request)
    publisher = console.create_account(username='publisher', password='human-publish-secret', roles=('publisher',))
    refused = console.publish(actor_id=publisher['account_id'], snapshot_id=sid)
    assert refused['status'] == 'BLOCKED'
    resumed = restart_production(console)
    execute_build(resumed, reviewer, sid)
    assert resumed._envelope(sid)['review_configuration'] == chosen
    assert resumed.publish(actor_id=publisher['account_id'], snapshot_id=sid)['status'] == 'BLOCKED'
    approve(resumed, sid, oid, reviewer)
    readiness = resumed.publication_readiness(sid)
    assert readiness['publication_ready'], readiness['blockers']
    result = resumed.publish(actor_id=publisher['account_id'], snapshot_id=sid)
    from src.product_api_v1 import create_product_app
    from tests.test_product_api_v1 import paths, registry, headers
    from starlette.testclient import TestClient
    public = TestClient(create_product_app('real', paths=paths(tmp_path), tenant_registry=registry(docs=('*',)),
        canonical_publication_store=resumed.canonical_publication_store,
        immutable_source_store=resumed.immutable_source_store))
    response = public.get('/v1/knowledge/' + oid, headers=headers())
    assert response.status_code == 200
    assert response.json()['release']['release_id'] == result['release_id']
    assert 'Verklaart de uitspraak' in response.json()['content']
    frozen = resumed.snapshot_objects(sid, include_blocked=True)
    with pytest.raises(ConsoleError, match='published_working_revision_immutable'):
        annotation.save(resumed, actor_id=actor, **correction_request(resumed, sid, original))
    assert restart_production(resumed).snapshot_objects(sid, include_blocked=True) == frozen
    from src.settings.metis_mcp_queries_v1 import McpQueries
    status = McpQueries(restart_production(resumed), 'https://testserver').read(publisher,
        'get_publication_status', {'snapshot_id': sid})
    assert status['active_registry_object_count'] == result['published_items']


def test_current_incoming_dependency_loses_review_but_retains_confirmed_relation(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    second = save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    objects = {o['metadata']['human_annotation']['annotation_id']: o for o in console.snapshot_objects(sid)
               if (o.get('metadata') or {}).get('human_annotation')}
    first_id, second_id = objects[original['annotation_id']]['object_id'], objects[second['annotation_id']]['object_id']
    console.confirm_relations(actor_id=reviewer, snapshot_id=sid, object_id=second_id,
        relations=[{'relation_type':'supported_by', 'target_object_id':first_id}],
        expected_revision=console.objects_revision(sid))
    for oid in (first_id, second_id):
        approve(console, sid, oid, reviewer)
    prior = next(o for o in console.snapshot_objects(sid) if o['object_id'] == second_id)
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=reviewer, **request)
    assert not any(b['valid'] for b in console.object_review_bindings(sid) if b['object_id'] in {first_id, second_id})
    with pytest.raises(ConsoleError, match='annotation_correction_pending'):
        approve(console, sid, second_id, reviewer)
    execute_build(console, reviewer, sid)
    current = next(o for o in console.snapshot_objects(sid) if o['object_id'] == second_id)
    assert current['confirmed_relations'] == prior['confirmed_relations']
    assert current['object_version'] == prior['object_version']
    assert current['governance']['validation_status'] == 'needs_review'


@pytest.mark.parametrize('winner', ['correction', 'publication'])
def test_native_correction_publication_serializes_one_winner(production_console, tmp_path, winner):
    from concurrent.futures import ThreadPoolExecutor
    from src.workflows.workflow_transaction_v1 import workflow_transaction
    from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore, _complete_review
    console, actor, sid, original = saved_source(production_console, tmp_path, review_option='uploader_sole',
        source_status='established', context_function='supported_by', immutable_source_store=MemorySourceStore())
    execute_build(console, actor, sid)
    _complete_review(console, {'reviewer': {'account_id': actor}}, {'snapshot_id': sid})
    assert console.publication_readiness(sid)['publication_ready']
    publisher = console.create_account(username='publisher', password='human-publish-secret', roles=('publisher',))['account_id']
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    from tests.production_support import production_application
    other = production_application(console.root, console.workflow_document_store.config,
        runtime=tmp_path/'other-runtime', source_store=console.source_store,
        immutable_source_store=console.immutable_source_store).state.operations_kernel
    with ThreadPoolExecutor(1) as pool:
        with console._store_write_lock(), workflow_transaction(console.workflow_review_store) as con:
            console.workflow_review_store._lock_authorizations(con)
            console._lock_document_row(con, sid)
            if winner == 'correction':
                pending = pool.submit(other.publish, actor_id=publisher, snapshot_id=sid)
                annotation.save(console, actor_id=actor, **request)
            else:
                pending = pool.submit(annotation.save, other, actor_id=actor, **request)
                result = console.publish(actor_id=publisher, snapshot_id=sid)
                assert result['status'] != 'BLOCKED'
        if winner == 'correction':
            assert pending.result(timeout=15)['status'] == 'BLOCKED'
        else:
            with pytest.raises(ConsoleError, match='published_working_revision_immutable'):
                pending.result(timeout=15)
    latest = restart_production(console)
    assert latest.snapshot_is_published(sid) == (winner == 'publication')
    assert annotation.overview(latest, actor_id=actor, snapshot_id=sid)['generation'] == (1 if winner == 'publication' else 2)


def test_old_correction_writer_and_missing_revision_guard_fail_closed(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path)
    execute_build(console, actor, sid)
    before = console.snapshot_objects(sid, include_blocked=True)
    with pytest.raises(ConsoleError, match='annotation_source_owned'):
        console.correct_object(actor_id=actor, snapshot_id=sid, object_id=candidate(console, sid)['object_id'],
            patch={'reason':'old source writer', 'operations':[{'op':'set','path':'content.clean_text','value':'kwetsbare huid verklaart de pijn.'}]},
            expected_revision=console.objects_revision(sid))
    with console.workflow_document_store._connect() as con:
        con.execute('ALTER TABLE workflow.publish_authorizations DISABLE TRIGGER guard_annotation_pending_approval')
    request = correction_request(console, sid, original)
    request['selection']['status'] = 'draft'
    with pytest.raises(ConsoleError, match='annotation_revision_storage_not_ready'):
        annotation.save(console, actor_id=actor, **request)
    assert console.snapshot_objects(sid, include_blocked=True) == before


@pytest.mark.parametrize('function', ['supported_by', 'explains'])
def test_literal_evidence_is_reviewed_without_fabricating_an_evidence_object_or_na(production_console, tmp_path, function):
    console, actor, sid, _ = saved_source(production_console, tmp_path, context_function=function)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    obj = candidate(console, sid)
    assert console.object_review_bindings(sid) == []
    with pytest.raises(ConsoleError) as conflict:
        console.review_object(actor_id=reviewer, snapshot_id=sid, object_id=obj['object_id'],
            decision='approve', confirmed_object_type='explanation', assessment=affirmative_assessment(),
            evidence_not_applicable=True)
    assert conflict.value.code == 'supporting_evidence_choice_conflict'
    approve(console, sid, obj['object_id'], reviewer)
    own = [b for b in console.object_review_bindings(sid) if b['object_id'] == obj['object_id'] and b['valid']]
    assert len(own) == 1 and own[0]['supporting_evidence']['applicability'] == 'linked'
    assert len([o for o in console.snapshot_objects(sid) if (o.get('metadata') or {}).get('human_annotation')]) == 1


@pytest.mark.parametrize('option', ['two_others', 'uploader_and_other'])
def test_correction_preserves_required_independent_ingest_reviewers(production_console, tmp_path, option):
    from src.review.review_duty_v1 import review_stage, SECOND_REVIEW
    console, actor, sid, original = saved_source(production_console, tmp_path, review_option=option,
        four_eyes=True, context_function='supported_by')
    chosen = deepcopy(console._envelope(sid)['review_configuration'])
    policy = deepcopy(console._envelope(sid)['review_policy'])
    first = policy['primary']
    second = policy['assignments'][0]['reviewer_id']
    execute_build(console, actor, sid)
    from fastapi.testclient import TestClient
    from tests.production_support import application_for

    console.create_account(username='publisher', password='publish-fixture', roles=('publisher',))
    publisher = TestClient(application_for(console))
    assert publisher.post('/login', data={'username': 'publisher', 'password': 'publish-fixture'},
                          follow_redirects=False).status_code == 303

    def published_rows(oid):
        response = publisher.get('/publish', params={'document': sid})
        assert response.status_code == 200
        return f'data-publish-object="{oid}"' in response.text

    for cycle in range(2):
        obj = candidate(console, sid)
        approve(console, sid, obj['object_id'], first)
        obj = candidate(console, sid)
        assert review_stage(obj, review_path='richtlijn', bindings=console.object_review_bindings(sid),
                            fragments=console.review_source_fragments(sid)) == SECOND_REVIEW
        assert not published_rows(obj['object_id'])
        # The existing owner treats the same person's already exact judgment
        # as a replay. It must never count it as an independent second vote.
        console.approve_second_review(actor_id=first, snapshot_id=sid, object_id=obj['object_id'],
            assessment=affirmative_assessment())
        assert {b['reviewer_id'] for b in console.object_review_bindings(sid) if b['valid']} == {first}
        assert review_stage(candidate(console, sid), review_path='richtlijn', bindings=console.object_review_bindings(sid),
                            fragments=console.review_source_fragments(sid)) == SECOND_REVIEW
        console.approve_second_review(actor_id=second, snapshot_id=sid, object_id=obj['object_id'],
            assessment=affirmative_assessment())
        assert len({b['reviewer_id'] for b in console.object_review_bindings(sid) if b['valid']}) == 2
        assert published_rows(obj['object_id'])
        if cycle == 0:
            request = correction_request(console, sid, original)
            next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
            annotation.save(console, actor_id=actor, **request)
            assert not any(b['valid'] for b in console.object_review_bindings(sid))
            execute_build(console, actor, sid)
            assert not published_rows(obj['object_id'])
    assert console._envelope(sid)['review_configuration'] == chosen
    assert console._envelope(sid)['review_policy'] == policy


def test_preparing_correction_does_not_hold_shared_writer_or_source_read_lock(production_console, tmp_path, monkeypatch):
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=actor, **request)
    open_document_check(console, actor, sid)
    receipt = build.finalize(console, actor_id=actor, **closing(build.overview(console, actor_id=actor, snapshot_id=sid)))
    from src.vorming.worker_handover_v1 import native_attempt
    paused, resume = Event(), Event()
    prepare = FormationTaskStore._prepare_human_evidence
    def paused_prepare(*args, **kwargs):
        paused.set()
        if not resume.wait(15):
            raise AssertionError('preparation was not resumed')
        return prepare(*args, **kwargs)
    monkeypatch.setattr(FormationTaskStore, '_prepare_human_evidence', paused_prepare)
    other = restart_production(console)
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(console.execute_source_selection, actor_id=actor, snapshot_id=sid,
            attempt=native_attempt(console, sid, receipt['attempt_id']))
        try:
            assert paused.wait(10)
            read = pool.submit(annotation.overview, other, actor_id=actor, snapshot_id=sid)
            assert read.result(timeout=5)['generation'] == 2
            write = pool.submit(other.create_account, username='during-build', password='human-build-secret', roles=('researcher',))
            assert write.result(timeout=5)['account_id']
        finally:
            resume.set()
        task.result(timeout=15)


@pytest.mark.parametrize('corrupt_role', ['candidate', 'result'])
def test_forged_raw_or_applied_correction_proof_cannot_activate(production_console, tmp_path, monkeypatch, corrupt_role):
    import json
    from dataclasses import replace
    from src.integrity_kernel import stable_hash
    from src.workflows.processing_archives_v1 import encoded
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    request = correction_request(console, sid, original)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=actor, **request)
    before = console.snapshot_objects(sid, include_blocked=True)
    publish = FormationTaskStore.publish_formation_evidence
    def corrupt(store, envelope, prepared):
        members = []
        for role, key, digest, text in prepared.members:
            if role == corrupt_role:
                payload = json.loads(text)
                payload['content']['clean_text'] = 'Verzonnen uitspraak.'
                text, digest = encoded(payload), stable_hash(payload)
            members.append((role, key, digest, text))
        header = json.loads(prepared.header_text)
        header['manifest'] = [[role, key, digest] for role, key, digest, _ in members]
        return publish(store, envelope, replace(prepared, members=tuple(members), header_text=encoded(header)))
    monkeypatch.setattr(FormationTaskStore, 'publish_formation_evidence', corrupt)
    with pytest.raises(WorkflowDocumentStoreError, match='formation_evidence_preparation_changed'):
        execute_build(console, actor, sid)
    assert restart_production(console).snapshot_objects(sid, include_blocked=True) == before


def test_restore_cannot_resurrect_approval_for_pending_annotation(production_console, tmp_path):
    from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
    from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
    from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError
    from tests.postgres_support import database, install_schema
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    request = correction_request(console, sid, original)
    request['selection']['status'] = 'draft'
    annotation.save(console, actor_id=actor, **request)
    source = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config))
    archive = source.export_state()
    for row in archive['workflow_tables']['publish_authorizations']:
        row['valid'] = True
        row['authorization_payload']['valid'] = True
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        with pytest.raises(PublicationChainRecoveryError):
            target.restore_state(archive)
        assert target.export_state()['workflow_tables']['documents'] == []


def test_v11_human_proof_upgrade_preserves_absent_review_payload_without_invention(production_console, tmp_path):
    from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
    from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter, _upgrade_workflow_state
    from tests.test_d5_code_rollback_postgres import run_previous_annotation
    console, actor, sid, _ = saved_source(production_console, tmp_path, for_build=False)
    run_previous_annotation(console, tmp_path, """
from tests.test_human_annotation_review_postgres import execute_build

execute_build(console, actor, sid)
""", actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    approve(console, sid, candidate(console, sid)['object_id'], reviewer)
    state = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config)).export_state()
    old = deepcopy(state)
    old['workflow_recovery_version'] = 11
    old['formation_recovery']['version'] = 4
    del old['formation_recovery']['tables']['annotation_structure_confirmations']
    del old['formation_recovery']['tables']['annotation_section_coverage']
    del old['formation_recovery']['tables']['annotation_round_events']
    del old['formation_recovery']['tables']['annotation_document_context']
    for row in old['workflow_tables']['publish_authorizations']:
        del row['authorization_payload']
    upgraded = _upgrade_workflow_state(old)
    assert all(row['authorization_payload'] is None for row in upgraded['workflow_tables']['publish_authorizations'])
    assert upgraded['formation_recovery'] == state['formation_recovery']
    assert 'authorization_payload' not in old['workflow_tables']['publish_authorizations'][0]


def test_structural_dependency_does_not_revoke_an_unchanged_claim_review(production_console, tmp_path):
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    second = save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)['named_reviewers'][0]
    objects = {o['metadata']['human_annotation']['annotation_id']: o for o in console.snapshot_objects(sid)
               if (o.get('metadata') or {}).get('human_annotation')}
    first_id, second_id = objects[original['annotation_id']]['object_id'], objects[second['annotation_id']]['object_id']
    console.confirm_relations(actor_id=reviewer, snapshot_id=sid, object_id=first_id,
        relations=[{'relation_type':'parent', 'target_object_id':second_id}],
        expected_revision=console.objects_revision(sid))
    for oid in (first_id, second_id):
        approve(console, sid, oid, reviewer)
    first_binding = [b for b in console.object_review_bindings(sid) if b['object_id'] == first_id]
    request = correction_request(console, sid, second)
    next(a for a in request['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=reviewer, **request)
    assert [b for b in console.object_review_bindings(sid) if b['object_id'] == first_id] == first_binding
    execute_build(console, reviewer, sid)
    assert [b for b in console.object_review_bindings(sid) if b['object_id'] == first_id] == first_binding


@pytest.mark.parametrize('klasse,target', [('beslisboom','/annotations'), *[(klasse, '/annotations') for klasse in ('richtlijn', 'handreiking', 'artikel', 'transcript', 'podcast')]])
def test_upload_entry_follows_source_class(production_console, tmp_path, monkeypatch, klasse, target):
    import fitz
    from starlette.testclient import TestClient
    from tests.production_support import application_for
    from tests.semantic_fixture_support import bind_fixture_selections
    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    console.create_account(username='tree-author', password='tree-author-secret', roles=('researcher','reviewer'))
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72,72), 'Brontekst voor menselijke annotatie.')
        data = pdf.tobytes()
    if klasse == 'beslisboom':
        from tests.test_decision_graph_chain import source_pdf
        data = source_pdf()
    with TestClient(application_for(console)) as client:
        client.post('/login', data={'username':'tree-author', 'password':'tree-author-secret'})
        response = client.post('/ingest', data={'ingest_kind':'new','title':'Bron',
            'version':'1.0','date':'2026-11-09','class_':klasse,'family':'test',
            'review_mode':'choice','review_option':'uploader_sole'},
            files={'file':('source.pdf', data, 'application/pdf')},
            follow_redirects=False)
        assert response.status_code == 303, response.text
        assert response.headers['location'].startswith(target+'?document=')
        page = client.get(response.headers['location'])
        assert page.status_code == 200
        assert 'action="/source-selection/start"' not in page.text
        assert 'Bron openen voor annotatie' in page.text
        from urllib.parse import parse_qs, urlsplit
        sid = parse_qs(urlsplit(response.headers['location']).query)['document'][0]
        command = {'document':sid, 'expected_revision':console.objects_revision(sid), 'command_id':'direct-start'}
        if klasse == 'beslisboom':
            from unittest.mock import Mock
            reservation = Mock(wraps=console.reserve_source_selection)
            monkeypatch.setattr(console, 'reserve_source_selection', reservation)
            for _ in range(2):
                redirected = client.post('/source-selection/start', data=command, follow_redirects=False)
                assert redirected.status_code == 303
                assert redirected.headers['location'] == f'/annotations?document={sid}'
            reservation.assert_not_called()
            assert not console._processing_history_envelope(sid).get('processing_attempts')
        else:
            before = console.workflow_document_store.get_envelope(sid)
            for _ in range(2):
                assert client.post('/source-selection/start', data=command, follow_redirects=False).status_code == 404
            assert client.get('/source-selection', params={'document':sid,'task':'disposition'}).status_code == 404
            assert client.get('/source-selection/progress', params={'snapshot':sid}).json() == {'rows':[]}
            assert console.workflow_document_store.get_envelope(sid) == before
            assert not console.snapshot_objects(sid)
            with console.workflow_document_store._connect() as con:
                assert con.execute('SELECT count(*) AS n FROM workflow.processing_attempts WHERE snapshot_id=%s', (sid,)).fetchone()['n'] == 0



@pytest.mark.parametrize("object_cutover", [False, True])
def test_full_http_upload_pause_correction_build_review_publish_api_mcp_chain(
    production_console, tmp_path, object_cutover,
):
    from time import monotonic, sleep
    from urllib.parse import urlsplit, parse_qs
    from starlette.testclient import TestClient
    from tests.production_support import application_for
    from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore
    from tests.test_ko_new_pages import compact_submission
    from tests.test_formation_repair_workplace import form_data
    console = production_console(root=tmp_path, immutable_source_store=MemorySourceStore())
    actor = console.create_account(username='http-human', password='http-human-secret', roles=('researcher','reviewer'))['account_id']
    publisher = console.create_account(username='publisher', password='http-publish-secret', roles=('publisher',))
    html = ('<html><body><p>De kwetsbare huid verklaart de pijn.</p><p>Alleen bij klachten.</p>'
            '<p>Onderzoek beschrijft dit verband.</p><p>De beoordeling betreft volwassenen.</p></body></html>')
    def login(client):
        assert client.post('/login', data={'username':'http-human','password':'http-human-secret'}, follow_redirects=False).status_code == 303
    with TestClient(application_for(console)) as client:
        login(client)
        uploaded = client.post('/ingest', data={'ingest_kind':'new','title':'Volledige menselijke HTTP-keten',
            'version':'1.0','date':'2026-11-08','class_':'artikel','family':'test','review_mode':'choice',
            'review_option':'uploader_sole','source_status':'established'}, files={'file':('human.html',html.encode(),'text/html')})
        assert uploaded.status_code == 200, uploaded.text
        assert urlsplit(str(uploaded.url)).path == '/annotations'
        assert 'Bron openen voor annotatie' in uploaded.text
        sid = parse_qs(urlsplit(str(uploaded.url)).query)['document'][0]
        workplace = client.get(str(uploaded.url))
        assert workplace.status_code == 200, workplace.text
        assert 'Bron openen voor annotatie' in workplace.text
        # #1168: the Vorming card offers Annoteren instead of the old link.
        card = client.get('/source-selection', params={'document':sid})
        assert card.status_code == 200, card.text
        assert '>Annoteren</button>' in card.text
        for response in (workplace, card):
            assert 'action="/source-selection/start"' not in response.text
        with console.workflow_document_store._connect() as con:
            assert con.execute('SELECT count(*) AS n FROM workflow.processing_attempts WHERE snapshot_id=%s', (sid,)).fetchone()['n'] == 0
            assert con.execute('SELECT count(*) AS n FROM workflow.annotation_sets WHERE snapshot_id=%s', (sid,)).fetchone()['n'] == 0
        assert console.snapshot_objects(sid, include_blocked=True) == []
        opened = client.post('/annotations/source', data={'document':sid,'command_id':'chain-source-open',
                                                          'expected_revision':console.objects_revision(sid)})
        assert opened.status_code == 200
        # The HTTP command reserves durable preparation; the worker exposes the
        # pinned source asynchronously before the human begins selecting text.
        from time import monotonic, sleep
        deadline = monotonic()+5
        while True:
            source_response = client.get('/annotations/api', params={'document':sid})
            if source_response.status_code == 200:
                break
            assert monotonic() < deadline, source_response.text
            sleep(.05)
        view = source_response.json()
        core = anchor(view, 'De kwetsbare')
        condition = anchor(view, 'Alleen', role='condition')
        fields = {key:{'span':None,'missing_reason':'not_applicable'} for key in FIELDS}
        for field, selected, text in [('subject_span',core,'De kwetsbare huid'), ('predicate_span',core,'verklaart'),
                ('supported_object',core,'de pijn'), ('condition_span',condition,condition['quote'])]:
            start = selected['quote'].index(text)
            fields[field] = {'span':{'block_id':selected['block_id'],'start':start,'end':start+len(text)},'missing_reason':None,'quote':text}
        fields.update(type_evidence_spans={'core':True},support_span={'core':True})
        request = command(view, ranges=[core,condition,anchor(view,'Onderzoek',role='evidence',function='supported_by'),
            anchor(view,'De beoordeling',role='context')], status='ready')
        request['selection'].update(object_type='explanation', evidence_not_applicable=False,field_evidence=fields)
        saved = client.post('/annotations/api', json=request)
        assert saved.status_code == 200, saved.text
    resumed = restart_production(console)
    with TestClient(application_for(resumed)) as client:
        login(client)
        assert client.get('/annotations/api',params={'document':sid}).json()['entries'][0]['annotation_id'] == request['annotation_id']
        confirmation = client.get('/annotations', params={'document':sid})
        assert client.post('/annotations/structure', data=form_data(confirmation, '/annotations/structure')).status_code == 200
        workspace = client.get('/annotations', params={'document':sid})
        assert client.post('/annotations/round', data=form_data(workspace, '/annotations/round')).status_code == 200
        for cycle in range(2):
            page = client.get('/annotations', params={'document': sid, 'overview': 'true'})
            assert page.status_code == 200 and 'Alleen bij klachten.' in page.text
            closed = client.post('/annotations/finalize', data=form_data(page, '/annotations/finalize'))
            assert closed.status_code == 200, closed.text
            attempt = parse_qs(urlsplit(str(closed.url)).query)['attempt'][0]
            deadline = monotonic()+10
            while monotonic()<deadline:
                state = client.get('/annotations/build/api',params={'document':sid,'attempt':attempt}).json()
                if state['state'] != 'running':
                    break
                sleep(.05)
            assert state['state'] == 'succeeded', state
            if cycle == 0:
                corrected = correction_request(resumed, sid, request)
                next(a for a in corrected['selection']['ranges'] if a['role']=='evidence')['evidence_function'] = 'explains'
                assert client.post('/annotations/api',json=corrected).status_code == 200
        obj = candidate(resumed, sid)
        review = client.get('/review', params={'document':sid,'object':obj['object_id']})
        assert review.status_code == 200 and 'Verklaart de uitspraak' in review.text
        judgment = compact_submission(review)
        judgment.pop('evidence_not_applicable')
        saved = client.post('/review', data=judgment)
        assert saved.status_code == 200 and 'data-review-receipt' in saved.text
        assert 'data-ko-assessment-form' not in client.get('/review',params={'document':sid,'object':obj['object_id']}).text
    readiness = resumed.publication_readiness(sid)
    assert readiness['publication_ready'], readiness['blockers']
    if object_cutover:
        import json
        import re

        from tests.production_support import production_application
        from tests.test_publish_knowledge_object_postgres import AZURE_ORIGIN, SOURCE, _selection, _session

        source_hash = resumed._envelope(sid)["sha256"]
        resumed = production_application(
            resumed.root, resumed.workflow_document_store.config, azure=True,
            immutable_source_store=resumed.immutable_source_store,
            processing_binder=resumed._metis_test_processing_binder,
            environment={"METIS_KO_RELEASE_SOURCES": json.dumps({source_hash: SOURCE})},
        ).state.operations_kernel
        client = _session(resumed, "publisher", "http-publish-secret", origin=AZURE_ORIGIN)
        old = client.post("/publish", data={"snapshot_id": sid, "publish_confirmed": "yes"})
        assert old.status_code == 405
        selected = _selection(client, sid, obj["object_id"], label="Productie")
        committed = client.post("/publish/knowledge-object", data=selected)
        assert committed.status_code == 200 and 'Kennisobject vrijgegeven' in committed.text, committed.text
        release_id = re.search(r'data-ko-release="([^"]+)"', committed.text)[1]
        published_count = 1
    else:
        release = resumed.publish(actor_id=publisher["account_id"], snapshot_id=sid)
        release_id, published_count = release["release_id"], release["published_items"]
    from src.product_api_v1 import create_product_app
    from tests.test_product_api_v1 import paths, registry, headers
    public = TestClient(create_product_app('real', paths=paths(tmp_path), tenant_registry=registry(docs=('*',)),
        canonical_publication_store=resumed.canonical_publication_store,immutable_source_store=resumed.immutable_source_store))
    result = public.get('/v1/knowledge/'+obj['object_id'],headers=headers())
    assert result.status_code == 200 and result.json()['release']['release_id'] == release_id
    assert 'Verklaart de uitspraak' in result.json()['content']
    from src.settings.metis_mcp_queries_v1 import McpQueries
    queries = McpQueries(restart_production(resumed), 'https://testserver')
    status = queries.read(publisher, 'get_publication_status', {'snapshot_id':sid})
    assert status['active_registry_object_count'] == published_count
    passages = queries.read(publisher, 'get_passages', {'snapshot_id':sid,'object_id':obj['object_id']})
    assert passages['items'][0]['object_version'] == candidate(resumed, sid)['object_version']


def test_source_policy_is_pinned_and_legacy_seals_keep_their_original_output(production_console, tmp_path):
    from src.vorming.human_annotation_materialisation_v1 import build_objects
    from src.vorming.source_accountability_v1 import evidence_of, is_source_record, VERSION, CONTAINERS_VERSION
    console, actor, sid, _ = saved_source(production_console, tmp_path, context_function='supported_by')
    receipt = execute_build(console, actor, sid)
    with console.workflow_document_store._connect() as con:
        seal = con.execute('SELECT payload FROM workflow.annotation_seals WHERE seal_id=%s', (receipt['seal_id'],)).fetchone()['payload']
        entries = con.execute('SELECT v.annotation_id,v.revision,v.payload,v.payload_hash FROM workflow.annotation_heads h JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision) WHERE h.snapshot_id=%s ORDER BY h.position', (sid,)).fetchall()
    fragments = console.review_source_fragments(sid)
    current = build_objects(seal, entries, fragments=fragments)
    assert {evidence_of(o)['version'] for o in current if is_source_record(o)} == {CONTAINERS_VERSION}
    legacy = deepcopy(seal)
    legacy.pop('source_accountability_version')
    original = build_objects(legacy, entries, fragments=fragments)
    assert {evidence_of(o)['version'] for o in original if is_source_record(o)} == {VERSION}
    assert build_objects(legacy, entries, fragments=fragments) == original
    assert [o['content'] for o in original] == [o['content'] for o in current]
    invalid = {**seal, 'source_accountability_version':'unknown-policy'}
    with pytest.raises(ValueError, match='annotation_source_policy_invalid'):
        build_objects(invalid, entries, fragments=fragments)


@pytest.mark.parametrize('heading_use', ['source', 'context'])
def test_confirmed_heading_and_explicit_source_use_after_build(tmp_path, production_console, production_app, heading_use):
    from fastapi.testclient import TestClient
    from src.publication.publication_readiness_v1 import source_passage_closure
    from src.vorming.source_accountability_v1 import is_source_record

    console, actor, sid, claim = saved_source(production_console, tmp_path, for_build=False,
        heading='<h1>Werkwijze</h1><p>Uitgever Metis.</p>')
    scope = dict(actor_id=actor, snapshot_id=sid)
    view = annotation.overview(console, **scope)
    metadata = command(view, ranges=[anchor(view, 'Uitgever')], status='ready')
    metadata['selection'].update(object_type=None, disposition={'role': 'metadata', 'reason': 'document_metadata'})
    annotation.save(console, actor_id=actor, **metadata)
    view = annotation.overview(console, **scope)
    if heading_use == 'context':
        claim.update(expected_generation=view['generation'], expected_revision=1, command_id=str(uuid4()))
        claim['selection']['ranges'].append(anchor(view, 'Werkwijze', role='context'))
        annotation.save(console, actor_id=actor, **claim)
    else:
        heading = command(view, ranges=[anchor(view, 'Werkwijze')], status='ready')
        heading['selection'].update(object_type=None, disposition={'role': 'structure', 'reason': 'document_structure'})
        annotation.save(console, actor_id=actor, **heading)

    execute_build(console, actor, sid)
    objects = console.snapshot_objects(sid, include_blocked=True)
    record, = [obj for obj in objects if is_source_record(obj)]
    assert record['content']['clean_text'] == 'Uitgever Metis.'
    assert not any(obj['content']['clean_text'] == 'Werkwijze' for obj in objects)
    assert record['object_id'] in source_passage_closure(objects)['unresolved_source_passage_ids']
    with TestClient(production_app(console), base_url='https://testserver') as client:
        assert client.post('/login', data={'username': 'reviewer', 'password': 'human-build-secret'}).status_code == 200
        # The open source row belongs to source handling, not to the reviewer's knowledge objects.
        page = client.get('/review', params={'document': sid, 'task': 'disposition'}, follow_redirects=False)
        assert page.status_code == 200 and record['object_id'] in page.text and 'Uitgever Metis.' in page.text
        page = client.get('/review', params={'document': sid, 'task': 'inventory'}, follow_redirects=False)
        assert page.status_code == 200 and record['object_id'] not in page.text
        assert client.get('/review', params={'document': sid, 'task': 'structure'}, follow_redirects=False).status_code == 404
    assert console.snapshot_objects(sid, include_blocked=True) == objects


@pytest.mark.parametrize('mode', ['legacy', 'compact'])
def test_review_hides_only_object_waiting_for_rebuild(production_app, production_console, tmp_path, monkeypatch, mode):
    from fastapi.testclient import TestClient

    monkeypatch.setenv('CONSOLE_REVIEW_CARD_READS', mode)
    console, actor, snapshot, original = saved_source(
        production_console, tmp_path, review_option='uploader_sole', context_function='supported_by')
    other = save_second_claim(console, actor, snapshot)
    execute_build(console, actor, snapshot)

    def built_objects():
        return {row['metadata']['human_annotation']['annotation_id']: row
                for row in console.snapshot_objects(snapshot)
                if (row.get('metadata') or {}).get('human_annotation')}

    before = built_objects()
    affected = before[original['annotation_id']]
    untouched = before[other['annotation_id']]
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': 'builder', 'password': 'human-build-secret'}).status_code == 200

    def inventory():
        response = client.get('/review', params={'document': snapshot, 'task': 'inventory'})
        assert response.status_code == 200
        return response.text

    def marker(obj):
        return f'data-passage-id="{obj["object_id"]}"'

    initial_review = inventory()
    assert all(marker(obj) in initial_review for obj in (affected, untouched))
    assert client.get('/mijn-werk/status').json()['review'] == 2

    correction = correction_request(console, snapshot, original)
    next(row for row in correction['selection']['ranges'] if row['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=actor, **correction)

    dashboard = client.get('/mijn-werk/status').json()
    assert 'Aanpassing afronden' in dashboard['actions_html']
    assert f'/review?document={snapshot}' in dashboard['actions_html']
    assert dashboard['review'] == 1
    active = inventory()
    assert marker(untouched) in active and marker(affected) not in active
    queue = client.get('/review', params={'document': snapshot, 'task': 'contextual'}).text
    assert f'object={untouched["object_id"]}' in queue
    assert f'object={affected["object_id"]}' not in queue
    old_url = {'document': snapshot, 'object': affected['object_id']}
    stale = client.get('/review', params=old_url).text
    assert 'Wacht op herbouw in Vorming' in stale
    assert 'data-can-approve="false"' in stale
    with pytest.raises(ConsoleError, match='annotation_correction_pending'):
        approve(console, snapshot, affected['object_id'], actor)

    execute_build(console, actor, snapshot)
    after = built_objects()
    assert after[other['annotation_id']] == untouched
    successor = after[original['annotation_id']]
    assert successor['object_id'] == affected['object_id']
    assert successor['object_version'] != affected['object_version']
    assert client.get('/mijn-werk/status').json()['review'] == 2
    assert marker(successor) in inventory()
    fresh = client.get('/review', params=old_url).text
    assert f'data-reviewed-version="{successor["object_version"]}"' in fresh
    assert 'data-can-approve="true"' in fresh


def test_pending_status_required_for_board_and_index(production_console, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from src.review.review_room_ui_v1 import _render_review_room
    from src.review.review_workboard_v1 import review_work_item, ReviewWorkInputs
    from src.review.review_passage_read_v1 import read_review_document
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    console, actor, sid, original = saved_source(
        production_console, tmp_path, review_option='uploader_sole', context_function='supported_by')
    execute_build(console, actor, sid)
    account = dict(account_id=actor, username='builder', roles=['reviewer'])
    envelope = console._envelope(sid)
    marker = f'data-passage-id="{candidate(console, sid)["object_id"]}"'

    def board(reader, inputs=None):
        return review_work_item(reader, account=account, envelope=envelope, inputs=inputs)

    def index(reader, inputs=None):
        return _render_review_room(reader, account, sid, task='inventory', read_inputs=inputs)

    assert marker in index(console)
    assert board(console)['actionable_review_duties'] == 1
    request = correction_request(console, sid, original)
    next(r for r in request['selection']['ranges'] if r['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(console, actor_id=actor, **request)
    assert marker not in index(console)
    assert board(console)['actionable_review_duties'] == 0

    # Isolate the pending read. Other operations stay bound to the real console.
    class Reader:
        def __getattr__(self, name):
            if name == 'workflow_document_store':
                raise AttributeError(name)
            return getattr(console, name)

    def unavailable(ids):
        raise WorkflowDocumentStoreError('workflow_pending_annotation_review_read_failed')

    reader = Reader()
    for route in (board, index):
        with pytest.raises(ConsoleError, match='workflow_document_unavailable'):
            route(reader)
    for store, cause in (
        (object(), AttributeError),
        (SimpleNamespace(pending_annotation_review_objects=unavailable), WorkflowDocumentStoreError),
        (SimpleNamespace(pending_annotation_review_objects=lambda ids: {}), KeyError),
    ):
        reader.workflow_document_store = store
        for route in (board, index):
            with pytest.raises(ConsoleError, match='workflow_document_unavailable') as failure:
                route(reader)
            assert isinstance(failure.value.__cause__, cause)

    document = read_review_document(console, account, sid)
    inputs = ReviewWorkInputs(document.objects, document.bindings, console.document_lifecycle_status(sid),
                              False, sources=document.fragments, pending_object_ids=document.pending_object_ids)
    monkeypatch.setattr(console.workflow_document_store, 'pending_annotation_review_objects',
                        lambda ids: pytest.fail('prepared input must not re-read pending annotations'))
    assert marker not in index(console, document)
    assert board(console, inputs)['actionable_review_duties'] == 0


@pytest.mark.parametrize("route", ["individual", "batch"])
def test_annotation_to_publication_needs_only_content_review(tmp_path, production_console, production_app, route):
    from fastapi.testclient import TestClient
    from src.publication.publish_authorization_v1 import still_matches
    from src.review.proportionate_review_v1 import normal_risk_batch_queue
    from src.review.review_ledger import read_events, verify_ledger
    from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore

    console, actor, sid, _ = saved_source(
        production_console, tmp_path, for_build=False, source_status="established",
        immutable_source_store=MemorySourceStore(),
        heading="<h1>Diagnostiek</h1><h2>Kenmerken</h2><p>De beoordeling betreft volwassenen.</p>",
    )
    save_second_claim(console, actor, sid, with_evidence=False)
    execute_build(console, actor, sid)
    queue = normal_risk_batch_queue(
        console.snapshot_objects(sid), review_path="richtlijn", bindings=console.object_review_bindings(sid),
        fragments=console.review_source_fragments(sid),
    )
    ids = [row["object_id"] for row in queue]
    assert len(ids) == len(set(ids)) == 2
    assert candidate(console, sid)["object_id"] in ids
    readiness = console.publication_readiness(sid)
    assert not readiness["publication_ready"]
    assert "review_work_incomplete" in readiness["blockers"]
    assert not console.object_review_bindings(sid)
    reviewer = console._envelope(sid)["named_reviewers"][0]
    if route == "individual":
        for oid in ids:
            approve(console, sid, oid, reviewer)
    else:
        client = TestClient(production_app(console), base_url="https://testserver")
        login = client.post("/login", data={"username": "reviewer", "password": "human-build-secret"},
                            follow_redirects=False)
        assert login.status_code == 303
        response = client.post("/review/normal-risk/batch-confirm", data={
            "snapshot_id": sid, "snapshot_revision": console.objects_revision(sid),
            "object_ids": ids, "applicable": "yes", "complete": "yes", "placed_correctly": "yes",
            "evidence_not_applicable": "yes",
        }, follow_redirects=False)
        assert response.status_code == 303

    restored = restart_production(console)
    current = {row["object_id"]: row for row in restored.snapshot_objects(sid)}
    bindings = restored.object_review_bindings(sid)
    assert sorted(b["object_id"] for b in bindings) == sorted(ids)
    assert all(b["decision"] == "approve" and b["reviewer_id"] == reviewer
               and still_matches(b, current[b["object_id"]]) for b in bindings)
    events = [e for e in read_events(restored._ledger_path)
              if e["details"].get("snapshot_id") == sid and e["event_type"].endswith("_approve")]
    assert sorted(e["object_id"] for e in events) == sorted(ids)
    for event in events:
        binding = next(b for b in bindings if b["object_id"] == event["object_id"])
        assert event["object_version"] == binding["object_version"]
        assert event["details"]["review_snapshot_hash"] == binding["canonical_object_hash"]
        assert event["details"]["reviewer_id"] == reviewer
        assert event["details"]["review_domain"] == "content"
    assert verify_ledger(restored._ledger_path) == []
    assert restored.publication_readiness(sid)["publication_ready"]
