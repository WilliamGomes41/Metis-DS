"""#1630. Only an explicit guideline question can designate a finding.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import human_annotation_application_proposal_v1 as application
from src.vorming import human_annotation_suggestion_v1 as meaning
from src.vorming import human_annotation_v1 as annotation
from src.vorming.human_annotation_contract_v1 import card_tasks
from tests.test_human_annotation_postgres import anchor, command


FINDING = 'factual_finding'
INTRODUCTION = 'De studie rapporteert:'
COMPARISON = 'Bij volwassenen nam de pijn mogelijk af ten opzichte van placebo.'
UNCERTAINTY = 'Het verschil na 6 weken is onzeker.'
CONDITION = 'Alleen bij klachten.'
EVIDENCE = 'Dit blijkt uit het onderzoek.'
QUESTIONS = {
    'recommendation': ('Controleer de huid.',),
    'definition': ('Jeuk is een kriebelend gevoel.',),
    FINDING: (COMPARISON, UNCERTAINTY),
}


@pytest.fixture(autouse=True)
def no_provider(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('A local guideline question must not reach the general model')

    monkeypatch.setattr(meaning, 'load_llm_provider_config', forbidden)
    monkeypatch.setattr(meaning, 'logged_post_json', forbidden)


def _guideline(production_console, tmp_path, question):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='annotation-secret', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='observer', password='annotation-secret', roles=('reviewer',))
    paragraphs = (INTRODUCTION, *QUESTIONS[question], CONDITION, EVIDENCE, 'Sterk – tegen', 'Bewijskracht: laag.')
    data = '<html><body>' + ''.join(f'<p>{text}</p>' for text in paragraphs) + '</body></html>'
    sid = console.receive_source(actor_id=actor, filename='study.html', content_type='text/html', data=data.encode(),
        ingest_kind='new', title='Studie', version='1.0', date='2026-11-08', live_url='',
        class_='richtlijn', family='test', named_reviewers=[reviewer['account_id']])['snapshot_id']
    view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
    cmd = command(view, ranges=[anchor(view, text) for text in QUESTIONS[question]])
    cmd['selection']['object_type'] = question
    annotation.save(console, actor_id=actor, **cmd)
    return console, actor, sid, cmd


@pytest.mark.parametrize('question', QUESTIONS)
def test_explicit_guideline_questions_are_local_and_read_only(
        production_console, production_app, tmp_path, question):
    console, actor, sid, cmd = _guideline(production_console, tmp_path, question)
    scope = dict(actor_id=actor, snapshot_id=sid)
    initial = annotation.overview(console, **scope)
    body = dict(snapshot_id=sid, annotation_id=cmd['annotation_id'], revision=1, question=question,
                basis={key: initial[key] for key in meaning.BASIS})
    client = TestClient(production_app(console), base_url='https://testserver')
    client.post('/login', data={'username': 'annotator', 'password': 'annotation-secret'})
    tasks = ('K11',) if question == 'definition' else ('K04', 'K10')
    rows = []
    missing = {key: value for key, value in body.items() if key != 'question'}
    for route in ('suggest', 'application-proposal'):
        path = '/annotations/' + route
        for _ in range(2):
            assert client.post(path, json=missing).status_code == 422
        assert client.post(path, json={**missing, 'revision': 2}).status_code == 409
    assert client.post('/annotations/application-proposal', json=body).status_code == 422
    for task in (None, *tasks):
        path = '/annotations/application-proposal' if task else '/annotations/suggest'
        query = dict(body, task=task) if task else body
        response = client.post(path, json=query)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['basis'] == body['basis'] and result['revision'] == 1
        assert client.post(path, json=query).json() == result
        assert client.post(path, json={**query, 'revision': 2}).status_code == 409
        for other in QUESTIONS.keys() - {question}:
            assert client.post(path, json={**query, 'question': other}).status_code == 422
        if task:
            assert result['task'] == task
            rows.extend(result['proposals'])
        else:
            proposal = result
            assert proposal['object_type'] == question
    assert [(row['task'], row['quote']) for row in rows] == (
        [] if question == 'definition' else [('K04', CONDITION), ('K10', EVIDENCE)])
    assert all(row['role'] == card_tasks(question)[row['task']]['role'] for row in rows)
    assert annotation.overview(console, **scope) == initial
    assert console.snapshot_objects(sid, include_blocked=True) == []
    if question == FINDING:
        fields = proposal['field_evidence']
        assert {k: v for k, v in fields.items() if v.get('core') or v.get('span')} == {
            'type_evidence_spans': {'core': True}, 'factual_claim_span': {'core': True}}
        assert proposal['recommendation_semantics'] is None and proposal['open_points'] == []
        # Persist only through the ordinary human save. The introduction remains a separate decision.
        cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=initial['generation'])
        cmd['selection'].update(field_evidence=fields)
        annotation.save(console, actor_id=actor, **cmd)
        [saved] = annotation.overview(console, **scope)['entries']
        assert saved['object_type'] == question and saved['field_evidence'] == fields
        assert [row['quote'] for row in saved['ranges']] == [COMPARISON, UNCERTAINTY]
        [intro] = annotation.check_current(console, **scope, annotation_id=cmd['annotation_id'])['proposals']
        assert intro['quote'] == INTRODUCTION and intro['role'] == 'list_introduction'


@pytest.mark.parametrize('route', [meaning.suggest, application.suggest])
def test_authority_and_concurrent_switch_are_checked_on_both_routes(
        production_console, tmp_path, monkeypatch, route):
    console, actor, sid, cmd = _guideline(production_console, tmp_path, FINDING)
    outsider = console.create_account(username='outsider', password='annotation-secret', roles=('reviewer',))
    initial = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    body = dict(snapshot_id=sid, annotation_id=cmd['annotation_id'], revision=1, question=FINDING,
                basis={key: initial[key] for key in meaning.BASIS})
    if route is application.suggest:
        body['task'] = 'K04'
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        route(console, actor_id=outsider['account_id'], request=body)
    basis = meaning.editor.basis

    def switch_before_final_check(*args, **kwargs):
        cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=initial['generation'])
        cmd['selection']['object_type'] = 'definition'
        annotation.save(console, actor_id=actor, **cmd)
        return basis(*args, **kwargs)

    monkeypatch.setattr(meaning.editor, 'basis', switch_before_final_check)
    with pytest.raises(ConsoleError, match='annotation_suggestion_stale'):
        route(console, actor_id=actor, request=body)
    [saved] = annotation.overview(console, actor_id=actor, snapshot_id=sid)['entries']
    assert saved['revision'] == 2 and saved['object_type'] == 'definition'


@pytest.mark.parametrize('route', [meaning.suggest, application.suggest])
@pytest.mark.parametrize('profile,stored,question', [
    ('protocol', FINDING, FINDING),
    ('richtlijn', 'explanation', FINDING),
    ('richtlijn', None, FINDING),
    ('richtlijn', FINDING, 'explanation'),
    ('richtlijn', FINDING, None),
    ('richtlijn', FINDING, [FINDING]),
    ('richtlijn', 'explanation', 'explanation'),
    ('richtlijn', 'condition', 'condition'),
    ('richtlijn', 'exception', 'exception'),
])
def test_wrong_profile_unselected_or_forged_card_is_rejected(monkeypatch, route, profile, stored, question):
    basis = dict.fromkeys(meaning.BASIS, 'value')
    basis['generation'] = 1
    entry = {'annotation_id': 'a', 'revision': 1, 'object_type': stored}
    view = {**basis, 'document_class': profile, 'entries': [entry]}
    monkeypatch.setattr(meaning.editor, 'overview', lambda *args, **kwargs: view)
    body = dict(snapshot_id='value', annotation_id='a', revision=1, basis=basis, question=question)
    if profile == 'richtlijn':
        with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
            route(None, actor_id='owner', request={k: v for k, v in body.items() if k != 'question'})
    if route is application.suggest:
        body['task'] = 'K04'
    with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
        route(None, actor_id='owner', request=body)


def test_model_cannot_select_a_finding_even_when_the_card_can_store_one():
    assert FINDING not in meaning.schema()['properties']['object_type']['enum']
