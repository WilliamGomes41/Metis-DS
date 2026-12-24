"""MET-401. A single Chromium workflow plus an independent database restart.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from src.console_error import ConsoleError
from src.vorming import annotation_document_context_v1 as context
from tests.production_support import restart_production
from tests.test_annotation_document_context_postgres import field
from tests.test_human_annotation_postgres import source


@pytest.fixture(scope='module')
def observations(tmp_path_factory):
    if not (os.environ.get('METIS_BROWSER_EXECUTABLE') or os.environ.get('METIS_PLAYWRIGHT_MODULE')):
        pytest.skip('Requires Chromium or the Playwright browser job')
    root = Path(__file__).resolve().parents[1]
    output = tmp_path_factory.mktemp('guideline')
    with socket.socket() as port:
        port.bind(('127.0.0.1', 0))
        base = f'http://127.0.0.1:{port.getsockname()[1]}'
    env = dict(os.environ, METIS_BROWSER_BASE=base, METIS_BROWSER_OUTPUT=str(output))
    with (output/'server.log').open('w') as log:
        server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'tests.browser_annotation_suggestions_fixture:app',
                                   '--host', '127.0.0.1', '--port', base.split(':')[-1]],
                                  cwd=root, env=env, stdout=log, stderr=log)
        try:
            for _ in range(200):
                try:
                    with urllib.request.urlopen(base+'/browser-manifest', timeout=2):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                pytest.fail((output/'server.log').read_text())
            subprocess.run([env.get('METIS_BROWSER_NODE', 'node'), 'tests/browser_guideline_step.cjs'],
                           env=env, cwd=root, check=True, timeout=120)
            return json.loads((output/'guideline.json').read_text())
        finally:
            server.terminate()
            server.wait(timeout=15)


@pytest.mark.parametrize('criterion', [f'AC{i}' for i in (*range(27, 40), 60, 62)])
def test_guideline_step(observations, criterion):
    assert observations[criterion] is True


def test_confirm_atomic_retry_and_restart(production_console, tmp_path, monkeypatch):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    for draft in (field(view, 'population', 'Onderzoek'), field(view, 'scope', 'Alleen'), field(view, 'exception')):
        context.save(console, actor_id=actor, request=draft)
    snapshot = context.read(console, actor_id=actor, snapshot_id=sid)
    request = {'snapshot_id': sid, 'basis': snapshot['basis'], 'revisions': dict.fromkeys(context.DOCUMENT_ROLES, 1)}
    with pytest.raises(ConsoleError, match='annotation_write_conflict'):
        context.confirm(console, actor_id=actor, request=request)
    context.save(console, actor_id=actor, request={**field(view, 'exception', revision=1), 'absent': True})
    with pytest.raises(ConsoleError, match='annotation_write_conflict'):
        context.confirm(console, actor_id=actor, request=request)
    request['revisions']['exception'] = 2
    reviewer = console.create_account(username='outside', password='annotation-secret', roles=('reviewer',))
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        context.confirm(console, actor_id=reviewer['account_id'], request=request)
    before = context.read(console, actor_id=actor, snapshot_id=sid)
    store = console.workflow_document_store.document_context
    append = store.append

    def interrupt(con, record):
        if record['role'] == 'scope':
            raise RuntimeError('interrupted')
        append(con, record)

    with monkeypatch.context() as patch:
        patch.setattr(store, 'append', interrupt)
        with pytest.raises(RuntimeError, match='interrupted'):
            context.confirm(console, actor_id=actor, request=request)
    assert context.read(console, actor_id=actor, snapshot_id=sid) == before
    assert context.confirm(console, actor_id=actor, request=request) == {'confirmed': True}
    resumed = restart_production(console)
    assert context.confirm(resumed, actor_id=actor, request=request) == {'confirmed': True}
    locked = context.read(resumed, actor_id=actor, snapshot_id=sid)
    assert locked['fields']['exception'] == {'revision': 3, 'absent': True, 'ranges': [], 'confirmed': True}
    assert locked['fields']['scope']['ranges'] == before['fields']['scope']['ranges']
    with pytest.raises(ConsoleError, match='annotation_write_conflict'):
        context.save(resumed, actor_id=actor, request=field(view, 'scope', revision=2))
    assert context.read(resumed, actor_id=actor, snapshot_id=sid) == locked
