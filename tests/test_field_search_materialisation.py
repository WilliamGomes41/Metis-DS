"""MET-312 · A rationale may both explain and restrict one recommendation.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from uuid import uuid4

import pytest

from src.console_error import ConsoleError
from src.review.ko_receipt_ui_v1 import knowledge_connections_html
from src.review.ko_review_page_v1 import summary_rows
from src.vorming import human_annotation_v1 as annotation
from src.vorming.annotation_task_bindings import evidence_functions
from src.vorming.source_context_binding_v1 import validated_context
from tests.production_support import restart_production
from tests.test_annotation_document_context_build import CHECK, card, confirm, span
from tests.test_human_annotation_postgres import anchor
from tests.test_human_annotation_review_postgres import (
    correction_request,
    execute_build,
)

RATIONALE = 'Rationale: Doe dit alleen bij jeuk.'
CONSIDERATION = 'Overweging: De kosten zijn laag.'
STUDY = 'Uit onderzoek blijkt dat controle vroegtijdige herkenning bevordert.'
COMBINED = 'De daling van klachten in het onderzoek geeft voor de werkgroep de doorslag.'
EXCLUSION = 'De richtlijn geldt niet bij jeuk.'


def guideline(production_console, tmp_path, *extra):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reviewer', password='fixture-only', roles=('reviewer',))['account_id']
    body = ''.join(f'<p>{text}</p>' for text in (CHECK, RATIONALE, *extra))
    sid = console.receive_source(
        actor_id=actor, filename='roles.html', data=f'<html><body>{body}</body></html>'.encode(),
        content_type='text/html', ingest_kind='new', title='Synthetische richtlijn voor huidzorg',
        version='1', date='2026-12-17', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer])['snapshot_id']
    scope = {'actor_id': actor, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    return console, scope, view


def restricted_recommendation(view, fields, *, evidence_first=False):
    request = card(view, CHECK, None, fields)
    selection = request['selection']
    condition = dict(anchor(view, RATIONALE, role='condition'), tasks=['K04'])
    why = dict(anchor(view, RATIONALE, role='evidence', function='explains'), tasks=['K08'])
    selection['ranges'].extend([why, condition] if evidence_first else [condition, why])
    selection['field_evidence']['condition_span'] = {
        'span': span(condition), 'quote': RATIONALE, 'missing_reason': None}
    return request


@pytest.mark.parametrize('evidence_first', [False, True])
def test_explanation_and_support_survive_build_and_readback(production_console, tmp_path, evidence_first):
    console, scope, view = guideline(production_console, tmp_path, CONSIDERATION, STUDY, COMBINED)
    actor, sid = scope['actor_id'], scope['snapshot_id']
    request = restricted_recommendation(view, {}, evidence_first=evidence_first)
    request['selection']['ranges'].extend([
        dict(anchor(view, CONSIDERATION, role='evidence', function='explains'), tasks=['K09']),
        dict(anchor(view, STUDY, role='evidence', function='supported_by'), tasks=['K10']),
        dict(anchor(view, COMBINED, role='evidence', function='supported_by'), tasks=['K10', 'K08']),
    ])
    annotation.save(console, actor_id=actor, **request)
    console = restart_production(console)
    saved, = annotation.overview(console, **scope)['entries']
    links = {a['role']: a for a in saved['ranges'] if a['quote'] == RATIONALE}
    assert span(links['condition']) == span(links['evidence']) == span(anchor(view, RATIONALE))
    assert links['condition']['relationship_id'] != links['evidence']['relationship_id']
    execute_build(console, actor, sid)
    console = restart_production(console)
    objects = console.snapshot_objects(sid)
    obj, = [o for o in objects if o.get('metadata', {}).get('human_annotation')]
    assert obj['metadata']['source_bound_fields']['values']['condition_span'] == RATIONALE
    fragments = console.review_source_fragments(sid)
    rows = validated_context(obj, fragments, obj['source']['source_checksum'])
    condition, = [r for r in rows if r['annotation_role'] == 'condition']
    assert condition['tasks'] == ['K04'] and condition['relationship_id'] == links['condition']['relationship_id']
    evidence = [r for r in rows if r['annotation_role'] == 'evidence']
    assert [(r['text'], r['tasks'], r['evidence_function']) for r in evidence] == [
        (RATIONALE, ['K08'], 'explains'), (CONSIDERATION, ['K09'], 'explains'),
        (STUDY, ['K10'], 'supported_by'), (COMBINED, ['K08', 'K10'], 'supported_by')]
    assert evidence_functions(evidence[-1]['tasks']) == ['explains', 'supported_by']
    assert evidence[0]['relationship_id'] == links['evidence']['relationship_id']
    for key in ('span', 'source_mapping', 'source_refs'):
        assert evidence[0][key] and evidence[0][key] == condition[key]

    summary = summary_rows(obj, objects)
    assert [r[0] for r in summary['Voorwaarde']] == [RATIONALE]
    expected = [(RATIONALE, 'Rationale'), (CONSIDERATION, 'Overwegingen'),
                (STUDY, 'Wetenschappelijke onderbouwing'), (COMBINED, 'Rationale · Wetenschappelijke onderbouwing')]
    assert [(text, label) for text, label, _ in summary['Onderbouwing']] == expected
    html = knowledge_connections_html(obj, objects)
    assert html.count(RATIONALE) == 2 and html.count(COMBINED) == 1
    for _, label in expected:
        assert f'<strong>{label}</strong>' in html
    assert all(code not in html for code in ('K04', 'K08', 'K09', 'K10'))

    forged = deepcopy(obj)
    forged['metadata']['source_bound_context']['entries'][-1]['relationship_id'] = str(uuid4())
    with pytest.raises(ValueError, match='source_bound_context_stale'):
        validated_context(forged, fragments, obj['source']['source_checksum'])
    assert not summary_rows(forged, [forged])['Onderbouwing']
    assert COMBINED not in knowledge_connections_html(forged, [forged])


def test_accepted_exclusion_blocks_restriction_in_rationale_without_losing_either_role(production_console, tmp_path):
    console, scope, view = guideline(production_console, tmp_path, EXCLUSION)
    field = confirm(console, scope, view, 'exception', EXCLUSION)
    request = restricted_recommendation(view, {'exception': field})
    request['selection']['status'] = 'draft'
    annotation.save(console, actor_id=scope['actor_id'], **request)
    console = restart_production(console)
    before = annotation.overview(console, **scope)
    draft, = before['entries']
    assert draft['document_links'][0]['accepted'] is True
    assert [(a['quote'], a['role']) for a in draft['ranges'][1:]] == [
        (EXCLUSION, 'exception'), (RATIONALE, 'condition'), (RATIONALE, 'evidence')]
    checked = annotation.check_current(console, **scope, annotation_id=request['annotation_id'])
    assert 'annotation_application_conflict' in checked['codes']
    ready = correction_request(console, scope['snapshot_id'], request)
    ready['selection']['status'] = 'ready'
    with pytest.raises(ConsoleError, match='annotation_application_conflict'):
        annotation.save(console, actor_id=scope['actor_id'], **ready)
    assert annotation.overview(restart_production(console), **scope) == before
