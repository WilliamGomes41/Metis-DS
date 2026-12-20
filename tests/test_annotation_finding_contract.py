"""A finding is an explicit choice on one guideline, never a new serving category.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from src.console_error import ConsoleError
from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES
from src.vorming import human_annotation_v1 as annotation
from src.vorming.human_annotation_contract_v1 import _relationship_history, card_tasks
from src.vorming.human_annotation_preview_v1 import _validate
from src.vorming.source_bound_fields_v3 import FIELDS
from tests.test_human_annotation_postgres import anchor, command

FINDING = 'factual_finding'
CLAIM = 'Het verband met minder jeuk is onzeker.'


def selection(proof='GRADE laag', tasks=('K12',)):
    blocks = {k: {'block_id': k, 'text': text} for k, text in [('claim', CLAIM), ('grade', proof)]}
    fields = {k: {'span': None, 'missing_reason': 'uncertain'} for k in FIELDS}
    fields.update(type_evidence_spans={'core': True}, factual_claim_span={'core': True})
    core = dict(block_id='claim', start=0, end=len(CLAIM), quote=CLAIM, role='core')
    evidence = dict(block_id='grade', start=0, end=len(proof), quote=proof, role='evidence',
                    evidence_function='supported_by', tasks=list(tasks))
    return dict(status='ready', object_type=FINDING, ranges=[core, evidence], field_evidence=fields), blocks


def test_finding_question_is_a_proposal_with_its_own_tasks_only():
    assert FINDING not in CLOSED_OBJECT_TYPES
    tasks = card_tasks(FINDING)
    assert list(tasks) == ['K01', 'K02', 'K03', 'K04', 'K05', 'K06', 'K10', 'K12', 'K13']
    assert [t['label'] for t in tasks.values() if t['role'] == 'evidence'] == [
        'Wetenschappelijke onderbouwing', 'Bewijskracht', 'Deskundigenoordeel']
    schema = json.loads((Path(__file__).parents[1] / 'schemas/knowledge_object.schema.v1.4.json').read_text())
    for name in ('object_type', 'proposed_object_type', 'confirmed_object_type'):
        assert Draft202012Validator(schema['properties'][name]).is_valid(FINDING) == (name == 'proposed_object_type')
    rules = Draft202012Validator({'allOf': schema['allOf']})
    raw = {'proposed_object_type': FINDING}
    assert not rules.is_valid(raw)
    assert not rules.is_valid({**raw, 'metadata': {'source_bound_fields': {}, 'human_annotation': {}}})


@pytest.mark.parametrize('name', ['type_evidence_spans', 'factual_claim_span'])
@pytest.mark.parametrize('partial', [False, True])
def test_missing_or_shortened_claim_cannot_be_confirmed(name, partial):
    card, blocks = selection()
    card['field_evidence'][name] = (
        dict(span=dict(block_id='claim', start=0, end=3), quote='Het', missing_reason=None)
        if partial else dict(span=None, missing_reason='uncertain'))
    assert _validate({**card, 'status': 'draft'}, blocks)['status'] == 'draft'
    with pytest.raises(ConsoleError, match='annotation_finding_incomplete'):
        _validate(card, blocks)


@pytest.mark.parametrize('proof', ['Sterk – tegen', 'Sterk aanbevolen', 'Zwakke aanbeveling',
                                    'Sterkte van deze aanbeveling is sterk.', 'Sterk ontraden',
                                    'Sterk geadviseerd', 'Sterke aanbeveling tegen', 'Sterkte van het advies: sterk',
                                    'Zwak afgeraden', 'Dit advies is sterk.', 'Aanbevelingssterkte: zwak'])
def test_recommendation_stamp_is_not_certainty_of_a_finding(proof):
    card, blocks = selection(proof)
    assert _validate({**card, 'status': 'draft'}, blocks)['ranges'][1]['tasks'] == ['K12']
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        _validate(card, blocks)


@pytest.mark.parametrize('proof', ['GRADE zeer laag', 'Sterk bewijs', 'De bewijskracht is zwak.'])
def test_finding_accepts_grade_and_evidence_descriptions(proof):
    card, blocks = selection(proof)
    assert _validate(card, blocks)['ranges'][1]['tasks'] == ['K12']


@pytest.mark.parametrize('tasks', [[], ['K07'], ['K06'], ['K12', 'K12'], ['K08'], [{}], 'K10'])
def test_invalid_task_or_wrong_role_is_rejected(tasks):
    card, blocks = selection()
    card['ranges'][1]['tasks'] = tasks
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        _validate(card, blocks)


def test_one_evidence_anchor_keeps_distinct_functions_until_explicit_correction():
    card, blocks = selection('Onderzoek met lage bewijskracht.', ['K12', 'K10'])
    result = _validate(card, blocks)
    assert result['ranges'][1]['tasks'] == ['K10', 'K12']
    changed = {**card, 'object_type': 'recommendation', 'status': 'draft'}
    assert _validate(changed, blocks)['ranges'] == result['ranges']
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        _validate({**changed, 'status': 'ready'}, blocks)
    dropped = deepcopy(result)
    del dropped['ranges'][1]['tasks']
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        _relationship_history(result, dropped, 'test')
    del card['ranges'][1]['tasks']
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        _validate(card, blocks)


def test_wrong_profile_cannot_write_a_finding(production_console, tmp_path):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='author', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reader', password='fixture-only', roles=('reviewer',))['account_id']
    sid = console.receive_source(actor_id=actor, filename='article.html', content_type='text/html',
        data=f'<html><body><p>{CLAIM}</p></body></html>'.encode(), ingest_kind='new', title='Artikel',
        version='1', date='2026-12-17', live_url='', class_='artikel', family='test',
        named_reviewers=[reviewer])['snapshot_id']
    scope = dict(actor_id=actor, snapshot_id=sid)
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    before = annotation.overview(console, **scope)
    req = command(view, ranges=[anchor(view, CLAIM)])
    req['selection']['object_type'] = FINDING
    with pytest.raises(ConsoleError, match='annotation_selection_invalid'):
        annotation.save(console, actor_id=actor, **req)
    assert annotation.overview(console, **scope) == before
