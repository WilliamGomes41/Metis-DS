"""C3 (Sherlock 02:55 on #639): admission switch and read-only rollback pre-check.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag retry interrupt concurrent recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs

Rules (B18):
- METIS_PROCESSING_ADMISSION=closed MOET every new reservation in processing_retry_v1.reserve()
  refuse with processing_admission_closed; no attempt MAG NIET be added.
- The ingest reservation MOET be refused with the same code; no envelope and no attempt MAG NIET be stored.
- A value other than unset, empty or 'open' MOET count as closed (fail-closed).
- A repeated command_id MOET return its existing attempt (no new work).
- scripts/processing_rollback_precheck.py is read-only and MOET exit non-zero while any attempt is
  'running' or 'incomplete_budget'; it exits 0 only when there are none.
"""
import json

import pytest

from src.operations_console_v1 import ConsoleError, PRE_REVIEW_BLOCKED
from src.vorming.processing_retry_v1 import now, reserve
from tests.test_resv1_reservation_configuration import _console
from tests.test_attempt_diagnostics_postgres import bound, ingest
from tests.test_workflow_transaction_v1 import workflow_postgres  # noqa: F401

ENV = 'METIS_PROCESSING_ADMISSION'


def _envelope():
    return {'sha256': 'a' * 64, 'version': '1.0', 'publication_eligibility': PRE_REVIEW_BLOCKED}


@pytest.mark.parametrize('value', ['closed', 'CLOSED', 'gesloten', 'x'])
def test_reserve_refused_when_admission_closed(monkeypatch, value):
    monkeypatch.setenv(ENV, value)
    envelope = _envelope()
    with pytest.raises(ConsoleError, match='^processing_admission_closed$'):
        reserve(envelope, command_id='c', actor_id='a', revision='r', clock=now())
    assert envelope.get('processing_attempts', []) == []


@pytest.mark.parametrize('value', [None, '', 'open', 'OPEN'])
def test_reserve_allowed_when_admission_open(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(ENV, raising=False)
    else:
        monkeypatch.setenv(ENV, value)
    attempt, fresh = reserve(_envelope(), command_id='c', actor_id='a', revision='r', clock=now())
    assert fresh and attempt['state'] == 'running'


def test_repeated_command_returns_existing_attempt_when_closed(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    envelope = _envelope()
    first, _ = reserve(envelope, command_id='c', actor_id='a', revision='r', clock=now())
    monkeypatch.setenv(ENV, 'closed')
    again, fresh = reserve(envelope, command_id='c', actor_id='a', revision='r', clock=now())
    assert (again['attempt_id'], fresh) == (first['attempt_id'], False)
    assert len(envelope['processing_attempts']) == 1


def test_ingest_reservation_refused_when_admission_closed(tmp_path, monkeypatch, *, production_console):
    console = _console(tmp_path, production_console=production_console)
    bound(console, reject=False)
    monkeypatch.setenv(ENV, 'closed')
    with pytest.raises(ConsoleError, match='^processing_admission_closed$'):
        ingest(console)
    restarted = _console(tmp_path, production_console=production_console)
    assert restarted._envelopes == {} and console._envelopes == {}


# --- read-only pre-check script ---

@pytest.mark.parametrize('states,code', [
    ((), 0),
    (('succeeded', 'failed', 'interrupted'), 0),
    (('succeeded', 'running'), 2),
    (('incomplete_budget',), 2),
    (('running', 'incomplete_budget'), 2),
    (('unknown',), 1),
])
def test_precheck_exit_code(tmp_path, capsys, states, code, production_console, monkeypatch):
    from scripts.processing_rollback_precheck import main
    from tests.test_review_formation_problems import received

    console, sid, *_ = received(tmp_path, production_console, monkeypatch)
    store = console.workflow_document_store
    monkeypatch.setattr("src.workflows.workflow_documents_postgres_v1.PostgresWorkflowDocumentStore", lambda: store)
    with store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        for index, state in enumerate(states):
            con.execute("""INSERT INTO workflow.processing_attempts
                (attempt_id,snapshot_id,command_id,started_at,object_generation,payload)
                VALUES (%s,%s,%s,now(),0,%s::jsonb)""",
                (f"attempt-{index}", sid, f"command-{index}", json.dumps({"kind": "source_selection", "state": state})))
    assert main(["--postgres"]) == code
    report = json.loads(capsys.readouterr().out)
    if code == 1:
        assert report["status"] == "error"
    else:
        assert report["counts"] == {"running": states.count("running"),
                                    "incomplete_budget": states.count("incomplete_budget")}
    with store._connect() as con:
        assert [r["state"] for r in con.execute(
            "SELECT state FROM workflow.processing_attempt_inputs ORDER BY attempt_id").fetchall()] == list(states)


def test_precheck_unreadable_store_exits_non_zero(tmp_path, monkeypatch):
    from scripts.processing_rollback_precheck import main

    def unavailable():
        raise ConnectionError()

    monkeypatch.setattr("src.workflows.workflow_documents_postgres_v1.PostgresWorkflowDocumentStore", unavailable)
    assert main(["--postgres"]) == 1
    path = tmp_path / "envelopes.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        main(["--envelopes-file", str(path)])
    assert stopped.value.code != 0


def test_precheck_postgres_uses_read_only_transaction():
    from scripts.processing_rollback_precheck import scan_postgres
    executed = []

    class Rows:
        def fetchall(self):
            return [{'snapshot_id': 's0', 'attempt_id': 'pa', 'state': 'running', 'ready': True}]

    class Connection:
        read_only = False

        def execute(self, sql, *_):
            executed.append(' '.join(sql.split()))
            return Rows()

        def rollback(self):
            executed.append('ROLLBACK')
    connection = Connection()
    report = scan_postgres(connection)
    assert connection.read_only is True and executed[-1] == 'ROLLBACK'
    assert not any(word in sql.upper() for sql in executed for word in ('INSERT', 'UPDATE', 'DELETE'))
    assert report['counts'] == {'running': 1, 'incomplete_budget': 0}


# --- Sherlock FAIL on 91c16c3, point 1: the pre-check connection MOET be read-only (connection.read_only=True) ---

def test_precheck_sets_connection_read_only_before_any_statement():
    from scripts.processing_rollback_precheck import scan_postgres
    seen = []

    class Rows:
        def fetchall(self):
            return []

    class Connection:
        read_only = False

        def execute(self, sql, *_):
            seen.append((self.read_only, ' '.join(sql.split())))
            return Rows()

        def rollback(self):
            seen.append((self.read_only, 'ROLLBACK'))
    connection = Connection()
    scan_postgres(connection)
    assert connection.read_only is True
    assert seen and all(flag is True for flag, _ in seen), seen


def test_precheck_postgres_connection_refuses_insert(workflow_postgres):
    import psycopg
    from scripts.processing_rollback_precheck import scan_postgres
    with psycopg.connect(workflow_postgres.dsn, row_factory=psycopg.rows.dict_row) as connection:
        report = scan_postgres(connection)
        assert report['status'] == 'clean'
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            connection.execute("INSERT INTO workflow.documents (snapshot_id) VALUES ('precheck-write-probe')")
        connection.rollback()
    with psycopg.connect(workflow_postgres.dsn) as check:
        assert check.execute("SELECT count(*) FROM workflow.documents WHERE snapshot_id='precheck-write-probe'").fetchone()[0] == 0


# --- Sherlock FAIL on 91c16c3, point 2: workflow.documents MOET be read through the workflow-store connection ---

def test_precheck_reads_through_workflow_store_connection(monkeypatch, capsys):
    import contextlib
    import scripts.processing_rollback_precheck as precheck
    import src.workflows.workflow_documents_postgres_v1 as workflow_store
    import src.publication.canonical_publication_postgres_v1 as canonical
    used = []

    class Rows:
        def fetchall(self):
            return []

    class Connection:
        read_only = False

        def execute(self, sql, *_):
            return Rows()

        def rollback(self):
            pass

    class WorkflowStore:
        def _connect(self):
            used.append('workflow')
            return contextlib.nullcontext(Connection())

    class CanonicalStore:
        def __init__(self, *a, **k):
            used.append('canonical')
            raise AssertionError('CANONICAL_CONNECTION_USED')
    monkeypatch.setattr(workflow_store, 'PostgresWorkflowDocumentStore', WorkflowStore)
    monkeypatch.setattr(canonical, 'PostgresCanonicalPublicationStore', CanonicalStore)
    assert precheck.main(['--postgres']) == 0
    assert used == ['workflow']


# --- Sherlock FAIL on 91c16c3, point 4: end-to-end ingest with an extractor counter ---
# The switch closes attempt admission only: an LLM (bounded semantic) ingest MOET be refused before
# extraction; a non-LLM ingest and a deterministic re-extract MOETEN still run.

def _count_extract(console):
    counter = {'n': 0}
    real = console._extract

    def extract(*args, **kwargs):
        counter['n'] += 1
        return real(*args, **kwargs)
    console._extract = extract
    return counter


def test_e2e_llm_ingest_refused_before_extraction_when_admission_closed(tmp_path, monkeypatch, *, production_console):
    from tests.test_resv1_reservation_configuration import _counting_provider
    console = _console(tmp_path, production_console=production_console)
    provider = _counting_provider(console)
    extracted = _count_extract(console)
    monkeypatch.setenv(ENV, 'closed')
    with pytest.raises(ConsoleError, match='^processing_admission_closed$'):
        ingest(console)
    assert (extracted['n'], provider['n']) == (0, 0)
    assert _console(tmp_path, production_console=production_console)._envelopes == {}


def test_e2e_llm_ingest_extracts_once_when_admission_open(tmp_path, monkeypatch, *, production_console):
    from tests.test_resv1_reservation_configuration import _counting_provider
    monkeypatch.delenv(ENV, raising=False)
    console = _console(tmp_path, production_console=production_console)
    provider = _counting_provider(console)
    extracted = _count_extract(console)
    sid, _, _ = ingest(console)
    assert (extracted['n'], provider['n']) == (1, 1)
    assert console._processing_history_envelope(sid)['processing_attempts'][-1]['state'] == 'succeeded'


def test_precheck_rejects_missing_input(tmp_path, production_console, monkeypatch):
    from scripts.processing_rollback_precheck import scan_postgres
    from tests.test_review_formation_problems import received

    console, sid, actor, *_ = received(tmp_path, production_console, monkeypatch)
    console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id="precheck",
                                     expected_revision=console.objects_revision(sid))
    store = console.workflow_document_store
    with store._connect() as con:
        assert scan_postgres(con)["counts"]["running"] == 1
    with store._connect() as con:
        # Simulate incomplete input after an out-of-band restore in this disposable database.
        con.execute("ALTER TABLE workflow.processing_attempt_inputs DISABLE TRIGGER USER")
        con.execute("DELETE FROM workflow.processing_attempt_inputs WHERE snapshot_id=%s", (sid,))
        con.execute("ALTER TABLE workflow.processing_attempt_inputs ENABLE TRIGGER USER")
    with store._connect() as con, pytest.raises(ValueError, match="incomplete_processing_inputs"):
        scan_postgres(con)
