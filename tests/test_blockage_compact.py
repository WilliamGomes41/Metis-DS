"""Stored blockage evidence under compact storage.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming.processing_evidence_export_v1 import collect_blockage
from tests.production_support import restart_production
from tests.source_recovery_workplace_support import blocked_source
from tests.test_availability_repair import accounts, login


def compact_failure(production_console, monkeypatch):
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', 'v1')
    console = production_console(processing_binder=lambda console: None)
    actor, reviewer = accounts(console)
    sid = blocked_source(console, actor, reviewer, 'blockage', pages=True)
    assert '_document_inputs' in console._envelope(sid)
    return restart_production(console), sid, reviewer


def test_compact_blockage_after_restart(production_console, production_app, monkeypatch):
    console, sid, _ = compact_failure(production_console, monkeypatch)
    before = console._processing_history_envelope(sid)
    attempt = before['processing_attempts'][-1]
    with TestClient(production_app(console), base_url='https://testserver') as client:
        login(client)
        response = client.get('/inzicht/document/blokkade', params={
            'document': sid, 'download': 1, 'attempt': attempt['attempt_id']})
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        report = response.json()
        assert report['selected_attempt_id'] == attempt['attempt_id']
        assert report['selected_attempt_state'] == 'failed'
        checked = client.get('/inzicht/document/blokkade', params={'document': sid, 'download': 1, 'checks': 1})
        assert checked.status_code == 200
        assert checked.json()['current_checks']['context_matches'] is True
    assert console._processing_history_envelope(sid) == before


def test_revoked_during_history_read(production_console, monkeypatch):
    console, sid, reviewer = compact_failure(production_console, monkeypatch)
    read = console._processing_history_envelope

    def revoke(snapshot_id):
        history = read(snapshot_id)
        with console._reprocessing_transaction(snapshot_id):
            current = deepcopy(console._envelope(snapshot_id))
            current['named_reviewers'].remove(reviewer)
            console._commit_prepared_store(envelopes={snapshot_id: current}, snapshot_id=snapshot_id)
        return history

    monkeypatch.setattr(console, '_processing_history_envelope', revoke)
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        collect_blockage(console, actor_id=reviewer, snapshot_id=sid)
