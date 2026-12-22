"""Nox against the real console, scoped browser worker and PostgreSQL.
# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
import socket
import subprocess
from threading import Barrier, Thread
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
import uvicorn

from src.vorming.formation_problems_v1 import collect
from tests.test_availability_repair import login
from tests.test_review_formation_problems import execute, received
from tests.test_view_check_postgres import configure

STATUS = '/raad/weergavecontrole'
START = '/inzicht/document/weergavecontrole'


@pytest.fixture
def case(tmp_path, production_console, monkeypatch):
    state, sid, author, reviewer, calls, *_ = received(tmp_path, production_console, monkeypatch)
    execute(state, sid, author, 'initial')
    attempt = state._processing_history_envelope(sid)['processing_attempts'][-1]['attempt_id']
    app = state._metis_test_application
    client = TestClient(app)
    login(client, 'reviewer')
    query = {'document': sid, 'attempt': attempt}

    def snapshot():
        return deepcopy((state._envelope(sid), state.snapshot_objects(sid, include_blocked=True),
                         state.object_review_bindings(sid), state.objects_revision(sid), calls))

    before = snapshot()
    yield app, client, query, author, reviewer
    assert snapshot() == before


def read(client, query):
    response = client.get(STATUS, params=query)
    assert response.status_code == 200 and 'no-store' in response.headers['cache-control']
    return response.json()


def start(client, form, origin='https://testserver'):
    return client.post(START, data=form, headers={'Origin': origin}, follow_redirects=False)


def test_document(case, tmp_path):
    app, client, query, author, reviewer = case
    store = configure(app, app.state.operations_kernel, None, tmp_path).store
    sid = query['document']
    form = read(client, query)['form']
    assert all(form[k] == v for k, v in query.items())
    assert start(client, form, 'https://other.invalid').status_code == 403
    assert not store.history(sid)
    second = TestClient(app)
    login(second, 'reviewer')
    other_form = read(second, query)['form']
    assert form['request_key'] != other_form['request_key']
    ready = Barrier(2)

    def submit(session, fields):
        ready.wait(timeout=10)
        return start(session, fields)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(submit, (client, second), (form, other_form)))
    assert [r.status_code for r in responses] == [303, 303]
    assert responses[0].headers['location'] == responses[1].headers['location']
    assert start(client, form).status_code == 303
    job, token = store.claim()
    assert job['owner_account_id'] == reviewer and job['context']['attempt_id'] == query['attempt']
    assert read(client, query)['checks'][0]['state'] == 'running'
    assert store.finish(job['id'], job['attempt'], token, {'checks': [{'verdict':'pass'}], 'reason':'completed'})
    for _ in range(2):
        result = read(client, query)['checks']
        assert len(result) == 1 and result[0]['id'] == job['id'] and result[0]['passed'] == 1
    assert len(store.history(sid)) == 1 and store.claim() is None
    # A different owner's job for the same context must stay out of the list.
    unrelated = store.register(author, sid, uuid4().hex, job['context'])
    assert store.cancel(unrelated['id'], author)
    assert read(client, query)['checks'] == result
    fill_history(store, reviewer, sid, job)
    assert read(client, query)['checks'] == result


def fill_history(store, reviewer, sid, job):
    # More than a page of unrelated history cannot displace the requested result.
    for index in range(21):
        other = dict(job['context'], revision=str(index))
        row = store.register(reviewer, sid, uuid4().hex, other)
        assert store.cancel(row['id'], reviewer)


def test_unavailable(case, tmp_path, monkeypatch):
    app, client, query, *_ = case
    assert read(client, query) == {'available': False, 'reason': 'not_configured'}
    service = configure(app, app.state.operations_kernel, None, tmp_path)
    form = read(client, query)['form']
    assert start(client, form).status_code == 303

    def timeout(command, **kwargs):
        assert command[1].endswith('scripts/view_check.cjs')
        raise subprocess.TimeoutExpired(command, kwargs['timeout'], output='secret')

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, 'run', timeout)
        service.execute_one()
    assert service.store.history(query['document'])[0]['result']['reason'] == 'browser_timeout'
    failed = read(client, query)['checks']
    assert len(failed) == 1 and failed[0]['state'] == 'failed' and failed[0]['passed'] == 0
    assert failed[0]['reason'] == 'browser_timeout' and 'secret' not in str(failed)
    outsider = TestClient(app)
    login(outsider, 'author')
    assert read(outsider, query) == {'available':False, 'reason':'not_named_reviewer'}
    assert start(outsider, form).status_code == 403
    unknown = read(client, dict(query, attempt='unknown'))
    assert not unknown['form'] and not unknown['checks']
    assert not read(client, dict(query, attempt=''))['checks']
    assert start(client, dict(form, attempt='', request_key=uuid4().hex)).status_code == 409
    assert len(service.store.history(query['document'])) == 1


@pytest.fixture
def browser(case, tmp_path):
    module = os.environ.get('METIS_PLAYWRIGHT_MODULE')
    if not module:
        pytest.skip('Browser proof requires Playwright')
    executable = os.environ.get('METIS_BROWSER_EXECUTABLE') or subprocess.check_output(
        ['node', '-p', 'require(process.env.METIS_PLAYWRIGHT_MODULE).chromium.executablePath()'], text=True).strip()
    app, _, query, *_ = case
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        origin = f'http://127.0.0.1:{sock.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app, log_level='critical', access_log=False))
        thread = Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(.01)
            assert server.started
            # Configure after startup so tests control the real worker's claim point.
            service = configure(app, app.state.operations_kernel, None, tmp_path/'evidence',
                                origin=origin, module=module, browser=executable)
            def run(scenario, check_id=''):
                subprocess.run(['node', 'tests/browser_nox_diagnostics.cjs', scenario],
                               env=dict(os.environ, METIS_BROWSER_BASE=origin, METIS_BROWSER_EXECUTABLE=executable,
                                        METIS_BROWSER_OUTPUT=str(tmp_path), CHECK_ID=check_id, **query), check=True, timeout=115)
            yield service, run
        finally:
            server.should_exit = True
            thread.join(6)


def test_frames(case, browser):
    service, run = browser
    run('frames')
    assert service.store.history(case[2]['document']) == []


def test_regression(case, browser):
    service, run = browser
    _, client, query, *_ = case
    assert start(client, read(client, query)['form'], service.config.origin).status_code == 303
    job, token = service.store.claim()
    checks = [
        {'id': 'inventory_identity', 'verdict': 'pass', 'expected': 1, 'observed': 1},
        {'id': 'review_links', 'verdict': 'fail', 'expected': 1, 'observed': 0},
        {'id': 'rendered_text', 'verdict': 'not_established', 'expected': 1, 'observed': 0},
    ]
    assert service.store.finish(job['id'], job['attempt'], token, {'checks': checks, 'reason': 'completed'})
    fill_history(service.store, job['owner_account_id'], query['document'], job)
    assert job['id'] not in {row['id'] for row in service.store.history(query['document'])}
    run('manual', job['id'])
    assert [row['state'] for row in read(client, query)['checks']] == ['queued', 'completed']


def test_help_only_on_request(case, browser):
    app, client, query, author, _ = case
    service, _ = browser
    state = app.state.operations_kernel

    def findings():
        return collect(state, actor_id=author, snapshot_id=query['document'])['problems']

    before = findings()
    assert any(p['code'] == 'semantic_evidence_literal_not_found' and p['spans'] for p in before)
    assert start(client, read(client, query)['form'], service.config.origin).status_code == 303
    service.execute_one()
    check, = read(client, query)['checks']
    assert check['state'] == 'completed' and check['passed'] == 8, check
    assert check['differences'] == check['not_established'] == 0
    assert findings() == before
    assert 'source_formation_incomplete' in state.publication_readiness(query['document'])['blockers']
