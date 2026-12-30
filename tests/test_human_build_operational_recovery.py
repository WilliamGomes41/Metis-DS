"""Operational recovery at the existing terminal writes and personal routes.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: releasebewijs
"""
from datetime import datetime, timedelta
from html import unescape
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi.testclient import TestClient
import psycopg
import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_build_v1 as build
from src.vorming import human_annotation_recovery_v1 as recovery
from src.vorming import worker_handover_v1 as worker
from src.workflows import review_card_inputs_postgres_v1 as activation
from tests.production_support import restart_production
from tests.test_human_annotation_build_postgres import closing, saved_source


PASSWORD = 'human-build-secret'


def make_operators(console, configure):
    accounts = []
    for username, setting in [('primary', 'PRIMARY'), ('backup', 'BACKUP')]:
        account = console.create_account(username=username, password=PASSWORD, roles=('publisher',))
        configure.setenv(f'METIS_BUILD_RECOVERY_{setting}_ACCOUNT_ID', account['account_id'])
        accounts.append(account['account_id'])
    return accounts


def reserve(console, actor, sid):
    return build.finalize(console, actor_id=actor, **closing(build.overview(
        console, actor_id=actor, snapshot_id=sid)))['attempt_id']


def stop(console, actor, sid, attempt_id, boundary, monkeypatch):
    attempt = worker.native_attempt(console, sid, attempt_id)
    if boundary == 'expiry':
        with monkeypatch.context() as patch:
            patch.setattr(worker, 'now', lambda: datetime.fromisoformat(attempt['expires_at']) + timedelta(seconds=1))
            assert worker.discover(console, sid, attempt) is None
        return

    def refuse(*args, **kwargs):
        raise ConsoleError('freeze_bytes_missing' if boundary == 'source' else 'processing_dependency_failed')

    with monkeypatch.context() as patch:
        if boundary == 'unknown':
            claim = worker.claim_native(console, sid, attempt_id, worker_seconds=180)
            console._record_processing_failure(sid, attempt_id, RuntimeError('private diagnostic'),
                                               claim_token=claim['dispatch']['token'])
        else:
            if boundary == 'source':
                patch.setattr(console, '_verified_source_bytes', refuse)
            else:
                patch.setattr(activation, 'prepare_activation', refuse)
            with pytest.raises(ConsoleError):
                console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=attempt)


def login(client, username):
    assert client.post('/login', data={'username': username, 'password': PASSWORD},
                       follow_redirects=False).status_code == 303


@pytest.mark.parametrize('boundary,category,step', [
    ('expiry', 'deadline', None), ('source', 'source', 2),
    ('activation', 'activation', 4), ('unknown', 'unknown', None),
])
def test_stop_assignment_survives_restart_and_handoff(
        production_console, production_app, tmp_path, monkeypatch, boundary, category, step):
    console, actor, sid, _ = saved_source(production_console, tmp_path)
    primary, _ = make_operators(console, monkeypatch)
    attempt = reserve(console, actor, sid)
    stop(console, actor, sid, attempt, boundary, monkeypatch)
    restarted = restart_production(console)
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    tasks = FormationTaskStore(restarted.workflow_document_store)
    recorded = tasks.native_attempt(sid, attempt, for_checkpoint=True)['diagnostic']['annotation_recoveries']
    finding, = recorded
    assert (finding['category'], finding['step'], finding['assignee_id']) == (category, step, primary)
    assert 'private diagnostic' not in str(finding)
    restarted._record_processing_failure(sid, attempt, RuntimeError(), claim_token='stale')
    app = production_app(restarted)
    build_path = '/annotations/build?' + urlencode({'document': sid, 'attempt': attempt})
    with TestClient(app) as operator, TestClient(app) as builder:
        login(operator, 'primary')
        login(builder, 'builder')
        assert operator.get('/health/build-recovery').json() == {'status': 'ok'}
        status = builder.get(build_path)
        assert recovery.TECHNICAL_REASONS[category] in status.text
        assert 'Technisch beheer' in status.text and 'Open herstelactie' not in status.text
        if step:
            assert f'data-build-step="{step}" data-step-state="stopped"' in status.text
        else:
            assert 'Gestopt · stap onbekend' in status.text
        href, = re.findall(r'href="([^"]+)"[^>]*>Open herstelactie', operator.get('/').text)
        href = unescape(href)
        assert builder.get(href).status_code == 404
        assert operator.get(build_path).status_code >= 400
        details = operator.get(href)
        assert details.status_code == 200 and '<details>' in details.text
        assert recovery.TECHNICAL_REASONS[category] in details.text and 'Menselijke opbouw' not in details.text
        form = {key: values[0] for key, values in parse_qs(urlsplit(href).query).items()}
        form['attempt'] = form.pop('recovery')
        form['recipient'] = actor
        assert builder.post('/annotations/build/recovery', data=form).status_code == 409
        assert operator.post('/annotations/build/recovery', data={**form, 'recipient': primary}).status_code == 409
        assert operator.post('/annotations/build/recovery', data=form, follow_redirects=False).status_code == 303
        assert operator.post('/annotations/build/recovery', data=form).status_code == 409
        assert operator.get(href).status_code == 404
        assert 'Open actuele Documentcontrole' in builder.get('/').text
    record = tasks.native_attempt(sid, attempt, for_checkpoint=True)['diagnostic']['annotation_recoveries'][0]
    assert record['assignee_id'] == actor and record['handoffs'][0]['by'] == primary
    newer = reserve(restarted, actor, sid)
    restarted.execute_source_selection(actor_id=actor, snapshot_id=sid,
                                      attempt=worker.native_attempt(restarted, sid, newer))
    with restarted.workflow_document_store._connect() as con:
        assert recovery.pending(con, [sid]) == []


def test_recovery_probe_reports_database_unavailability(monkeypatch, production_console, production_app, tmp_path):
    console = production_console(root=tmp_path)
    make_operators(console, monkeypatch)
    app = production_app(console)
    with TestClient(app) as client:
        assert client.get('/health/build-recovery').status_code == 200

        def unavailable():
            raise psycopg.OperationalError('private connection failure')

        monkeypatch.setattr(console.workflow_document_store, 'open_independent_connection', unavailable)
        reply = client.get('/health/build-recovery')
        assert reply.status_code == 503
        assert reply.json() == {'status': 'unavailable'}


def test_expired_worker_lease_returns_the_same_build_without_creating_recovery(
        production_console, tmp_path, monkeypatch):
    console, actor, sid, _ = saved_source(production_console, tmp_path)
    make_operators(console, monkeypatch)
    attempt = reserve(console, actor, sid)
    claim = worker.claim_native(console, sid, attempt, worker_seconds=180)
    future = datetime.fromisoformat(claim['dispatch']['lease_expires_at']) + timedelta(seconds=1)
    assert future < datetime.fromisoformat(claim['expires_at'])
    monkeypatch.setattr(worker, 'now', lambda: future)
    successor = worker.discover(console, sid, claim)
    assert successor['attempt_id'] == attempt
    assert successor['dispatch']['state'] == 'pending'
    assert 'annotation_recoveries' not in successor['diagnostic']


def test_revoked_content_owner_escalates_to_backup(production_console, production_app, tmp_path, monkeypatch):
    from src.vorming import human_annotation_materialisation_v1 as materialisation

    console, actor, sid, annotation = saved_source(production_console, tmp_path)
    primary, backup = make_operators(console, monkeypatch)
    attempt = reserve(console, actor, sid)
    with monkeypatch.context() as patch:
        patch.setattr(materialisation, 'inspect_document', lambda *args, **kwargs: {
            'findings': [{'code': 'annotation_fields_required', 'annotation_id': annotation['annotation_id']}],
        })
        with pytest.raises(recovery.AnnotationBuildBlocked):
            console.execute_source_selection(actor_id=actor, snapshot_id=sid,
                                              attempt=worker.native_attempt(console, sid, attempt))
    assert recovery.dashboard_actions(console, backup) == []
    console.assign_roles(actor_id=primary, account_id=actor, roles=('publisher',))
    successor = console.create_account(username='responsible', password=PASSWORD, roles=('researcher',))['account_id']
    action, = recovery.dashboard_actions(console, backup)
    assert action['label'] == 'Wijs een bevoegde behandelaar toe'
    assert recovery.dashboard_actions(console, primary) == []
    form = {key: values[0] for key, values in parse_qs(urlsplit(action['href']).query).items()}
    form['attempt'] = form.pop('recovery')
    with TestClient(production_app(console)) as browser:
        login(browser, 'backup')
        assert browser.post('/annotations/build/recovery', data={**form, 'recipient': actor}).status_code == 409
        assert browser.post('/annotations/build/recovery', data={**form, 'recipient': successor},
                            follow_redirects=False).status_code == 303
    with console.workflow_document_store._connect() as con:
        row, = recovery.pending(con, [sid])
    assert row['assignee_id'] == successor
    assert parse_qs(urlsplit(recovery.action(row)['href']).query)['annotation'] == [annotation['annotation_id']]


def test_existing_publisher_can_allow_one_bounded_human_retry(
        production_console, production_app, tmp_path, monkeypatch):
    from src.vorming.bounded_model_call_v1 import ModelCallLimits

    console, actor, sid, _ = saved_source(production_console, tmp_path)
    primary, _ = make_operators(console, monkeypatch)
    monkeypatch.setattr(console, '_processing_limits', lambda: ModelCallLimits(max_attempts=1))
    attempt = reserve(console, actor, sid)
    stop(console, actor, sid, attempt, 'source', monkeypatch)
    console.assign_roles(actor_id=primary, account_id=actor, roles=('researcher', 'reviewer', 'publisher'))
    with pytest.raises(ConsoleError, match='processing_attempt_limit_reached'):
        reserve(console, actor, sid)
    assert console.authorize_processing_recovery(actor_id=actor, snapshot_id=sid, reason='Bronopslag hersteld',
                                                 build_attempt_id=attempt)['consumed_by'] is None
    newer = reserve(console, actor, sid)
    assert newer != attempt
    assert console._processing_history_envelope(sid)['processing_recovery']['consumed_by'] == newer
    with pytest.raises(ConsoleError, match='processing_recovery_not_required'):
        console.authorize_processing_recovery(actor_id=actor, snapshot_id=sid, reason='Oude actie',
                                              build_attempt_id=attempt)
