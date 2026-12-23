"""A spoken draft is not an edit or a reusable permit."""
import json
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.console.origin_policy import console_allows
from src.vorming import nox_command_routes as routes, nox_transcription as provider


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    routes.install(app, object(), lambda request: {'account_id': 'researcher'})
    monkeypatch.setenv('METIS_NOX_TRANSCRIPTION', '1')
    monkeypatch.setenv('OPENAI_API_KEY', 'dummy')
    monkeypatch.setattr(routes, 'authorize', lambda *args: True)
    monkeypatch.setattr(provider, 'transcribe', lambda *_: pytest.fail('unexpected API call'))
    context = dict(route='/annotations', snapshot_id='s', annotation_id='a', revision=1,
                   working_revision_id='r', generation=0, objects_revision='o',
                   extraction_hash='e', normalization='n')
    with TestClient(app, cookies={routes.COOKIE: 'test'}, headers={
        'Content-Type': 'audio/webm', 'X-Nox': 'annotations',
        'X-Nox-Context': quote(json.dumps(context)),
    }) as test:
        yield test


PATH = '/raad/transcriptie'
AUDIO = b'\x1aE\xdf\xa3test'


def test_disabled_and_denied(client, monkeypatch):
    assert not console_allows({}, '', method='POST', path=PATH, local_origin='https://local')
    assert client.post(PATH, content=AUDIO, headers={'X-Nox': ''}).status_code == 403
    monkeypatch.setattr(routes, 'authorize', lambda *_: False)
    assert client.post(PATH, content=AUDIO).status_code == 409
    monkeypatch.delenv('METIS_NOX_TRANSCRIPTION')
    assert client.post(PATH, content=AUDIO).status_code == 403


def test_bounded_input(client):
    assert client.post(PATH, content=AUDIO, headers={'X-Nox-Context': '{}'}).status_code == 422
    assert client.post(PATH, content=AUDIO, headers={'Content-Type': 'text/plain'}).status_code == 415
    assert client.post(PATH, content=b'invalid').status_code == 422
    assert client.post(PATH, content=AUDIO + bytes(512000)).status_code == 413


def test_recheck_after_transcription(client, monkeypatch):
    def stale(*_):
        monkeypatch.setattr(routes, 'authorize', lambda *_: False)
        return 'stale draft'
    monkeypatch.setattr(provider, 'transcribe', stale)
    response = client.post(PATH, content=AUDIO)
    assert response.status_code == 409
    assert 'draft' not in response.text


def test_text_only(client, monkeypatch):
    monkeypatch.setattr(provider, 'transcribe', lambda *_: 'Waarom kan ik niet opslaan?')
    response = client.post(PATH, content=AUDIO)
    assert response.json() == {'text': 'Waarom kan ik niet opslaan?'}
    assert 'no-store' in response.headers['cache-control']


def test_failure_does_not_echo_provider_content(client, monkeypatch):
    def unavailable(*_):
        raise OSError('private content')
    monkeypatch.setattr(provider, 'transcribe', unavailable)
    response = client.post(PATH, content=AUDIO)
    assert response.status_code == 502
    assert response.json() == {}
