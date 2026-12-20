"""MET-314. Current guideline input, old cards and transaction boundaries.

# release-control-evidence: scope/belofte toegang kwaliteit slop releasebewijs
# release-control-evidence: opslag concurrent stale recovery
"""
from copy import deepcopy
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import human_annotation_v1 as annotation
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command, prior_guideline_card, source


def test_stale_guideline_forms_cannot_start_or_retype_a_card(production_console, production_app, tmp_path):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    scope = dict(actor_id=actor, snapshot_id=sid)
    request = command(view, ranges=[anchor(view, 'Controleer')])
    with TestClient(production_app(console), base_url='https://testserver') as client:
        assert client.post('/login', data={'username': 'annotator', 'password': 'annotation-secret'}).is_success
        receipt = client.post('/annotations/api', json=request)
        assert receipt.status_code == 200
        before = annotation.overview(console, **scope)
        for existing in (False, True):
            stale = command(before, ranges=[anchor(view, 'Onderzoek')])
            if existing:
                stale.update(annotation_id=request['annotation_id'], expected_revision=1)
            for kind in (None, 'explanation', 'condition', 'exception'):
                stale['selection']['object_type'] = kind
                refused = client.post('/annotations/api', json=stale)
                assert refused.status_code == 409
                assert refused.json()['error'] == 'annotation_client_contract_stale'
        assert client.post('/annotations/api', json=request).json() == receipt.json()
    resumed = restart_production(console)
    assert annotation.overview(resumed, **scope) == before
    with resumed.workflow_document_store._connect() as con:
        assert con.execute('SELECT count(*) AS n FROM workflow.annotation_commands WHERE snapshot_id=%s',
                           (sid,)).fetchone()['n'] == 1


def test_previous_type_reopens_and_allows_correction_without_reclassifying(production_console, tmp_path):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    request = command(view, ranges=[anchor(view, 'Onderzoek')])
    request['selection']['object_type'] = 'explanation'
    receipt = prior_guideline_card(console, actor, request)
    resumed = restart_production(console)
    assert annotation.save(resumed, actor_id=actor, **request) == receipt
    saved, = annotation.overview(resumed, actor_id=actor, snapshot_id=sid)['entries']
    assert (saved['revision'], saved['object_type'], saved['status']) == (1, 'explanation', 'draft')
    assert saved['ranges'][0]['quote'] == request['selection']['ranges'][0]['quote']
    correction = dict(deepcopy(request), command_id=str(uuid4()), expected_revision=1, expected_generation=1)
    correction['selection']['object_type'] = 'condition'
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        annotation.save(resumed, actor_id=actor, **correction)
    correction['selection'].update(object_type='explanation', status='uncertain')
    assert annotation.save(resumed, actor_id=actor, **correction)['revision'] == 2
    changed, = annotation.overview(restart_production(resumed), actor_id=actor, snapshot_id=sid)['entries']
    assert changed['object_type'] == saved['object_type'] and changed['ranges'] == saved['ranges']
    assert changed['status'] == 'uncertain'


def test_untyped_draft_keeps_pending_text_until_the_question_is_chosen(production_console, tmp_path):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    scope = dict(actor_id=actor, snapshot_id=sid)
    original = command(view)
    pending = anchor(view, 'Onderzoek')
    original['selection'].update(object_type=None, pending_range=pending)
    prior_guideline_card(console, actor, original)
    resumed = restart_production(console)
    before = annotation.overview(resumed, **scope)
    entry, = before['entries']
    assert entry['object_type'] is None and entry['pending_range']['quote'] == pending['quote']
    edit = dict(deepcopy(original), command_id=str(uuid4()), expected_revision=1, expected_generation=1)
    edit['selection'].update(ranges=[pending], pending_range=None)
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        annotation.save(resumed, actor_id=actor, **edit)
    assert annotation.overview(resumed, **scope) == before
    edit['selection']['object_type'] = 'factual_finding'
    annotation.save(resumed, actor_id=actor, **edit)
    saved, = annotation.overview(restart_production(resumed), **scope)['entries']
    assert saved['object_type'] == 'factual_finding' and saved['revision'] == 2
    assert saved['ranges'] == [entry['pending_range']]


def test_old_evidence_is_preserved_but_new_evidence_requires_a_function(production_console, tmp_path):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    scope = dict(actor_id=actor, snapshot_id=sid)
    proof = anchor(view, 'Onderzoek', role='evidence', function='explains')
    request = command(view, ranges=[anchor(view, 'Controleer'), proof])
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        annotation.save(console, actor_id=actor, **request)
    prior_guideline_card(console, actor, request)
    edit = dict(deepcopy(request), expected_revision=1, expected_generation=1, command_id=str(uuid4()))
    edit['selection']['status'] = 'uncertain'
    edit['selection']['ranges'][1]['relationship_id'] = annotation.relationship_id(request['annotation_id'], proof)
    annotation.save(console, actor_id=actor, **edit)
    before = annotation.overview(console, **scope)
    assert 'tasks' not in before['entries'][0]['ranges'][1]
    edit.update(expected_revision=2, expected_generation=2, command_id=str(uuid4()))
    replacement = anchor(view, 'Alleen', role='evidence', function='explains')
    replacement['relationship_id'] = annotation.relationship_id(request['annotation_id'], replacement)
    edit['selection']['ranges'][1] = replacement
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        annotation.save(console, actor_id=actor, **edit)
    assert annotation.overview(restart_production(console), **scope) == before
    edit['selection']['ranges'][1]['tasks'] = ['K08', 'K09']
    annotation.save(console, actor_id=actor, **edit)
    saved, = annotation.overview(restart_production(console), **scope)['entries']
    assert saved['ranges'][1]['tasks'] == ['K08', 'K09']
