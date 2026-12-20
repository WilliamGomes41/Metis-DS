"""MET-309 · A synthetic paired list and a separate strength label survive building.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from uuid import uuid4

import pytest

from src.vorming import human_annotation_suggestion_v1 as suggestion
from src.vorming import human_annotation_v1 as annotation
from src.vorming import pre_review_semantic_v1 as semantic
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.semantic_passage_v1 import STRENGTH_LABEL_EVIDENCE, validate_bound_recommendation_semantics
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command
from tests.test_human_annotation_review_postgres import candidate, execute_build


def guard_model_calls(monkeypatch):
    calls = []

    def unexpected(*args, **kwargs):
        calls.append('model')
        pytest.fail('A selected guideline recommendation must not run a broad analysis')

    monkeypatch.setattr(suggestion, 'load_llm_provider_config', unexpected)
    monkeypatch.setattr(suggestion, 'logged_post_json', unexpected)
    monkeypatch.setattr(semantic, 'semantic_spec_from_fragments', unexpected)
    return calls


def save_recommendation(console, actor, view, ranges, label, *, declined=()):
    request = command(view, ranges=[row for row in ranges if row['role'] == 'core'])
    draft = annotation.save(console, actor_id=actor, **request)
    basis = {k: view[k] for k in suggestion.BASIS}
    basis['generation'] = draft['generation']
    proposal = suggestion.suggest(console, actor_id=actor, request={
        'snapshot_id': view['snapshot_id'], 'annotation_id': request['annotation_id'],
        'revision': draft['revision'], 'basis': basis, 'question': 'recommendation'})
    assert proposal['object_type'] == 'recommendation'
    blocks = {block['block_id']: block['text'] for block in view['blocks']}

    def quote(span):
        return blocks[span['block_id']][span['start']:span['end']]

    # Attach the clinical criteria after the proposal, as on the card.
    fields = proposal['field_evidence']
    for row in ranges:
        if row['role'] == 'condition':
            span = {key: row[key] for key in ('block_id', 'start', 'end')}
            fields['condition_span'] = {'span': span, 'missing_reason': None}
    for value in fields.values():
        if value.get('span'):
            value['quote'] = quote(value['span'])
    semantics = proposal['recommendation_semantics']
    if semantics:
        for key in ('direction_evidence', 'strength_evidence'):
            if span := semantics[key]:
                semantics[key] = {'span': span, 'quote': quote(span)}
    request.update(command_id=str(uuid4()), expected_revision=draft['revision'],
                   expected_generation=draft['generation'])
    selection = request['selection']
    selection.update(status='ready', ranges=ranges, field_evidence=fields, recommendation_semantics=semantics,
                     recommendation_strength_label=label)
    if declined:
        selection['declined_context'] = declined
    annotation.save(console, actor_id=actor, **request)
    return request['annotation_id']


def test_recommendation_keeps_paired_lists_and_negative_advice(production_console, tmp_path, monkeypatch):
    calls = guard_model_calls(monkeypatch)
    prior = 'Voor een andere patiëntengroep:'
    action = 'Overweeg geen nachtelijke controle'
    restriction = 'bij een ongewijzigd zorgplan.'
    label = 'Zwak – tegen'
    context = [
        ('list_introduction', 'Beide observaties zijn vereist:'),
        ('context', '• De huid is droog.'),
        ('context', '• De huid is intact.'),
        ('condition', 'In combinatie met ten minste één van deze voorwaarden:'),
        ('context', '• De patiënt slaapt.'),
        ('context', '• De patiënt rust.'),
    ]
    paragraphs = [prior, '• Volg het ontslagprotocol.', action, restriction, label, *(t for _, t in context)]
    body = ''.join(f'<p>{text}</p>' for text in paragraphs)
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='observer', password='fixture-only', roles=('reviewer',))
    sid = console.receive_source(actor_id=actor, filename='criteria.html', content_type='text/html',
        data=f'<html><body>{body}</body></html>'.encode(), ingest_kind='new', title='Synthetische criteria',
        version='1', date='2026-07-01', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer['account_id']])['snapshot_id']
    scope = {'actor_id': actor, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))

    def select(text, role='core'):
        block = next(b for b in view['blocks'] if text in b['text'])
        start = block['text'].index(text)
        return anchor(view, text, role=role, start=start, end=start + len(text))

    def witness(text):
        return {k: v for k, v in select(text).items() if k in ('block_id', 'start', 'end', 'quote')}

    ranges = [select(action), select(restriction), *(select(text, role) for role, text in context)]
    prior_proposal, = annotation.open_proposals(view['blocks'], {'ranges': ranges})
    assert prior_proposal['quote'] == prior
    annotation_id = save_recommendation(console, actor, view, ranges, witness(label), declined=[witness(prior)])
    console = restart_production(console)
    entry, = annotation.overview(console, **scope)['entries']
    assert entry['annotation_id'] == annotation_id and entry['object_type'] == 'recommendation'
    assert entry['recommendation_strength_label']['quote'] == label
    assert [a['quote'] for a in entry['ranges']] == [a['quote'] for a in ranges]
    execute_build(console, actor, sid)
    console = restart_production(console)
    obj = candidate(console, sid)
    assert obj['metadata']['human_annotation']['annotation_id'] == annotation_id
    assert admission_of(obj)['gate_result'] == 'allowed'
    assert obj['content']['clean_text'] == f'{action} {restriction}'
    fields = obj['metadata']['source_bound_fields']['values']
    assert fields['recommendation_evidence_span'] == obj['content']['clean_text']
    assert fields['recommended_action'] == action
    assert fields['condition_span'] == context[3][1]
    validate_bound_recommendation_semantics(obj, fragments=console.review_source_fragments(sid))
    proof = obj['metadata'][STRENGTH_LABEL_EVIDENCE]
    assert proof['selection'] == 'manual' and proof['text'] == label
    meaning = obj['proposed_recommendation_semantics']
    assert (meaning['direction'], meaning['strength']) == ('against', 'weak')
    assert meaning['direction_evidence_span'] == action
    assert meaning['strength_evidence_span'] == label
    assert not obj.get('confirmed_recommendation_semantics')
    rows = obj['metadata']['source_bound_context']['entries']
    assert [(row['role'], row['text']) for row in rows] == context
    assert [row['span'] for row in rows] == [
        {key: item[key] for key in ('block_id', 'start', 'end')} for item in ranges[2:]]
    assert all(row['source_mapping'] for row in rows)
    assert calls == []
