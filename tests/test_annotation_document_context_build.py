"""MET-308 · Only the accepted, versioned guideline passages apply to a card.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from uuid import uuid4

import pytest

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.vorming import annotation_document_context_v1 as context
from src.vorming import human_annotation_v1 as annotation
from src.vorming.source_bound_fields_v3 import FIELDS
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command
from tests.test_human_annotation_review_postgres import correction_request, execute_build


POPULATION = 'Volwassen patiënten met een kwetsbare huid.'
NURSING = 'In het verpleeghuis.'
HOME = 'Bij zorg thuis.'
EXCLUSION = 'De richtlijn geldt niet bij acute brandwonden.'
CHECK = 'Controleer dagelijks de huid.'
RECORD = 'Leg de waarneming vast.'
LOCAL = 'Alleen bij roodheid.'


@pytest.fixture
def guideline(production_console, tmp_path):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reviewer', password='fixture-only', roles=('reviewer',))['account_id']
    paragraphs = (POPULATION, NURSING, HOME, EXCLUSION, CHECK, LOCAL, RECORD)
    body = ''.join(f'<p>{text}</p>' for text in paragraphs)
    sid = console.receive_source(
        actor_id=actor, filename='settings.html', data=f'<html><body>{body}</body></html>'.encode(),
        content_type='text/html', ingest_kind='new', title='Synthetische richtlijn voor huidzorg',
        version='1', date='2026-12-17', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer])['snapshot_id']
    scope = {'actor_id': actor, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    return console, scope, view


def span(row):
    return {key: row[key] for key in ('block_id', 'start', 'end')}


def confirm(console, scope, view, role, *texts):
    current = context.read(console, **scope)
    ranges = [{**span(anchor(view, text)), 'quote': text} for text in texts]
    return context.save(console, actor_id=scope['actor_id'], request={
        'snapshot_id': scope['snapshot_id'], 'command_id': str(uuid4()), 'basis': current['basis'],
        'role': role, 'revision': current['fields'][role]['revision'], 'ranges': ranges,
    })


def card(view, statement, setting, fields):
    core = anchor(view, statement)
    evidence = {key: {'span': None, 'missing_reason': 'uncertain'} for key in FIELDS}
    evidence.update(type_evidence_spans={'core': True}, recommendation_evidence_span={'core': True})
    ranges, links = [core], []
    for role, field in fields.items():
        for row in field['ranges']:
            accept = role != 'scope' or row['quote'] == setting
            links.append({**span(row), 'role': role, 'revision': field['revision'], 'accepted': accept})
            if not accept:
                continue
            ranges.append({**span(row), 'quote': row['quote'], 'role': role})
            if role in ('scope', 'population'):
                name = 'scope_span' if role == 'scope' else 'target_group_span'
                evidence[name] = {'span': span(row), 'quote': row['quote'], 'missing_reason': None}
    request = command(view, ranges=ranges, status='ready')
    request['selection'].update(document_links=links, field_evidence=evidence)
    return request


def test_two_settings_stay_separate_after_local_edit_restart_and_build(guideline):
    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    confirm(console, scope, view, 'population', POPULATION)
    confirm(console, scope, view, 'scope', NURSING, HOME)
    confirm(console, scope, view, 'exception', EXCLUSION)
    fields = context.read(restart_production(console), **scope)['fields']
    assert [row['quote'] for row in fields['scope']['ranges']] == [NURSING, HOME]
    first = card(view, CHECK, NURSING, fields)
    annotation.save(console, actor_id=actor, **first)
    second = card(annotation.overview(console, **scope), RECORD, HOME, fields)
    annotation.save(console, actor_id=actor, **second)
    before = annotation.overview(console, **scope)['entries']
    assert [[r['quote'] for r in entry['ranges'] if r['role'] == 'scope'] for entry in before] == [
        [NURSING], [HOME]]

    # An older client cannot silently turn accepted proposals into local selections.
    legacy = correction_request(console, sid, first)
    del legacy['selection']['document_links']
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        annotation.save(console, actor_id=actor, **legacy)
    assert annotation.overview(console, **scope)['entries'] == before

    edit = correction_request(console, sid, first)
    edit['selection']['ranges'].append(anchor(view, LOCAL, role='condition'))
    saved = annotation.save(console, actor_id=actor, **edit)
    console = restart_production(console)
    assert annotation.save(console, actor_id=actor, **edit) == saved
    a, b = annotation.overview(console, **scope)['entries']
    assert a['revision'] == 2 and b == before[1]
    assert a['document_links'] == first['selection']['document_links']
    assert b['document_links'] == second['selection']['document_links']
    assert context.read(console, **scope)['fields'] == fields

    # Changing the available proposals cannot retroactively narrow an accepted card.
    narrower = confirm(console, scope, view, 'scope', HOME)
    assert narrower['revision'] == 2
    execute_build(console, actor, sid)
    console = restart_production(console)
    assert context.read(console, **scope)['fields']['scope'] == narrower
    objects = [o for o in console.snapshot_objects(sid) if o.get('metadata', {}).get('human_annotation')]
    assert len(objects) == 2
    built = {obj['content']['clean_text']: obj for obj in objects}
    assert set(built) == {CHECK, RECORD}
    for statement, entry, setting in [(CHECK, a, NURSING), (RECORD, b, HOME)]:
        metadata = built[statement]['metadata']
        expected = {'population': POPULATION, 'scope': setting, 'exception': EXCLUSION}
        if statement == CHECK:
            expected['condition'] = LOCAL
        bound = metadata['source_bound_context']['entries']
        assert len(bound) == len(expected)
        assert {item['annotation_role']: item['text'] for item in bound} == expected
        for item in bound:
            assert item['source_mapping'] and item['span'] == span(anchor(view, item['text']))
        proof = metadata['human_annotation']
        assert (proof['annotation_id'], proof['revision']) == (entry['annotation_id'], entry['revision'])
        with console.workflow_document_store._connect() as con:
            payload = con.execute(
                'SELECT payload FROM workflow.annotation_versions '
                'WHERE snapshot_id=%s AND annotation_id=%s AND revision=%s',
                (sid, proof['annotation_id'], proof['revision'])).fetchone()['payload']
        assert stable_hash(payload) == proof['payload_hash']
        assert payload['document_links'] == entry['document_links']
        assert [link['revision'] for link in payload['document_links'] if link['role'] == 'scope'] == [1, 1]


def test_stale_or_forged_document_link_cannot_create_a_card(guideline):
    console, scope, view = guideline
    old = confirm(console, scope, view, 'scope', HOME)
    current = confirm(console, scope, view, 'scope', HOME, NURSING)
    # The quote is still present, but the new card never saw the revised field.
    stale = card(view, RECORD, HOME, {'scope': old})
    # The forged anchor and its quote exist in the source but were never confirmed as a setting.
    forged = card(view, RECORD, LOCAL, {'scope': {
        'revision': current['revision'], 'ranges': [anchor(view, LOCAL, role='scope')]}})
    missing = card(view, RECORD, HOME, {'scope': current})
    missing['selection']['ranges'].pop()
    declined = card(view, RECORD, HOME, {'scope': current})
    declined['selection']['ranges'].append(anchor(view, NURSING, role='scope'))
    for request, error in [(stale, 'annotation_suggestion_stale'), (forged, 'annotation_suggestion_stale'),
                           (missing, 'annotation_selection_invalid'), (declined, 'annotation_selection_invalid')]:
        with pytest.raises(ConsoleError, match=error):
            annotation.save(console, actor_id=scope['actor_id'], **request)
        reopened = restart_production(console)
        loaded = annotation.overview(reopened, **scope)
        assert loaded['generation'] == 0 and not loaded['entries']
        assert context.read(reopened, **scope)['fields']['scope'] == current
