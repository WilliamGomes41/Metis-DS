"""HTTP boundaries for annotations and Nox, without a speech or model service.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from html import escape
import json
from unittest.mock import Mock
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import human_annotation_ui_v1 as ui, human_annotation_source_v1 as source
from src.vorming import human_annotation_application_proposal_v1 as proposal
from src.vorming import human_annotation_suggestion_v1 as suggestion
from src.vorming import nox_command_routes as nox


ACTOR = {'account_id': 'author'}
CARD = dict(route='/annotations', snapshot_id='document', annotation_id='card', revision=1,
            working_revision_id='work', generation=0, objects_revision='objects',
            extraction_hash='hash', normalization='norm')
COMMAND = dict(CARD, action='preview', request_id=str(uuid4()), tab_id=str(uuid4()),
               context_id=str(uuid4()), selection_id=None)
AUDIO = dict(content=b'\x1aE\xdf\xa3audio', headers={
    'Content-Type': 'audio/webm', 'X-Nox-Context': quote(json.dumps(CARD))})


@pytest.fixture
def http(monkeypatch):
    app = FastAPI()
    session = Mock(return_value=ACTOR)
    ui.install(app, object(), session, lambda body, **kw: body, lambda *_: '', escape, dispatcher=None)
    monkeypatch.setattr(nox.nox_transcription, 'enabled', lambda: True)
    monkeypatch.setattr(nox.nox_transcription, 'transcribe', lambda *_: pytest.fail('unexpected audio'))
    monkeypatch.setattr(nox.editor, 'basis', lambda *a, **kw: {'revision': CARD['revision']})
    with TestClient(app, cookies={nox.COOKIE: 'session'}, headers={'X-Nox': 'annotations'}) as client:
        yield client, session


def permit(client):
    result = client.post('/raad/sessies', json=COMMAND)
    assert result.status_code == 200
    return dict(command=COMMAND, **result.json())


def annotation_requests():
    card = dict(snapshot_id='document', annotation_id='card', revision=1,
                basis={key: CARD[key] for key in suggestion.BASIS})
    save = dict(snapshot_id='document', command_id=str(uuid4()), annotation_id='card',
                expected_revision=1, expected_generation=0, extraction_hash='hash',
                normalization='norm', selection=dict(status='draft', object_type='recommendation',
                                                      ranges=[], evidence_not_applicable=False))
    return [
        ('POST', '/annotations/source', dict(data=dict(document='document', command_id=str(uuid4()),
                                                        expected_revision='objects'))),
        ('GET', '/annotations/check', dict(params=dict(document='document', annotation='card'))),
        ('POST', '/annotations/application-proposal/answer', dict(json=dict(accepted={}, declined={}))),
        ('POST', '/annotations/application-proposal', dict(json=card)),
        ('POST', '/annotations/suggest', dict(json=card)),
        ('POST', '/annotations/api', dict(json=save)),
    ]


def fail_annotation_operations(monkeypatch, code):
    for module, name in [(source, 'reserve'), (ui.domain, 'check_current'), (ui.domain, 'save'),
                         (proposal, 'record_answers'), (proposal, 'suggest'), (suggestion, 'suggest')]:
        monkeypatch.setattr(module, name, Mock(side_effect=ConsoleError(code)))


def test_session_and_permission_errors(http, monkeypatch):
    client, session = http
    for code, status in [('not_authenticated', 401), ('researcher_role_required', 403),
                         ('reviewer_not_named_on_snapshot', 403)]:
        session.side_effect = None
        payload = permit(client)
        session.side_effect = ConsoleError(code)
        for path, options in [('sessies', dict(json=COMMAND)), ('opdrachten', dict(json=payload)),
                              ('transcriptie', AUDIO)]:
            response = client.post('/raad/' + path, **options)
            assert response.status_code == status and response.json() == {}
            assert response.headers['cache-control'] == 'private, no-store'
        session.side_effect = None
        fail_annotation_operations(monkeypatch, code)
        for method, path, options in annotation_requests():
            response = client.request(method, path, **options)
            assert response.status_code == status, path
            if path == '/annotations/source':
                assert response.headers['content-type'].startswith('text/html')
            else:
                assert response.json()['error'] == code
            if path != '/annotations/api':
                assert response.headers['cache-control'] == 'no-store'


def test_stale_card_and_invalid_input(http, monkeypatch):
    client, _ = http
    for result in [{'revision': 2}, ConsoleError('annotation_suggestion_stale'),
                   ConsoleError('annotation_representation_stale'), ConsoleError('annotation_objects_stale')]:
        monkeypatch.setattr(nox.editor, 'basis', Mock(side_effect=[result, result]))
        for response in [client.post('/raad/opdrachten', json=permit(client)),
                         client.post('/raad/transcriptie', **AUDIO)]:
            assert response.status_code == 409 and response.json() == {}
    monkeypatch.setattr(nox.editor, 'basis', lambda *a, **kw: {'revision': 1})
    for path in ('sessies', 'opdrachten'):
        assert client.post('/raad/' + path, json={}).status_code == 422
    assert client.post('/raad/transcriptie', headers=AUDIO['headers'], content=b'bad').status_code == 422


def test_permits_and_transcription_recheck(http, monkeypatch):
    client, session = http
    assert client.post('/raad/sessies', json=COMMAND, headers={'X-Nox': ''}).status_code == 403
    ticket = permit(client)
    assert client.post('/raad/opdrachten', json=ticket, headers={'X-Nox': ''}).status_code == 403
    assert client.post('/raad/transcriptie', content=AUDIO['content'],
                       headers={**AUDIO['headers'], 'X-Nox': ''}).status_code == 403
    session.return_value = {'account_id': 'other'}
    assert client.post('/raad/opdrachten', json=ticket).status_code == 403
    session.return_value = ACTOR
    assert client.post('/raad/opdrachten', json=ticket).status_code == 403
    monkeypatch.setattr(nox.nox_transcription, 'transcribe', lambda *_: 'private')
    for after, status in [(ConsoleError('not_authenticated'), 401), ({'account_id': 'other'}, 403)]:
        session.side_effect = [ACTOR, after]
        response = client.post('/raad/transcriptie', **AUDIO)
        assert response.status_code == status and response.json() == {}
    session.side_effect = None
    monkeypatch.setattr(nox.editor, 'basis', Mock(side_effect=[{'revision': 1}, {'revision': 2}]))
    response = client.post('/raad/transcriptie', **AUDIO)
    assert response.status_code == 409 and response.json() == {}


def test_revoked_session_in_console(production_console, production_app, monkeypatch):
    console = production_console()
    console.create_account(username='author', password='annotation-secret', roles=('researcher',))
    monkeypatch.setattr(nox.nox_transcription, 'enabled', lambda: True)
    monkeypatch.setattr(nox.nox_transcription, 'transcribe', lambda *_: pytest.fail('unexpected audio'))
    with TestClient(production_app(console), base_url='https://testserver',
                    headers={'Origin': 'https://testserver', 'X-Nox': 'annotations'}) as client:
        login = client.post('/login', data={'username': 'author', 'password': 'annotation-secret'},
                            follow_redirects=False)
        assert login.status_code == 303
        payload = permit(client)
        # Revoke server-side while the client still presents the original cookie and ticket.
        console.logout(client.cookies[nox.COOKIE])
        for method, path, options in annotation_requests():
            response = client.request(method, path, **options)
            assert response.status_code == 401, path
            if path.endswith('/answer'):
                assert response.json() == {'error': 'not_authenticated'}
            else:
                assert response.headers['content-type'].startswith('text/html')
        for path, options in [('sessies', dict(json=COMMAND)), ('opdrachten', dict(json=payload)),
                              ('transcriptie', AUDIO)]:
            response = client.post('/raad/' + path, **options)
            assert response.status_code == 401 and response.json() == {}


def test_route_specific_fallbacks(http, monkeypatch):
    client, _ = http
    fail_annotation_operations(monkeypatch, 'unexpected')
    for (method, path, options), status in zip(annotation_requests(), [409, 409, 422, 503, 503, 422], strict=True):
        assert client.request(method, path, **options).status_code == status, path
    monkeypatch.setattr(nox.editor, 'basis', Mock(side_effect=ConsoleError('unexpected')))
    assert client.post('/raad/opdrachten', json=permit(client)).status_code == 403
    assert client.post('/raad/transcriptie', **AUDIO).status_code == 403
