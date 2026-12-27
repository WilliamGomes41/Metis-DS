"""MET-360. Exercise the real read routes, editor and local provider boundary.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: beschikbaarheid
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
import io
import json
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.vorming import nox_command_routes as routes, nox_transcription, human_annotation_v1 as annotation
from tests.production_support import restart_production
from tests.test_browser_deploy_check import browser_server
from tests.test_human_annotation_postgres import anchor, command, source
from tests.test_nox_shell import check

pytestmark = pytest.mark.browser


def browser(tmp_path, fixture, *cases):
    for env in browser_server(tmp_path, 'tests.browser_nox_' + fixture + ':app'):
        for case in cases:
            check(env, case)


def client():
    app = FastAPI()
    routes.install(app, object(), lambda request: {'account_id': 'author'})
    return TestClient(app, cookies={routes.COOKIE: 'local'}, headers={'X-Nox': 'annotations'})


CONTEXT = dict(route='/annotations', snapshot_id='document-marker', annotation_id='card', revision=1,
               working_revision_id='work', generation=0, objects_revision='objects',
               extraction_hash='hash', normalization='norm')


def issue(http):
    data = dict(CONTEXT, action='preview', request_id=str(uuid4()), tab_id=str(uuid4()),
                context_id=str(uuid4()), selection_id=str(uuid4()))
    result = http.post('/raad/sessies', json=data)
    assert result.status_code == 200
    return dict(command=data, **result.json())


def submit(http, payload):
    response = http.post('/raad/opdrachten', json=payload)
    if response.status_code != 200:
        assert response.json() == {}
    return response.status_code


def test_access(tmp_path, monkeypatch):
    browser(tmp_path, 'commands_fixture', 'deny')
    monkeypatch.setattr(routes, 'authorize', lambda *_: True)
    with client() as http:
        payload = issue(http)
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(lambda _: submit(http, payload), range(2))) == [200, 403]
        payload = issue(http)
        monkeypatch.setattr(routes.time, 'time', lambda: payload['expires'])
        assert submit(http, payload) == 403


def test_minimal(monkeypatch, caplog, tmp_path):
    browser(tmp_path, 'explain_fixture', 'privacy')
    monkeypatch.setenv('OPENAI_API_KEY', 'private-key')
    monkeypatch.setenv('METIS_NOX_TRANSCRIPTION', '1')
    monkeypatch.setattr(routes, 'authorize', lambda *_: True)
    audio = b'\x1aE\xdf\xa3audio-marker'
    sent = []

    class Recorder:
        def open(self, request, timeout):
            sent.append(request)
            return io.BytesIO(b'{"text":"private-draft"}')

    monkeypatch.setattr(nox_transcription, 'build_opener', lambda *_: Recorder())
    with client() as http:
        response = http.post('/raad/transcriptie', content=audio, headers={
            'Content-Type': 'audio/webm', 'X-Nox-Context': quote(json.dumps(CONTEXT))})
        assert response.json() == {'text': 'private-draft'}
    request, = sent
    assert request.full_url == 'https://api.openai.com/v1/audio/transcriptions'
    assert request.data.count(audio) == 1
    assert request.data.count(b'Content-Disposition:') == 3
    for marker in ('document-marker', 'private-key', 'private-draft'):
        assert marker.encode() not in request.data
    logs = caplog.text + (tmp_path / 'server.log').read_text()
    for marker in ('document-marker', 'private-key', 'private-draft', 'audio-marker'):
        assert marker not in logs


def test_rollback(tmp_path, monkeypatch):
    for feature in ('SPEECH', 'COMMANDS', 'FOLLOW'):
        with monkeypatch.context() as settings:
            settings.setenv('METIS_NOX_' + feature, '0')
            directory = tmp_path / feature
            directory.mkdir()
            browser(directory, 'fixture', 'cards', 'help')


def test_audit(tmp_path, production_console):
    browser(tmp_path, 'annotate_fixture', 'edit_once', 'edit_stale')
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    request = command(view, ranges=[anchor(view, 'Controleer')])
    saved = annotation.save(console, actor_id=actor, **request)
    restarted = restart_production(console)
    assert annotation.save(restarted, actor_id=actor, **request) == saved
    assert annotation.overview(restarted, actor_id=actor, snapshot_id=sid)['generation'] == 1


def test_help_only_on_request(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, 'authorize', lambda *_: True)
    with client() as http:
        payload = issue(http)
        assert submit(http, dict(payload, cancel=True)) == 200
        assert submit(http, payload) == 403
        payload = issue(http)
        http.cookies.set(routes.COOKIE, 'replacement')
        assert submit(http, payload) == 403
        http.cookies.set(routes.COOKIE, 'local')
        payload = issue(http)
        http.cookies.clear()
        assert submit(http, payload) == 403
    with client() as restarted:
        assert submit(restarted, payload) == 403
    browser(tmp_path, 'annotate_fixture', 'edit_selection')
    monkeypatch.setenv('METIS_NOX_COMMANDS', '0')
    browser(tmp_path, 'fixture', 'cards')


def test_selection_lifetime(tmp_path):
    browser(tmp_path, 'source_fixture', 'isolation')
