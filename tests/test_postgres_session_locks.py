"""One independent session for each report or legacy navigation digest.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: metrics teller noemer score-must-drop see test_quality_metrics_v1.py
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from unittest.mock import patch

import psycopg
import pytest

from src.console_entra_v1 import EntraIdentity
from src.console_error import ConsoleError
from src.settings.quality_metrics_store_v1 import QualityReportStore, calculation_key
from src.vorming import annotation_editor_read_v1 as editor
from src.vorming import annotation_source_window_v1 as windows
from src.workflows.account_retirement_v1 import retire_account
from src.workflows.workflow_documents_postgres_v1 import PostgresWorkflowDocumentStore
from tests.test_human_annotation_postgres import source


def test_primary_and_cleanup_errors(complete_postgres, tmp_path):
    store = PostgresWorkflowDocumentStore(complete_postgres)
    reports = QualityReportStore(tmp_path, connect=store.open_independent_connection)

    def report(action):
        with reports._locked('1' * 64) as con:
            action(con)

    def window(action):
        with patch.object(windows, 'navigation', lambda con, row: action(con)):
            assert not windows.upgrade_legacy(store, {'extraction_hash': '2' * 64})

    for run, digest in ((report, '1' * 64), (window, windows.navigation_id('2' * 64))):
        run(lambda con: con.execute('SELECT 1').fetchone())
        for disconnect in (False, True):
            primary = ValueError('work failed')

            def fail(con):
                if disconnect:
                    con.close()
                raise primary

            with pytest.raises(ValueError) as error:
                run(fail)
            assert error.value is primary
            assert _available(store, int(digest[:15], 16))

        def close_after_success(con):
            con.close()
            return True

        with pytest.raises(psycopg.OperationalError):
            run(close_after_success)


def _available(store, key):
    with store.open_independent_connection() as other:
        return other.execute('SELECT pg_try_advisory_xact_lock(%s) AS free', (key,)).fetchone()['free']


def test_session_exclusion_and_retry(production_console, tmp_path):
    with patch.object(windows, 'prepare_index', return_value=None):
        console, actor, _, sid, original, _ = source(production_console, tmp_path)
    store = console.workflow_document_store
    reports = QualityReportStore(tmp_path, connect=store.open_independent_connection)
    digest = calculation_key(actor, 'test', {})
    report_key = int(digest[:15], 16)

    def build(inputs):
        assert not _available(store, report_key)
        return {'scope': []}

    first = reports.calculate(owner=actor, definition='test', inputs={}, build=build)
    assert _available(store, report_key)
    assert reports.calculate(owner=actor, definition='test', inputs={}, build=pytest.fail) == first

    window_key = int(windows.navigation_id(original['extraction_hash'])[:15], 16)
    retain = windows.retain

    def interrupt(con, store, prepared):
        assert not _available(store, window_key)
        retain(con, store, prepared)
        raise InterruptedError

    with patch.object(windows, 'retain', interrupt), pytest.raises(InterruptedError):
        windows.prepare_existing_windows(store, apply=True)
    assert _available(store, window_key)
    assert windows.prepare_existing_windows(store, apply=True)['indexed'] == 1
    assert windows.prepare_existing_windows(store, apply=True)['indexed'] == 0
    restored = editor.overview(console, actor_id=actor, snapshot_id=sid)
    assert restored['blocks'][0] == original['blocks'][0]


def test_existing_lock_identities(complete_postgres):
    store = PostgresWorkflowDocumentStore(complete_postgres)
    identity_key = 734821095
    with store.open_independent_connection() as owner:
        EntraIdentity._lock(owner)
        assert not _available(store, identity_key)
        owner.rollback()
        assert _available(store, identity_key)
        with pytest.raises(ConsoleError, match='account_retirement_publisher_required'):
            retire_account(owner, account_id='target', actor_id='absent', reason='test', apply=True)
        assert not _available(store, identity_key)
        owner.rollback()
        assert _available(store, identity_key)
