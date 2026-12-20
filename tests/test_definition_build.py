"""MET-310 · Definition, list and local criteria survive selection, restart and build.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from uuid import uuid4

import pytest

from src.console_error import ConsoleError
from src.vorming import human_annotation_application_proposal_v1 as application
from src.vorming import human_annotation_suggestion_v1 as suggestion
from src.vorming import human_annotation_v1 as annotation
from src.vorming import pre_review_semantic_v1 as semantic
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.semantic_passage_v1 import STRENGTH_LABEL_EVIDENCE
from src.vorming.source_bound_fields_v3 import FIELDS
from src.vorming.source_context_binding_v1 import validated_context
from tests.production_support import restart_production
from tests.test_annotation_document_context_build import confirm, span
from tests.test_human_annotation_postgres import anchor, command
from tests.test_human_annotation_review_postgres import execute_build

TERM = 'Observatieperiode'
DESCRIPTION = 'Een afgebakend tijdvak met beide kenmerken:'
CORE = (TERM, DESCRIPTION, '• De start is vastgelegd.', '• Het einde ligt vast.')
LIMIT = 'Afbakening van observatieperiode: uitsluitend de eerste drie dagen.'
EXTRA = 'Een dag begint om middernacht.'
SETTING = 'In het verpleeghuis.'
PREVIOUS = 'Dagdeel duidt op een deel van een dag.'


def guard_model_calls(monkeypatch):
    calls = []

    def unexpected(*args, **kwargs):
        calls.append('model')
        pytest.fail('A selected definition must not run a broad analysis')

    monkeypatch.setattr(suggestion, 'load_llm_provider_config', unexpected)
    monkeypatch.setattr(suggestion, 'logged_post_json', unexpected)
    monkeypatch.setattr(semantic, 'semantic_spec_from_fragments', unexpected)
    return calls


@pytest.fixture
def guideline(production_console, tmp_path):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='observer', password='fixture-only', roles=('reviewer',))
    body = ''.join(f'<p>{text}</p>' for text in (SETTING, PREVIOUS, *CORE, LIMIT, EXTRA))
    sid = console.receive_source(actor_id=actor, filename='definitie.html', content_type='text/html',
        data=f'<html><body>{body}</body></html>'.encode(), ingest_kind='new', title='Synthetische begrippen',
        version='1', date='2026-07-01', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer['account_id']])['snapshot_id']
    scope = {'actor_id': actor, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    return console, scope, view


def save_definition(console, actor, view, ranges):
    request = command(view, ranges=[row for row in ranges if row['role'] == 'core'])
    request['selection']['object_type'] = 'definition'
    draft = annotation.save(console, actor_id=actor, **request)
    query = {'snapshot_id': view['snapshot_id'], 'annotation_id': request['annotation_id'],
             'revision': draft['revision'], 'question': 'definition',
             'basis': {**{k: view[k] for k in suggestion.BASIS}, 'generation': draft['generation']}}
    proposal = suggestion.suggest(console, actor_id=actor, request=query)
    assert proposal['object_type'] == 'definition' and not proposal['recommendation_semantics']
    fields = proposal['field_evidence']
    blocks = {block['block_id']: block['text'] for block in view['blocks']}
    for field in fields.values():
        if position := field.get('span'):
            field['quote'] = blocks[position['block_id']][position['start']:position['end']]
    request.update(command_id=str(uuid4()), expected_revision=draft['revision'],
                   expected_generation=draft['generation'])
    request['selection']['field_evidence'] = fields
    # Request K11 only after the annotator has saved the source-bound term.
    if boundary := [r for r in ranges if r['role'] == 'condition']:
        row, = boundary
        query['task'] = 'K11'
        accepted = annotation.save(console, actor_id=actor, **request)
        with pytest.raises(ConsoleError, match='annotation_suggestion_stale'):
            application.suggest(console, actor_id=actor, request=query)
        query['revision'] = accepted['revision']
        query['basis']['generation'] = accepted['generation']
        offered, = application.suggest(console, actor_id=actor, request=query)['proposals']
        assert (offered['task'], offered['role']) == ('K11', 'condition')
        assert span(offered) == span(row) and offered['quote'] == row['quote']
        fields['condition_span'] = {'span': span(offered), 'missing_reason': None, 'quote': row['quote']}
        request.update(command_id=str(uuid4()), expected_revision=accepted['revision'],
                       expected_generation=accepted['generation'])
    request['selection'].update(status='ready', ranges=ranges)
    saved = annotation.save(console, actor_id=actor, **request)
    assert annotation.save(restart_production(console), actor_id=actor, **request) == saved
    return request['annotation_id']


def verify_definition(console, sid, obj, ranges, term, description):
    metadata = obj['metadata']
    assert admission_of(obj)['gate_result'] == 'allowed'
    assert not obj.get('proposed_recommendation_semantics') and not obj.get('confirmed_recommendation_semantics')
    assert STRENGTH_LABEL_EVIDENCE not in metadata
    text = ' '.join(row['quote'] for row in ranges if row['role'] == 'core')
    assert obj['content']['clean_text'] == text
    assert metadata['source_bound_fields']['proposed_type'] == 'definition'
    values = metadata['source_bound_fields']['values']
    assert values['type_evidence_spans'] == [text]
    assert (values['defined_term'], values['definiens_span']) == (term, description)
    assert not values.get('scope_span')
    saved = metadata['human_annotation']['ranges']
    assert [(r['role'], span(r)) for r in saved] == [(r['role'], span(r)) for r in ranges]
    rows = validated_context(obj, console.review_source_fragments(sid), obj['source']['source_checksum'])
    assert [(r['annotation_role'], r['text'], r['span']) for r in rows] == [
        (r['role'], r['quote'], span(r)) for r in ranges if r['role'] != 'core']
    assert all(r['source_mapping'] and r['source_refs'] for r in rows)


def test_list_keeps_order_and_local_boundary_without_inheriting_setting(guideline, monkeypatch):
    console, scope, view = guideline
    calls = guard_model_calls(monkeypatch)
    actor, sid = scope['actor_id'], scope['snapshot_id']

    # An existing card with manually selected fields predates the question flow.
    old = command(view, ranges=[anchor(view, PREVIOUS)], status='ready')
    fields = {key: {'span': None, 'missing_reason': 'uncertain'} for key in FIELDS}
    fields['type_evidence_spans'] = {'core': True}
    for key, text in [('subject_span', 'Dagdeel'), ('defined_term', 'Dagdeel'), ('predicate_span', 'duidt'),
                      ('definiens_span', 'een deel van een dag.')]:
        start = PREVIOUS.index(text)
        fields[key] = {'span': span(anchor(view, PREVIOUS, start=start, end=start + len(text))),
                       'missing_reason': None, 'quote': text}
    old['selection'].update(object_type='definition', field_evidence=fields)
    annotation.save(console, actor_id=actor, **old)
    previous, = annotation.overview(console, **scope)['entries']
    confirm(console, scope, view, 'scope', SETTING)
    view = annotation.overview(console, **scope)
    ranges = [*(anchor(view, text) for text in CORE), anchor(view, LIMIT, role='condition'),
              anchor(view, EXTRA, role='context')]
    current_id = save_definition(console, actor, view, ranges)
    console = restart_production(console)
    original, current = annotation.overview(console, **scope)['entries']
    assert original == previous
    assert current['annotation_id'] == current_id and current['status'] == 'ready'
    assert [r['quote'] for r in current['ranges']] == [r['quote'] for r in ranges]
    execute_build(console, actor, sid)
    console = restart_production(console)
    objects = [o for o in console.snapshot_objects(sid) if o.get('metadata', {}).get('human_annotation')]
    assert len(objects) == 2
    built = {obj['metadata']['human_annotation']['annotation_id']: obj for obj in objects}
    verify_definition(console, sid, built[old['annotation_id']], old['selection']['ranges'], 'Dagdeel',
                      'een deel van een dag.')
    original_fields = built[old['annotation_id']]['metadata']['source_bound_fields']['evidence']
    for name in ('defined_term', 'definiens_span', 'subject_span', 'predicate_span'):
        assert original_fields[name]['span'] == fields[name]['span']
    verify_definition(console, sid, built[current_id], ranges, TERM, DESCRIPTION)
    assert built[current_id]['metadata']['source_bound_fields']['values']['condition_span'] == LIMIT
    assert calls == []


def test_term_without_definition_remains_draft_after_rejected_confirmation(guideline):
    console, scope, view = guideline
    request = command(view, ranges=[anchor(view, TERM)])
    request['selection']['object_type'] = 'definition'
    outsider = console.create_account(username='outsider', password='fixture-only', roles=('reviewer',))
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        annotation.save(console, actor_id=outsider['account_id'], **request)
    draft = annotation.save(console, actor_id=scope['actor_id'], **request)
    before = annotation.overview(console, **scope)
    check = annotation.check_current(console, **scope, annotation_id=request['annotation_id'])
    assert 'annotation_definition_incomplete' in check['codes']
    request.update(command_id=str(uuid4()), expected_revision=draft['revision'],
                   expected_generation=draft['generation'])
    request['selection']['status'] = 'ready'
    with pytest.raises(ConsoleError, match='annotation_definition_incomplete'):
        annotation.save(console, actor_id=scope['actor_id'], **request)
    loaded = annotation.overview(restart_production(console), **scope)
    assert loaded['generation'] == before['generation'] and loaded['entries'] == before['entries']
    assert loaded['entries'][0]['status'] == 'draft'


def test_manual_pair_inside_one_statement_reaches_admission_without_a_suggested_verb(guideline, monkeypatch):
    console, scope, view = guideline
    calls = guard_model_calls(monkeypatch)
    request = command(view, ranges=[anchor(view, PREVIOUS)])
    request['selection']['object_type'] = 'definition'
    draft = annotation.save(console, actor_id=scope['actor_id'], **request)
    query = {'snapshot_id': scope['snapshot_id'], 'annotation_id': request['annotation_id'],
             'revision': draft['revision'], 'question': 'definition',
             'basis': {**{k: view[k] for k in suggestion.BASIS}, 'generation': draft['generation']}}
    fields = suggestion.suggest(console, actor_id=scope['actor_id'], request=query)['field_evidence']
    assert not fields['predicate_span']['span'] and not fields['definiens_span']['span']
    request['selection']['field_evidence'] = fields
    for key, text in [('defined_term', 'Dagdeel'), ('definiens_span', 'een deel van een dag.')]:
        start = PREVIOUS.index(text)
        fields[key] = {'span': span(anchor(view, PREVIOUS, start=start, end=start + len(text))),
                       'missing_reason': None, 'quote': text}
        request.update(command_id=str(uuid4()), expected_revision=draft['revision'],
                       expected_generation=draft['generation'])
        draft = annotation.save(console, actor_id=scope['actor_id'], **request)
        check = annotation.check_current(console, **scope, annotation_id=request['annotation_id'])
        assert ('annotation_definition_incomplete' in check['codes']) == (key == 'defined_term')
    request.update(command_id=str(uuid4()), expected_revision=draft['revision'], expected_generation=draft['generation'])
    request['selection']['status'] = 'ready'
    annotation.save(console, actor_id=scope['actor_id'], **request)
    execute_build(console, scope['actor_id'], scope['snapshot_id'])
    console = restart_production(console)
    obj, = [o for o in console.snapshot_objects(scope['snapshot_id']) if o.get('metadata', {}).get('human_annotation')]
    verify_definition(console, scope['snapshot_id'], obj, request['selection']['ranges'], 'Dagdeel', 'een deel van een dag.')
    assert not calls
