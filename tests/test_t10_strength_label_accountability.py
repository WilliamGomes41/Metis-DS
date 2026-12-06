"""Smetten's standalone strength label through the existing T10 readers.
# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: opslag durable recovery stale
"""

from copy import deepcopy

import pytest

from src.publication.publication_readiness_v1 import review_followup_queues, source_passage_closure
from src.review.review_card_facts_v1 import (
    ReviewFactSources, ReviewObjectFacts, prepare_object_facts, prepare_source_proof,
)
from src.vorming.passage_register_v1 import apply_passage_register
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from tests.test_recommendation_context_v3 import prepare, source
from tests.test_t10_source_accountability_authority import _approve_bindings


CORE = 'Mobiliseer dagelijks'
LABEL = 'Sterk – voor'


def smetten_source(*, tail='', separate=False, decoy=False):
    fragments = source(CORE if separate else CORE + ' ' + LABEL + tail)
    if separate:
        fragments.append({**source(LABEL + tail)[0], 'fragment_id': 'stamp', 'fragment_hash': 'stamp-hash'})

    if decoy:
        fragments.append({**source(LABEL)[0], 'fragment_id': 'other',
                          'fragment_hash': 'other-hash', 'section_path': ['Achtergrond']})

    def cite_exact_strength(proposal):
        block = next(b for b in semantic_source_blocks(fragments) if LABEL in b['text'])
        proposal['objects'][0]['recommendation_semantics'].update(
            strength='strong', strength_status='explicit',
            strength_evidence={'block_id': block['block_id'], 'literal': LABEL, 'occurrence': None})

    _, rows, target, _ = prepare(CORE, fragments=fragments, mutate=cite_exact_strength)
    rows = apply_passage_register(rows)
    target = next(o for o in rows if o['object_id'] == target['object_id'])
    target['confirmed_recommendation_semantics'] = deepcopy(target['proposed_recommendation_semantics'])
    source_row = next(o for o in rows if o.get('content', {}).get('clean_text') == LABEL + tail)
    return rows, target, source_row, fragments


def _compact(rows, fragments):
    cards = tuple(ReviewObjectFacts(prepare_object_facts(o, proof=prepare_source_proof(o, fragments))) for o in rows)
    return cards, ReviewFactSources(cards)


@pytest.mark.parametrize('separate', [False, True], ids=['same-block', 'separate-block'])
@pytest.mark.parametrize('compact', [False, True], ids=['full', 'compact-review'])
def test_exact_approved_strength_label_closes_the_same_source_record(separate, compact):
    rows, target, label, fragments = smetten_source(separate=separate)
    bindings = _approve_bindings(target)
    oid = label['object_id']
    if compact:
        rows, fragments = _compact(rows, fragments)
    closure = source_passage_closure(rows, bindings=bindings, fragments=fragments)
    assert oid not in closure['unresolved_source_passage_ids']
    followup = review_followup_queues(rows, review_path='richtlijn', bindings=bindings, fragments=fragments)
    assert oid not in {obj['object_id'] for queue in followup.values() for obj in queue}


@pytest.mark.parametrize('defect', [
    'no-confirmation', 'no-proof', 'legacy-proof', 'wrong-range', 'other-source-version',
    'different-strength', 'stale-approval', 'changed-version', 'missing-second-review',
    'retired-target', 'explicit-source-role', 'extra-prose',
])
def test_unproven_label_remains_open_in_both_projections(defect):
    from src.vorming.passage_register_v1 import passage_register_record

    rows, target, label, fragments = smetten_source(tail=' Gebruik aanvullende hulp.' if defect == 'extra-prose' else '')
    if defect == 'no-confirmation':
        del target['confirmed_recommendation_semantics']
    elif defect == 'no-proof':
        del target['metadata']['recommendation_semantics_evidence']
    elif defect == 'legacy-proof':
        target['metadata']['recommendation_semantics_evidence']['version'] = 'recommendation-semantics-evidence-v1'
    elif defect == 'wrong-range':
        target['metadata']['recommendation_semantics_evidence']['strength']['start'] += 1
    elif defect == 'other-source-version':
        label['source']['version'] = '2'
    elif defect == 'different-strength':
        target['confirmed_recommendation_semantics']['strength'] = 'weak'
    elif defect == 'explicit-source-role':
        label['metadata']['passage_register'] = passage_register_record(
            status='not_yet_assessed', source='review', reason_codes=['human_reason'])
    bindings = _approve_bindings(target)
    if defect == 'stale-approval':
        bindings[0]['valid'] = bindings[1]['valid'] = False
    elif defect == 'changed-version':
        target['object_version'] = '2'
    elif defect == 'missing-second-review':
        target['metadata']['review_policy'] = {'four_eyes_required': True}
        bindings.pop()
    elif defect == 'retired-target':
        target['governance']['validation_status'] = 'superseded'

    for objects, sources in [(rows, fragments), _compact(rows, fragments)]:
        closure = source_passage_closure(objects, bindings=bindings, fragments=sources)
        assert label['object_id'] in closure['unresolved_source_passage_ids']


def test_identical_label_in_another_range_stays_open():
    from src.vorming.knowledge_materialisation_v1 import _read_source_blocks
    from src.vorming.document_spec_v1 import document_spec
    from src.vorming.semantic_passage_v1 import _coverage_remainders
    from src.vorming.semantic_transform_generic_v1 import transform

    rows, target, label, fragments = smetten_source(separate=True, decoy=True)
    other_block, = [pair for pair in _read_source_blocks(fragments, include_headings=True).values()
                    if pair[0]['source_fragment_ids'] == ['other']]
    (_, unit), = _coverage_remainders([other_block], document_id='doc', selected_ranges_by_block={},
                                     source_version='source-accountability-v2')
    spec = document_spec(document_id='doc', title='Test', family='test', class_='richtlijn',
                         content_kind='html', units=[unit])
    other = next(obj for obj in transform(spec, {'canonical_source': label['source']}, fragments)
                 if obj['object_id'] == unit['object_id'])
    rows.append(other)
    bindings = _approve_bindings(target)
    for objects, sources in [(rows, fragments), _compact(rows, fragments)]:
        unresolved = source_passage_closure(objects, bindings=bindings, fragments=sources)['unresolved_source_passage_ids']
        assert label['object_id'] not in unresolved
        assert other['object_id'] in unresolved


def test_missing_retained_source_preserves_the_open_label():
    rows, target, label, _ = smetten_source()
    assert label['object_id'] in source_passage_closure(
        rows, bindings=_approve_bindings(target))['unresolved_source_passage_ids']


def test_saved_approval_closes_the_label_in_review_and_publication_after_restart(tmp_path, production_console):
    import json
    from fastapi.testclient import TestClient

    from src.vorming.llm_provider_v1 import LLM_API_KEY_ENV, LLM_MODEL_ENV
    from src.vorming.pre_review_semantic_v1 import PASSAGE_FORMATION_MODE_ENV, bind_pre_review_semantic_processing
    from src.vorming.source_bound_fields_v3 import MODE
    from src.workflows.review_card_inputs_postgres_v1 import capture_review_cards, prepare_review_cards
    from tests.ko_review_fixture_support import affirmative_assessment
    from tests.production_support import application_for, restart_production
    from tests.test_recommendation_context_v3 import response_for

    def post(_url, _headers, payload, _timeout):
        inputs = json.loads(payload['input'][1]['content'])
        if inputs.get('selection_targets'):
            proposal = {'objects': [], 'relations': [], 'abstain_reason': 'uncertain'}
        else:
            proposal = response_for(payload, CORE)
            stamp = next(b for b in inputs['evidence_blocks'] + inputs['source_blocks'] if LABEL in b['text'])
            proposal['objects'][0]['recommendation_semantics'].update(
                strength='strong', strength_status='explicit',
                strength_evidence={'block_id': stamp['block_id'], 'literal': LABEL, 'occurrence': None})
        return {'status': 'completed', 'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps(proposal)}]}]}

    console = production_console(root=tmp_path, processing_binder=lambda _: None)
    bind_pre_review_semantic_processing(console, environ={
        PASSAGE_FORMATION_MODE_ENV: MODE, LLM_API_KEY_ENV: 'fixture', LLM_MODEL_ENV: 'fixture',
    }, post_json=post)
    researcher = console.create_account(username='smetten-researcher', password='fixture-only',
                                        roles=('researcher',))['account_id']
    reviewer = console.create_account(username='smetten-reviewer', password='fixture-only',
                                      roles=('reviewer', 'publisher'))['account_id']
    sid = console.ingest(actor_id=researcher, filename='smetten-fixture.html', content_type='text/html',
        data=f'<html><body><p>{CORE} {LABEL}</p></body></html>'.encode(),
        ingest_kind='new', title='Smetten bronbewijs', version='1', date='2026-12-01',
        live_url='', class_='richtlijn', family='test', named_reviewers=[reviewer])['snapshot_id']
    current = console.snapshot_objects(sid)
    label = next(obj['object_id'] for obj in current if obj.get('content', {}).get('clean_text') == LABEL)
    target = next(obj for obj in current if obj.get('proposed_object_type') == 'recommendation')

    def check(console, *, open_label, request_page=False):
        readiness = console.publication_readiness(sid)
        assert (label in readiness['unresolved_source_passage_ids']) is open_label
        console.review_card_read_mode = 'compact'
        item = console.review_workboard_summaries(reviewer, sid)[sid]['work_item']
        assert 'unavailable' not in item
        assert (label in item['closure_gap_ids']) is open_label
        if request_page:
            with TestClient(application_for(console)) as client:
                assert client.post('/login', data={'username': 'smetten-reviewer', 'password': 'fixture-only'},
                                   follow_redirects=False).status_code == 303
                page = client.get('/publish', params={'document': sid})
                assert page.status_code == 200
                assert ('data-blocker-code="source_passage_review_incomplete"' in page.text) is open_label

    check(console, open_label=True, request_page=True)
    console.review_object(actor_id=reviewer, snapshot_id=sid, object_id=target['object_id'],
                          decision='approve', confirmed_object_type='recommendation',
                          recommendation_direction='for', recommendation_strength_level='strong',
                          assessment=affirmative_assessment(), evidence_not_applicable=True)
    console = restart_production(console)
    check(console, open_label=False, request_page=True)

    # Older compact facts remain readable and conservative until explicitly
    # refreshed. Reuse the production preparation, including its epoch fence.
    store = console.workflow_document_store
    with store._connect() as con:
        con.execute("""UPDATE workflow.review_object_facts SET record =
                        jsonb_set(record #- '{proof,confirmed_strength_anchor}',
                        '{proof,input_hash}', '"legacy"'::jsonb)
                        WHERE snapshot_id=%s AND object_id=%s""", (sid, target['object_id']))
        con.execute("""UPDATE workflow.review_object_facts
                        SET record_hash=encode(sha256(convert_to(record::text,'UTF8')),'hex')
                        WHERE snapshot_id=%s AND object_id=%s""", (sid, target['object_id']))
        captured = capture_review_cards(store, con, [sid])[sid]
    assert label in source_passage_closure(captured['objects'], bindings=console.object_review_bindings(sid),
                                          fragments=captured['sources'])['unresolved_source_passage_ids']
    before = console.snapshot_objects(sid), console.object_review_bindings(sid)
    prepare_review_cards(store, sid)
    check(restart_production(console), open_label=False)
    assert (console.snapshot_objects(sid), console.object_review_bindings(sid)) == before
