"""Lifecycle proof for the read-only build overview on native PostgreSQL.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

import pytest
from starlette.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_build_v1 as build
from src.vorming import human_annotation_v1 as annotation
from src.vorming.source_processing_dispatch_v1 import claim
from src.vorming.worker_handover_v1 import native_attempt
from tests.production_support import restart_production
from tests.test_human_annotation_build_postgres import closing, saved_source
from tests.test_human_annotation_review_postgres import correction_request


@pytest.mark.parametrize('storage', ['legacy', 'v1'])
def test_status_is_document_scoped_and_follows_durable_build_history(
        tmp_path, monkeypatch, production_console, production_app, storage):
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', storage)
    if storage == 'v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, sid, saved = saved_source(
        production_console, tmp_path, review_option='uploader_sole', context_function='supported_by',
    )
    scope = {'actor_id': actor, 'snapshot_id': sid}

    def login(kernel, username='builder'):
        client = TestClient(production_app(kernel), base_url='https://testserver')
        response = client.post('/login', data={'username': username, 'password': 'human-build-secret'},
                               follow_redirects=False)
        assert response.status_code == 303
        return client

    def page(client, attempt=None):
        params = {'document': sid}
        if attempt:
            params['attempt'] = attempt
        response = client.get('/annotations/build', params=params)
        assert response.status_code == 200
        return response.text

    def status(client, attempt):
        response = client.get('/annotations/build/api', params={'document': sid, 'attempt': attempt})
        assert response.status_code == 200
        return response.json()

    client = login(console)
    assert 'Er is nog geen bouwopdracht voor dit document.' in page(client)
    with console.workflow_document_store._connect() as con:
        layout = con.execute(
            'SELECT document_storage_version, processing_storage_version FROM workflow.documents WHERE snapshot_id=%s',
            (sid,),
        ).fetchone()
        assert layout == {'document_storage_version': 1, 'processing_storage_version': 1}
        assert build.latest_build(con, sid) is None
    stopped = build.finalize(console, actor_id=actor, **closing(build.overview(console, **scope)))['attempt_id']
    assert 'Wacht op verwerking' in page(client)
    waiting = status(client, stopped)
    assert (waiting['completed_steps'], waiting['working_steps'], waiting['wait_seconds']) == (1, [], None)
    claimed = claim(console, snapshot_id=sid, attempt_id=stopped, actor_id=actor)
    assert '>Bezig<' in page(client)
    working = status(client, stopped)
    assert (working['completed_steps'], working['working_steps']) == (1, [2, 3])
    assert working['wait_seconds'] is not None and working['active_seconds'] is not None
    console._record_processing_failure(sid, stopped, ConsoleError('processing_attempt_expired'),
                                       claim_token=claimed['dispatch']['token'])
    stopped_page = page(client, stopped)
    # Een verlopen poging is een budgetstop: beheer handelt die af via een herstelactie.
    assert 'Gestopt · stap onbekend' in stopped_page and 'processing_attempt_expired' in stopped_page
    assert 'De beschikbare tijd voor deze bouwopdracht is verstreken.' in stopped_page
    assert 'Open Documentcontrole' not in stopped_page
    assert 'Technische details' in stopped_page
    assert 'Kennisobjecten gebouwd' not in stopped_page
    assert status(client, stopped)['working_steps'] == []

    running = build.finalize(console, actor_id=actor, **closing(build.overview(console, **scope)))['attempt_id']
    restarted = restart_production(console)
    client = login(restarted)
    assert 'Wacht op verwerking' in page(client)
    from src.workflows import review_card_inputs_postgres_v1 as card_inputs

    prepare_activation = card_inputs.prepare_activation
    observed = []

    def observe_before_activation(*args, **kwargs):
        proof_page = page(client, running)
        assert 'Kennisobjecten gebouwd' not in proof_page
        assert 'Naar Review' not in proof_page
        observed.append(status(client, running))
        return prepare_activation(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(card_inputs, 'prepare_activation', observe_before_activation)
        restarted.execute_source_selection(**scope, attempt=native_attempt(restarted, sid, running))
    assert observed and (observed[0]['completed_steps'], observed[0]['working_steps']) == (3, [4])
    assert observed[0]['message'] == 'Bezig · stap 4 van 4'
    completed = page(client)
    assert '>Geslaagd<' in completed
    assert '<dt>Kennisobjecten gebouwd</dt><dd>1</dd>' in completed, completed.split('<dl>')[1].split('</dl>')[0]
    assert '<dt>Klaar voor Review</dt><dd>1</dd>' in completed
    assert 'Naar Review' in completed
    assert stopped in completed
    assert '<h2>Geselecteerde bouwopdracht</h2>' in page(client, stopped)
    assert 'Open Documentcontrole' not in page(client, stopped)
    assert (status(client, running)['completed_steps'], status(client, running)['working_steps']) == (4, [])

    edit = correction_request(restarted, sid, saved)
    next(row for row in edit['selection']['ranges'] if row['role'] == 'evidence')['evidence_function'] = 'explains'
    annotation.save(restarted, actor_id=actor, **edit)
    stale = page(client, running)
    assert 'Deze opdracht hoort bij een eerdere bouw of annotatieversie.' in stale
    assert 'Naar Review' not in stale
    assert '<dt>Kennisobjecten gebouwd</dt><dd>1</dd>' in stale

    replacement = build.finalize(restarted, actor_id=actor, **closing(build.overview(restarted, **scope)))['attempt_id']
    restarted.execute_source_selection(**scope, attempt=native_attempt(restarted, sid, replacement))
    assert running in page(client)
    historical = page(client, running)
    assert '<h2>Geselecteerde bouwopdracht</h2>' in historical
    assert '<dt>Kennisobjecten gebouwd</dt><dd>1</dd>' in historical
    assert 'Naar Review' not in historical

    reviewer = next(row['account_id'] for row in restarted.list_accounts() if row['username'] == 'reviewer')
    other = restarted.receive_source(
        actor_id=actor, filename='other.html', content_type='text/html', class_='richtlijn',
        data=b'<p>Another source.</p>', ingest_kind='new', title='Other document', version='1.0',
        date='2026-11-26', live_url='', family='test', named_reviewers=[reviewer],
    )['snapshot_id']
    restarted.create_account(username='outsider', password='human-build-secret', roles=('reviewer',))
    outsider = login(restarted, 'outsider')
    for url in ('/annotations/build', '/annotations/build/api'):
        assert client.get(url, params={'document': other, 'attempt': running}).status_code >= 400
        assert outsider.get(url, params={'document': sid, 'attempt': running}).status_code >= 400
    with restarted.workflow_document_store._connect() as con:
        assert con.execute('SELECT count(*) AS n FROM workflow.annotation_build_commands WHERE snapshot_id=%s',
                           (sid,)).fetchone()['n'] == 3
