"""One reviewed version supplies both public reading paths of a finding.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.product_api_v1 import create_product_app
from src.publication.canonical_publication_postgres_v1 import (
    PostgresCanonicalPublicationStore,
)
from src.review.review_assessment_v1 import displayed_review_descriptor
from src.vorming import human_annotation_v1 as annotation
from src.vorming.source_bound_fields_v3 import FIELDS
from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
from tests.postgres_support import database, install_schema
from tests.production_support import (
    application_for,
    production_application,
    restart_production,
)
from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_annotation_postgres import anchor, command
from tests.test_human_annotation_review_postgres import (
    correction_request,
    execute_build,
)
from tests.test_ko_new_pages import compact_submission
from tests.test_product_api_v1 import headers, paths, registry
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore, _complete_review

PAIN = 'Bij volwassenen is de pijn mogelijk lager met wondgel dan met droog verband.'
ITCH = 'Bij volwassenen is de jeuk mogelijk hoger met wondgel dan met droog verband.'
SCORE = 'Een score van 3 punten of hoger op de Voorbeeldschaal versie 2 wijst mogelijk op pijn.'
ORDINARY = 'De kwetsbare huid verklaart de pijn.'
STRENGTH = 'Sterkte van de aanbeveling: sterk.'
TRIAL = 'Het wondonderzoek vergeleek wondgel met droog verband.'
LOW = 'Bewijskracht voor pijn volgens GRADE: laag.'
HIGH = 'Bewijskracht voor jeuk volgens GRADE: hoog.'
EXPERT = 'Volgens de werkgroep is de score een aanwijzing en geen diagnose.'
EVIDENCE = {
    PAIN: [('K10', TRIAL), ('K12', LOW)],
    ITCH: [('K10', TRIAL), ('K12', HIGH)],
    SCORE: [('K13', EXPERT)],
}
FUNCTIONS = {'K10': 'scientific_evidence', 'K12': 'evidence_certainty', 'K13': 'expert_opinion'}


@pytest.fixture
def guideline(production_console, tmp_path):
    # Synthetic outcome rows and instrument, no clinical assessment or advice.
    source = (f'<p>{STRENGTH}</p><p>{TRIAL}</p>'
              f'<table><tr><td><p>{PAIN}</p></td><td><p>{LOW}</p></td></tr>'
              f'<tr><td><p>{ITCH}</p></td><td><p>{HIGH}</p></td></tr></table>'
              f'<p>{SCORE}</p><p>{EXPERT}</p>')
    console, actor, sid, _ = saved_source(
        production_console, tmp_path, heading=source, source_status='established',
        review_option='one_other', immutable_source_store=MemorySourceStore(), for_build=False)
    return console, {'snapshot_id': sid, 'actor_id': actor}


def exact(view, text, **kwargs):
    row = anchor(view, text, **kwargs)
    start = row['quote'].index(text)
    return dict(row, start=start, end=start + len(text), quote=text)


def finding(view, claim):
    fields = {key: {'span': None, 'missing_reason': 'uncertain'} for key in FIELDS}
    fields.update(type_evidence_spans={'core': True}, factual_claim_span={'core': True})
    ranges = [exact(view, claim)]
    ranges.extend(dict(exact(view, text, role='evidence', function='supported_by'), tasks=[task])
                  for task, text in EVIDENCE[claim])
    request = command(view, ranges=ranges, status='ready')
    request['selection'].update(object_type='factual_finding', field_evidence=fields)
    return request


def versions(console, sid):
    with console.workflow_document_store._connect() as con:
        return con.execute('SELECT * FROM workflow.annotation_versions WHERE snapshot_id=%s ORDER BY recorded_at',
                           (sid,)).fetchall()


def test_finding_replay_rollback_and_stale_writer(guideline):
    console, scope = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    view = annotation.overview(console, **scope)
    request = finding(view, PAIN)
    original = versions(console, sid)
    with console.workflow_document_store._connect() as con:
        con.execute("""CREATE FUNCTION reject_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'failure_at_receipt'; END $$""")
        con.execute('CREATE TRIGGER reject_receipt AFTER INSERT ON workflow.annotation_commands '
                    'FOR EACH ROW EXECUTE FUNCTION reject_receipt()')
    with pytest.raises(psycopg.errors.RaiseException, match='failure_at_receipt'):
        annotation.save(console, actor_id=actor, **request)
    resumed = restart_production(console)
    assert versions(resumed, sid) == original
    assert annotation.overview(resumed, **scope) == view
    with console.workflow_document_store._connect() as con:
        con.execute('DROP TRIGGER reject_receipt ON workflow.annotation_commands')
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda kernel: annotation.save(kernel, actor_id=actor, **request), [console, resumed])
    assert a == b and a['revision'] == 1
    assert annotation.save(restart_production(console), actor_id=actor, **request) == a
    changed = deepcopy(request)
    changed['selection']['status'] = 'draft'
    with pytest.raises(ConsoleError, match='annotation_command_conflict'):
        annotation.save(resumed, actor_id=actor, **changed)
    changed.update(command_id=str(uuid4()), expected_generation=a['generation'])
    with pytest.raises(ConsoleError, match='annotation_write_conflict'):
        annotation.save(resumed, actor_id=actor, **changed)
    outsider = console.create_account(username='publisher', password='synthetic', roles=('publisher',))
    with pytest.raises(ConsoleError, match='researcher_role_required'):
        annotation.save(resumed, actor_id=outsider['account_id'], **request)
    final = versions(restart_production(console), sid)
    assert final[:-1] == original
    assert final[-1]['payload']['object_type'] == 'factual_finding'
    assert [r['tasks'] for r in final[-1]['payload']['ranges'][1:]] == [['K10'], ['K12']]


def selected(console, sid):
    return {obj['content']['clean_text']: obj for obj in console.snapshot_objects(sid)
            if obj.get('metadata', {}).get('human_annotation')}


def build_findings(console, scope):
    requests = {}
    for claim in EVIDENCE:
        requests[claim] = finding(annotation.overview(console, **scope), claim)
        annotation.save(console, actor_id=scope['actor_id'], **requests[claim])
    console = restart_production(console)
    execute_build(console, scope['actor_id'], scope['snapshot_id'])
    return restart_production(console), requests


def review_findings(console, sid, built):
    labels = {'K10': 'Wetenschappelijke onderbouwing', 'K12': 'Bewijskracht', 'K13': 'Deskundigenoordeel'}
    with TestClient(application_for(console), base_url='https://testserver') as client:
        login = client.post('/login', data={'username': 'reviewer', 'password': 'human-build-secret'},
                            follow_redirects=False)
        assert login.status_code == 303
        for claim, expected in EVIDENCE.items():
            descriptor = displayed_review_descriptor(built[claim], console.snapshot_objects(sid), 'richtlijn')
            assert descriptor.text == claim and descriptor.object_type == 'explanation'
            assert descriptor.can_confirm, descriptor.issues
            review = client.get('/review', params={'document': sid, 'object': descriptor.object_id})
            assert review.status_code == 200 and 'Kennisbevinding' in review.text
            assert f'data-reviewed-version="{descriptor.object_version}"' in review.text
            judgment = compact_submission(review)
            del judgment['evidence_not_applicable']
            receipt = client.post('/review', data=judgment)
            assert receipt.status_code == 200 and 'data-review-receipt' in receipt.text
            for page in (review, receipt):
                assert claim in page.text and 'Kennisbevinding' in page.text
                assert all(labels[task] in page.text and text in page.text for task, text in expected)


def test_finding_review_publication_and_exact_readback(guideline, tmp_path):
    console, scope = guideline
    sid = scope['snapshot_id']
    console, _ = build_findings(console, scope)
    built = selected(console, sid)
    assert set(built) == {ORDINARY, *EVIDENCE}
    assert 'question' not in built[ORDINARY]['metadata']['human_annotation']
    for claim, expected in EVIDENCE.items():
        obj = built[claim]
        assert obj['proposed_object_type'] == 'factual_finding'
        assert obj['metadata']['human_annotation']['question'] == 'factual_finding'
        entries = obj['metadata']['source_bound_context']['entries']
        assert [(row['tasks'], row['text']) for row in entries] == [([task], text) for task, text in expected]
    reviewer = console._envelope(sid)['review_configuration']['reviewers'][0]
    publisher = console.create_account(username='publisher', password='synthetic', roles=('publisher',))['account_id']
    assert console.publish(actor_id=publisher, snapshot_id=sid)['status'] == 'BLOCKED'
    review_findings(console, sid, built)
    _complete_review(console, {'reviewer': {'account_id': reviewer}}, {'snapshot_id': sid})
    reviewed = selected(restart_production(console), sid)
    for claim in EVIDENCE:
        assert reviewed[claim]['proposed_object_type'] == 'factual_finding'
        assert reviewed[claim]['confirmed_object_type'] == 'explanation'
        assert reviewed[claim]['metadata']['human_annotation'] == built[claim]['metadata']['human_annotation']
    readiness = console.publication_readiness(sid)
    assert readiness['publication_ready'], readiness['blockers']
    with TestClient(create_product_app(
            'real', paths=paths(tmp_path), tenant_registry=registry(docs=('*',)),
            canonical_publication_store=console.canonical_publication_store,
            immutable_source_store=console.immutable_source_store)) as public:
        path = '/v1/knowledge/' + reviewed[PAIN]['object_id']
        assert public.get(path, headers=headers()).status_code == 404
        before = public.post('/v1/retrieve', headers=headers(), json={'query': PAIN})
        assert before.status_code == 200 and not before.json()['results']
        release = console.publish(actor_id=publisher, snapshot_id=sid)
        assert public.get(path).status_code == 401
        assert public.post('/v1/retrieve', json={'query': PAIN}).status_code == 401
        plain = public.get('/v1/knowledge/' + reviewed[ORDINARY]['object_id'], headers=headers())
        assert plain.status_code == 200 and 'factual_finding' not in plain.json()
        for claim in EVIDENCE:
            verify_public_version(public, reviewed[claim], claim, release)
        action = public.post('/v1/retrieve', headers=headers(),
                             json={'query': 'Welke aanbeveling geldt voor pijn bij wondgel en droog verband?'})
        assert action.status_code == 200
        assert not action.json()['advice_weight'] and not action.json()['results'], action.text


def verify_public_version(public, obj, claim, release):
    oid = obj['object_id']
    direct = public.get('/v1/knowledge/' + oid, headers=headers())
    assert direct.status_code == 200, direct.text
    search = public.post('/v1/retrieve', headers=headers(), json={'query': claim})
    assert search.status_code == 200, search.text
    result = search.json()
    assert result['answerability'] == 'supported' and not result['advice_weight'], search.text
    hits = [r for r in result['results'] if r['knowledge_object_id'] == oid]
    assert len(hits) == 1 and not hits[0]['advice_weight'], search.text
    expected = []
    entries = obj['metadata']['source_bound_context']['entries']
    for task, text in EVIDENCE[claim]:
        entry, = [e for e in entries if e['text'] == text]
        locators = [{key: r['source_locator'][key] for key in ('locator_type', 'locator_value')}
                    for r in entry['source_refs']]
        assert locators
        expected.append({'text': text, 'functions': [FUNCTIONS[task]], 'source_locators': locators})
    for row in (direct.json(), hits[0]):
        assert row['object_type'] == 'explanation'
        assert row['object_version'] == obj['object_version']
        assert row['release']['release_id'] == release['release_id']
        assert row['source']['locator'] == obj['provenance']['source_fragments'][0]['source_locator']
        assert row['factual_finding'] == {'claim': claim, 'evidence': expected}
        assert STRENGTH not in row['content']
        assert 'recommendation_semantics' not in row
        assert obj['metadata']['human_annotation']['annotation_id'] not in str(row)


def test_wrong_strength_label_and_incomplete_claim_leave_draft_intact(guideline):
    console, scope = guideline
    view = annotation.overview(console, **scope)
    actor, sid = scope['actor_id'], scope['snapshot_id']
    request = finding(view, PAIN)
    draft = deepcopy(request)
    draft['selection']['status'] = 'draft'
    draft['selection']['field_evidence']['factual_claim_span'] = {'span': None, 'missing_reason': 'uncertain'}
    annotation.save(console, actor_id=actor, **draft)
    before = versions(console, sid)
    for reason in ('missing', 'partial', 'strength'):
        attempt = correction_request(console, sid, request)
        fields = attempt['selection']['field_evidence']
        if reason == 'missing':
            del fields['factual_claim_span']
        elif reason == 'partial':
            core = attempt['selection']['ranges'][0]
            fields['factual_claim_span'] = {'span': {'block_id': core['block_id'], 'start': 0, 'end': 3},
                                           'quote': 'Bij', 'missing_reason': None}
        else:
            label = exact(view, STRENGTH, role='evidence', function='supported_by')
            attempt['selection']['ranges'][-1] = dict(label, tasks=['K12'])
        code = 'annotation_task_incompatible' if reason == 'strength' else 'annotation_finding_incomplete'
        with pytest.raises(ConsoleError, match=code):
            annotation.save(console, actor_id=actor, **attempt)
    resumed = restart_production(console)
    assert versions(resumed, sid) == before
    assert annotation.overview(resumed, **scope)['entries'][-1]['status'] == 'draft'


def test_rebuild_keeps_historical_finding_and_unrelated_versions(guideline):
    console, scope = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    console, requests = build_findings(console, scope)
    before = selected(console, sid)
    old = versions(console, sid)
    corrected = correction_request(console, sid, requests[PAIN])
    corrected['selection']['ranges'].pop(1)
    annotation.save(console, actor_id=actor, **corrected)
    execute_build(restart_production(console), actor, sid)
    console = restart_production(console)
    after = selected(console, sid)
    assert after[PAIN]['object_id'] == before[PAIN]['object_id']
    assert after[PAIN]['object_version'] != before[PAIN]['object_version']
    assert before[PAIN] in console.snapshot_objects(sid, include_blocked=True)
    assert versions(console, sid)[:-1] == old
    for claim in (ORDINARY, ITCH, SCORE):
        assert after[claim] == before[claim]
    assert [r['text'] for r in after[PAIN]['metadata']['source_bound_context']['entries']] == [LOW]
    archive = PostgresWorkflowRecoveryAdapter(console.canonical_publication_store).export_state()
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        target.restore_state(archive)
        restored = production_application(console.root, config, runtime=console.runtime,
                                          source_store=console.source_store).state.operations_kernel
        assert versions(restored, sid) == versions(console, sid)
        assert restored.snapshot_objects(sid, include_blocked=True) == console.snapshot_objects(sid, include_blocked=True)
