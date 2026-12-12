"""A08 heading batch durable all-or-nothing regression evidence.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit metrics
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
from copy import deepcopy

import psycopg
import pytest
from fastapi.testclient import TestClient

from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

from src.operations_console_v1 import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401
from src.review.heading_batch_v1 import confirm_heading_batch
from src.review.review_ledger import read_events
from tests.test_v219_review_duty_queue import _console, _accounts, _ingest
from tests.ko_review_fixture_support import affirmative_assessment


def _setup(root, factory=None, *, production_console):
    console = factory(root) if factory is not None else _console(root, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    sid = receipt["snapshot_id"]
    ids = [row["object_id"] for row in console.snapshot_objects(sid) if row.get("object_type") == "heading"][:2]
    assert len(ids) == 2
    return console, accounts, sid, ids


def _setup_paths(root, factory=None, *, production_console=None):
    from tests.decision_tree_test_support import install_fragment_proposer
    from tests.test_v225_beslisboom_path import _boom_freeze_bytes, _ingest_boom

    console = factory(root) if factory else _console(root, production_console=production_console)
    install_fragment_proposer(console)
    accounts = _accounts(console)
    tree = json.loads(_boom_freeze_bytes())
    tree["paths"].insert(0, {"id": "start", "text": "Valrisico bij ouderen"})
    tree["branches"].insert(0, {"from": "start", "to": "path-screening"})
    sid = _ingest_boom(console, accounts, data=json.dumps(tree).encode())["snapshot_id"]
    ids = [row["object_id"] for row in console.snapshot_objects(sid)
           if row.get("proposed_object_type") == "path"]
    assert len(ids) == 2
    return console, accounts, sid, ids


def _client(console, *, production_app):
    app = production_app(console)
    # The Azure composition enforces the configured HTTPS same-origin boundary.
    client = TestClient(app, base_url="https://console.example.test",
                        headers={"Origin": "https://console.example.test"}, raise_server_exceptions=False)
    assert client.post("/login", data={"username": "reviewer.bert", "password": "bert-secret"}, follow_redirects=False).status_code == 303
    return client


def _state(console, sid):
    bindings = console.workflow_review_store.read_bindings()
    storage_revision = None
    if hasattr(console, "workflow_document_store"):
        with console.workflow_document_store._connect() as connection:
            storage_revision = connection.execute(
                "SELECT revision FROM workflow.documents WHERE snapshot_id=%s", (sid,),
            ).fetchone()["revision"]
    return deepcopy((console.snapshot_objects(sid, include_blocked=True), console._envelope(sid),
                     bindings, console.objects_revision(sid), read_events(console._ledger_path), storage_revision))



def _observe_command_failures(console, monkeypatch, sid):
    """Observe the real outer transaction, including deferred COMMIT faults."""
    from contextlib import contextmanager
    from src.review import review_command_v1 as commands
    transaction = commands.workflow_transaction
    failures = []
    def frontiers():
        with console.workflow_document_store._connect() as con:
            return con.execute('SELECT object_id,mutation_epoch,certificate,certificate_hash '
                'FROM workflow.object_revision_frontiers WHERE snapshot_id=%s ORDER BY object_id', (sid,)).fetchall()
    before_frontiers = frontiers()
    @contextmanager
    def observed(owner):
        try:
            with transaction(owner) as connection:
                yield connection
        except Exception as exc:
            if owner is console.workflow_review_store:
                while exc.__cause__ is not None:
                    exc = exc.__cause__
                failures.append(exc)
                assert frontiers() == before_frontiers
            raise
    monkeypatch.setattr(commands, 'workflow_transaction', observed)
    return failures


def _fail_native_write(console, sid, table, *, object_id=None, timing='AFTER'):
    """PostgreSQL rejects an actual member row or command metadata statement."""
    from psycopg import sql
    with console.workflow_document_store._connect() as con:
        field = sql.SQL("NEW.event_payload#>>'{details,snapshot_id}'") if table == 'review_events' else sql.SQL('NEW.snapshot_id')
        condition = sql.SQL('{}={}').format(field, sql.Literal(sid))
        if object_id is not None:
            condition += sql.SQL(' AND NEW.object_id={}').format(sql.Literal(object_id))
        body = sql.SQL("BEGIN IF {} THEN RAISE EXCEPTION 'a08_native_write_failure'; END IF; RETURN NEW; END;").format(condition)
        con.execute(sql.SQL('CREATE FUNCTION workflow.a08_write_failure() RETURNS trigger LANGUAGE plpgsql AS {}').format(sql.Literal(body.as_string(con))))
        action = sql.SQL('UPDATE') if table == 'documents' else sql.SQL('INSERT OR UPDATE') if table == 'document_objects' else sql.SQL('INSERT')
        con.execute(sql.SQL('CREATE TRIGGER a08_write_failure {} {} ON workflow.{} FOR EACH ROW EXECUTE FUNCTION workflow.a08_write_failure()').format(sql.SQL(timing), action, sql.Identifier(table)))

def _new_process_state(root, sid, mode):
    import subprocess
    import sys
    code = '''
import json, os, sys
from pathlib import Path
from tests.test_a08_heading_batch_atomic import _state
from tests.test_v219_review_duty_queue import _console
root, sid, mode = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalConfig
config = PostgresCanonicalConfig(dsn=os.environ["METIS_TEST_POSTGRES_DSN"])
assert mode == "postgres", mode
from tests.test_review_batch_atomic_postgres import _console as native
console = native(root, config)
print(json.dumps(_state(console, sid)))
'''
    completed = subprocess.run([sys.executable, "-c", code, str(root), sid, mode],
                               capture_output=True, text=True, timeout=30, check=True)
    return json.loads(completed.stdout)


def test_later_binding_failure_is_atomic_after_restart(tmp_path, monkeypatch, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, production_console=production_console)
    before = _state(console, sid)
    failures = _observe_command_failures(console, monkeypatch, sid)
    _fail_native_write(console, sid, 'publish_authorizations', object_id=ids[1])
    with pytest.raises((ConsoleError, psycopg.Error, RuntimeError)):
        _confirm(console, accounts, sid, ids, before[3])
    assert len(failures) == 1 and 'a08_native_write_failure' in str(failures[0])
    restarted = _console(tmp_path, production_console=production_console)
    assert _state(restarted, sid) == before


@pytest.fixture(params=["local", "postgres", "azure"])
def storage(request, production_console):
    # Both historical labels use PostgreSQL workflow authority. "azure"
    # additionally exercises the Azure-authoritative production composition.
    if request.param == "local":
        return lambda root: _console(root, production_console=production_console)
    config = request.getfixturevalue("workflow_postgres")
    from tests.test_review_batch_atomic_postgres import _console as native
    if request.param == "azure":
        from src.workflows.workflow_badge_counts_postgres_v1 import FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole
        return lambda root: native(root, config, console_cls=FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole)
    return lambda root: native(root, config)


def _assert_tier_d_refused(config, root):
    # #665: PG documents without PG review authority (former storage
    # "postgres-local-review" and review_authority=False) is refused at
    # construction, before any write.
    from src.workflows.workflow_documents_cutover_v1 import PostgresWorkflowDurablePublicationConsole
    from src.workflows.workflow_document_concurrency_v1 import PostgresConcurrentWorkflowDocumentStore
    from src.workflows.workflow_identity_postgres_v1 import PostgresWorkflowIdentityStore
    with pytest.raises(RuntimeError) as refused:
        PostgresWorkflowDurablePublicationConsole(
            root=root, source_store=root / "sources", runtime=root / "runtime",
            workflow_identity_store=PostgresWorkflowIdentityStore(config),
            workflow_document_store=PostgresConcurrentWorkflowDocumentStore(config),
        )
    assert str(refused.value) == "workflow_review_store_required_for_document_store"


def test_postgres_local_review_storage_is_refused(workflow_postgres, tmp_path):
    _assert_tier_d_refused(workflow_postgres, tmp_path)


def _confirm(console, accounts, sid, ids, revision):
    """Exercise the retained transaction for decision-tree paths."""
    return confirm_heading_batch(console, actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=sid, object_ids=ids, expected_revision=revision)


@pytest.mark.parametrize("position", [1, 2])
@pytest.mark.parametrize("write", ["objects", "bindings", "envelope", "audit"])
def test_write_failure_preserves_complete_state(storage, tmp_path, monkeypatch, position, write, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    before = _state(console, sid)
    failures = _observe_command_failures(console, monkeypatch, sid)
    table = {'objects':'document_objects', 'bindings':'publish_authorizations',
             'envelope':'documents', 'audit':'review_events'}[write]
    # There is one document update per atomic batch now. Exercise both its
    # BEFORE and AFTER failure boundary; other tables target member1/member2.
    _fail_native_write(console, sid, table,
        object_id=None if table == 'documents' else ids[position-1],
        timing='BEFORE' if table == 'documents' and position == 1 else 'AFTER')
    with pytest.raises((ConsoleError, psycopg.Error, RuntimeError)):
        _confirm(console, accounts, sid, ids, before[3])
    assert len(failures) == 1 and 'a08_native_write_failure' in str(failures[0])
    assert _state(storage(tmp_path), sid) == before


def test_late_conflict_discards_own_first_member(storage, tmp_path, monkeypatch, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    before = _state(console, sid)
    original = console.review_object
    calls = 0

    def conflict_second(**command):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
        return original(**command)

    monkeypatch.setattr(console, "review_object", conflict_second)
    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        _confirm(console, accounts, sid, ids, before[3])
    assert _state(storage(tmp_path), sid) == before


def test_success_duplicates_repeat_and_stale(storage, tmp_path, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    revision = console.objects_revision(sid)
    _confirm(console, accounts, sid, ids + ids, revision)
    restarted = storage(tmp_path)
    committed = _state(restarted, sid)
    current = restarted.snapshot_objects(sid)
    assert all(row["governance"]["validation_status"] == "approved" for row in current if row["object_id"] in ids)
    assert len([e for e in committed[4] if e.get("object_id") in ids]) == 2
    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        _confirm(console, accounts, sid, ids, revision)
    assert _state(storage(tmp_path), sid) == committed
    # Approved paths have no remaining actionable structure duty.
    with pytest.raises(ConsoleError, match="fast_lane_heading_required"):
        _confirm(console, accounts, sid, ids, committed[3])
    assert _state(storage(tmp_path), sid) == committed


@pytest.mark.parametrize("rejection", ["role", "not_named", "unsuitable", "unknown", "empty", "published"])
def test_direct_rejections_make_no_writes(storage, tmp_path, rejection, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    actor = accounts["reviewer"]["account_id"]
    selected = ids
    if rejection == "role":
        actor = accounts["publisher"]["account_id"]
    elif rejection == "not_named":
        actor = console.create_account(username="outsider", password="isolated-test", roles=("reviewer",))["account_id"]
    elif rejection == "unsuitable":
        selected = ids + [next(row["object_id"] for row in console.snapshot_objects(sid) if row["object_id"] not in ids)]
    elif rejection == "unknown":
        selected = ids + ["nonexistent-a08"]
    elif rejection == "published":
        envelope = deepcopy(console._envelope(sid))
        envelope["state"] = "published"
        console.workflow_document_store.write_bundle(envelope=envelope)
        from tests.complete_workflow_support import seed_canonical_release
        seed_canonical_release(console.canonical_publication_store, snapshot_id=sid, token="a08-" + sid)
        console = storage(tmp_path)
    else:
        selected = []
    before = _state(console, sid)
    with pytest.raises(ConsoleError):
        confirm_heading_batch(console, actor_id=actor, snapshot_id=sid, object_ids=selected, expected_revision=before[3])
    # Observe the failed command before startup reconciliation can rewrite the
    # legacy seeded envelope. Every persisted field must still match exactly.
    assert _state(console, sid) == before
    after = _state(storage(tmp_path), sid)
    if rejection == "published":
        assert after[:-1] == before[:-1]
        assert after[-1] == before[-1] + 1  # Existing startup reconciliation.
    else:
        assert after == before


def test_direct_command_success_and_late_failure(storage, tmp_path, monkeypatch, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    actor = accounts["reviewer"]["account_id"]
    before = _state(console, sid)
    original = console.review_object

    def fail_second(**command):
        if command["object_id"] == ids[1]:
            with pytest.raises(ConsoleError, match="reviewer_role_required"):
                confirm_heading_batch(console, actor_id=accounts["publisher"]["account_id"],
                                      snapshot_id=sid, object_ids=[ids[1]], expected_revision=command["expected_revision"])
            raise RuntimeError("a08_late_member")
        return original(**command)

    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        confirm_heading_batch(console, actor_id=actor, snapshot_id=sid, object_ids=ids)
    assert _state(console, sid) == before
    monkeypatch.setattr(console, "review_object", fail_second)
    with pytest.raises(RuntimeError, match="a08_late_member"):
        confirm_heading_batch(console, actor_id=actor, snapshot_id=sid, object_ids=ids, expected_revision=before[3])
    assert _state(storage(tmp_path), sid) == before
    monkeypatch.setattr(console, "review_object", original)
    result = confirm_heading_batch(console, actor_id=actor, snapshot_id=sid, object_ids=ids, expected_revision=before[3])
    assert {row["object_id"] for row in result} == set(ids)
    assert console.objects_revision(sid) != before[3]


def test_concurrent_same_revision_preserves_winner(storage, tmp_path, monkeypatch, *, production_console):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    first, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    # Independent runtimes also prove the native row lock, not just flock.
    second_root = tmp_path / "worker2" if hasattr(first, "workflow_review_store") else tmp_path
    second = storage(second_root)
    revision = first.objects_revision(sid)
    first_has_written, second_has_entered = Event(), Event()
    original_review = first.review_object

    def hold_first(**command):
        result = original_review(**command)
        if command["object_id"] == ids[0]:
            first_has_written.set()
            assert second_has_entered.wait(10)
        return result

    monkeypatch.setattr(first, "review_object", hold_first)
    lock_authorizations = second.workflow_review_store._lock_authorizations
    def observe_authorization(connection):
        second_has_entered.set()
        return lock_authorizations(connection)
    monkeypatch.setattr(second.workflow_review_store, '_lock_authorizations', observe_authorization)
    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(_confirm, first, accounts, sid, ids, revision)
        assert first_has_written.wait(10)
        loser = pool.submit(_confirm, second, accounts, sid, ids, revision)
        assert [row["object_id"] for row in winner.result(timeout=20)] == ids
        with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
            loser.result(timeout=20)
    committed = _state(storage(tmp_path), sid)
    assert all(row["governance"]["validation_status"] == "approved" for row in storage(tmp_path).snapshot_objects(sid) if row["object_id"] in ids)
    assert len([e for e in committed[4] if e.get("object_id") in ids]) == 2
    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        _confirm(second, accounts, sid, ids, revision)
    assert _state(storage(second_root), sid) == committed


def test_native_final_commit_failure_without_review_authority_is_refused(workflow_postgres, tmp_path):
    _assert_tier_d_refused(workflow_postgres, tmp_path)


@pytest.mark.parametrize("refresh_failure", [False, True])
def test_native_final_commit_failure_preserves_fresh_state(workflow_postgres, tmp_path, monkeypatch, refresh_failure, *, production_console):
    import psycopg
    from tests.test_review_batch_atomic_postgres import _console as native
    factory = lambda root: native(root, workflow_postgres)
    console, accounts, sid, ids = _setup_paths(tmp_path, factory, production_console=production_console)
    before = _state(console, sid)
    failures = _observe_command_failures(console, monkeypatch, sid)
    applied, refreshes = [], []
    original = console.workflow_document_store.apply_review_changes
    def observe_apply(*args, **kwargs):
        result = original(*args, **kwargs)
        applied.append(sid)
        return result
    monkeypatch.setattr(console.workflow_document_store, 'apply_review_changes', observe_apply)
    if refresh_failure:
        def forbidden_refresh(*args, **kwargs):
            refreshes.append(True)
            raise RuntimeError('a08_refresh_after_rollback_failure')
        monkeypatch.setattr(console, '_reload_store_locked', forbidden_refresh)
    with psycopg.connect(workflow_postgres.dsn, autocommit=True) as connection:
        connection.execute("CREATE FUNCTION workflow.a08_commit_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'a08_deferred_commit_failure'; END $$")
        connection.execute('CREATE CONSTRAINT TRIGGER a08_commit_failure AFTER UPDATE ON workflow.documents DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION workflow.a08_commit_failure()')
    with pytest.raises((ConsoleError, psycopg.Error, RuntimeError)):
        _confirm(console, accounts, sid, ids, before[3])
    assert applied == [sid]  # Actual SQL completed before deferred COMMIT failed.
    assert len(failures) == 1 and 'a08_deferred_commit_failure' in str(failures[0])
    assert not refreshes  # No process-map refresh can obscure native rollback.
    assert _state(factory(tmp_path), sid) == before


@pytest.mark.parametrize("first_kind", ["batch", "single"])
def test_batch_and_single_review_overlap_preserves_winner(storage, tmp_path, monkeypatch, first_kind, *, production_console):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    first, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    # Independent runtime locks force serialization through native PostgreSQL,
    # rather than preventing the contender from reaching its SQL lock attempt.
    second_root = tmp_path / "contender-runtime" if hasattr(first, "workflow_review_store") else tmp_path
    second = storage(second_root)
    second.source_store = first.source_store
    second.immutable_source_store = first.immutable_source_store
    content_id = next(row["object_id"] for row in first.snapshot_objects(sid)
                      if row.get("proposed_object_type") == "node")
    revision = first.objects_revision(sid)
    ready, contender_entered = Event(), Event()
    second_kind = "single" if first_kind == "batch" else "batch"
    def command(console, kind):
        try:
            if kind == "batch":
                confirm_heading_batch(console, actor_id=accounts["reviewer"]["account_id"],
                    snapshot_id=sid, object_ids=ids, expected_revision=revision)
            else:
                console.review_object(actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid,
                    object_id=content_id, decision="reject", comment="Synthetische inhoudelijke review.",
                    expected_revision=revision)
            return "committed"
        except ConsoleError as exc:
            return exc.code

    apply_changes = first.workflow_document_store.apply_review_changes
    lock_authorizations = second.workflow_review_store._lock_authorizations

    def hold_winner(*args, **kwargs):
        result = apply_changes(*args, **kwargs)
        # SQL writes have completed, and their outer transaction still holds
        # the authorization and document locks.
        ready.set()
        assert contender_entered.wait(10)
        return result

    def observe_authorization_attempt(connection):
        contender_entered.set()
        return lock_authorizations(connection)

    monkeypatch.setattr(first.workflow_document_store, "apply_review_changes", hold_winner)
    monkeypatch.setattr(second.workflow_review_store, "_lock_authorizations", observe_authorization_attempt)
    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(command, first, first_kind)
        assert ready.wait(10)
        loser = pool.submit(command, second, second_kind)
        assert winner.result(timeout=20) == "committed"
        assert loser.result(timeout=20) == SNAPSHOT_OBJECT_WRITE_CONFLICT
    fresh = storage(tmp_path)
    after = _state(fresh, sid)
    current = fresh.snapshot_objects(sid)
    approved_ids = {row["object_id"] for row in current
                    if row["object_id"] in ids and row["governance"]["validation_status"] == "approved"}
    assert approved_ids == (set(ids) if first_kind == "batch" else set())
    content_status = next(row["governance"]["validation_status"] for row in current
                          if row["object_id"] == content_id)
    assert content_status == ("rejected" if first_kind == "single" else "needs_review")
    events = [event for event in after[4] if event.get("object_id") in ids + [content_id]
              and event.get("event_type") != "review_audit_evidence"]
    assert len(events) == (2 if first_kind == "batch" else 1)
    assert _state(storage(tmp_path), sid) == after


def test_native_post_commit_refresh_failure_without_review_authority_is_refused(workflow_postgres, tmp_path):
    _assert_tier_d_refused(workflow_postgres, tmp_path)


@pytest.mark.parametrize("refresh", [
    "_reload_store_locked", "refresh_objects_expected_revision", "_refresh_review_runtime",
])
def test_native_post_commit_refresh_failure_preserves_success(workflow_postgres, tmp_path, monkeypatch, refresh, *, production_console):
    from contextlib import contextmanager
    from src.review import review_command_v1 as commands
    from tests.test_review_batch_atomic_postgres import _console as native
    factory = lambda root: native(root, workflow_postgres)
    console, accounts, sid, ids = _setup_paths(tmp_path, factory, production_console=production_console)
    before = _state(console, sid)
    committed, injected = [], []
    transaction = commands.workflow_transaction
    @contextmanager
    def observe_native_commit(owner):
        with transaction(owner) as connection:
            yield connection
        committed.append(True)
    def forbidden_refresh(*args, **kwargs):
        injected.append(refresh)
        raise RuntimeError('a08_post_commit_refresh_failure')
    with monkeypatch.context() as patch:
        patch.setattr(commands, 'workflow_transaction', observe_native_commit)
        patch.setattr(console, refresh, forbidden_refresh)
        rows = _confirm(console, accounts, sid, ids, before[3])
    assert committed == [True] and injected == []
    fresh = factory(tmp_path)
    after = _state(fresh, sid)
    assert all(row['governance']['validation_status'] == 'approved'
               for row in fresh.snapshot_objects(sid) if row['object_id'] in ids)
    assert len([event for event in after[4] if event.get('object_id') in ids]) == 2
    assert after[3] != before[3] and after[5] > before[5]
    assert _new_process_state(tmp_path, sid, 'postgres') == json.loads(json.dumps(after))
    assert [row['object_id'] for row in rows] == ids
    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        _confirm(console, accounts, sid, ids, before[3])
    with pytest.raises(ConsoleError, match="fast_lane_heading_required"):
        _confirm(console, accounts, sid, ids, after[3])
    assert _state(factory(tmp_path), sid) == after


def test_native_batch_and_single_review_use_consistent_lock_order(workflow_postgres, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event
    from time import monotonic, sleep
    import psycopg
    from src.review import review_command_v1 as commands
    from tests.test_review_batch_atomic_postgres import _console as native

    # Same host/database, independent disposable mirrors, as in the existing
    # native batch/batch proof. This does not authorize multi-instance hosting.
    from tests.semantic_fixture_support import bind_fixture_selections
    from src.review.proportionate_review_v1 import normal_risk_batch_queue, _batch_type
    batch = native(tmp_path, workflow_postgres)
    bind_fixture_selections(batch)
    accounts = _accounts(batch)
    receipt = _ingest(batch, accounts, data=(
        b'<html><body><h1>Begrippen</h1><h2>1 Begrippen</h2>'
        b'<p>De Dutch Job Group is een meetinstrument voor werkbelasting.</p>'
        b'<p>Een observatie is een systematische waarneming van gedrag.</p>'
        b'<p>Een score is een numerieke waarde van een observatie.</p></body></html>'
    ))
    sid = receipt["snapshot_id"]

    single = native(tmp_path / "other-runtime", workflow_postgres)
    single.source_store = batch.source_store
    candidates = normal_risk_batch_queue(single.snapshot_objects(sid), review_path="richtlijn",
        fragments=single.review_source_fragments(sid), bindings=single.object_review_bindings(sid))
    content = candidates[0]
    ids = [obj["object_id"] for obj in candidates[1:]]
    assert len(ids) == 2
    content_id = content["object_id"]
    revision = batch.objects_revision(sid)
    auth_locked, release_single, batch_connected = Event(), Event(), Event()
    batch_pid = []
    lock_authorizations = single.workflow_review_store._lock_authorizations
    transaction = commands.workflow_transaction

    def hold_authorization(connection):
        lock_authorizations(connection)
        auth_locked.set()
        assert release_single.wait(15)

    @contextmanager
    def observe_batch_connection(owner):
        with transaction(owner) as connection:
            if owner is batch.workflow_review_store:
                batch_pid.append(connection.info.backend_pid)
                batch_connected.set()
            yield connection

    def approve_batch():
        try:
            batch.batch_review_normal_risk(
                actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid,
                object_ids=ids, expected_revision=revision,
                assessment=affirmative_assessment(), evidence_not_applicable=True,
            )
            return "committed", []
        except ConsoleError as exc:
            causes = []
            cause = exc.__cause__
            while cause is not None:
                causes.append((type(cause).__name__, getattr(cause, "sqlstate", None)))
                cause = cause.__cause__
            return exc.code, causes

    monkeypatch.setattr(single.workflow_review_store, "_lock_authorizations", hold_authorization)
    monkeypatch.setattr(commands, "workflow_transaction", observe_batch_connection)
    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(single.review_object, actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=sid, object_id=content_id, decision="approve", confirmed_object_type=_batch_type(content),
            assessment=affirmative_assessment(), evidence_not_applicable=True,
            expected_revision=revision)
        try:
            assert auth_locked.wait(10)
            contender = pool.submit(approve_batch)
            assert batch_connected.wait(10)
            deadline = monotonic() + 10
            observed_wait = None
            with psycopg.connect(workflow_postgres.dsn, autocommit=True) as observer:
                while monotonic() < deadline:
                    row = observer.execute("SELECT wait_event_type,wait_event FROM pg_stat_activity WHERE pid=%s",
                                           (batch_pid[0],)).fetchone()
                    if row == ("Lock", "advisory"):
                        observed_wait = row
                        break
                    sleep(0.01)
            assert observed_wait == ("Lock", "advisory"), "Batch did not reach actual PostgreSQL advisory-lock wait"
        finally:
            release_single.set()
        winner.result(timeout=20)
        assert contender.result(timeout=20) == (SNAPSHOT_OBJECT_WRITE_CONFLICT, [])
    fresh = native(tmp_path, workflow_postgres)
    after = _state(fresh, sid)
    current = fresh.snapshot_objects(sid)
    assert next(row["governance"]["validation_status"] for row in current
                if row["object_id"] == content_id) == "approved"
    assert all(row["governance"]["validation_status"] == "needs_review"
               for row in current if row["object_id"] in ids)
    assert len([event for event in after[4] if event.get("object_id") in ids + [content_id]]) == 1


def test_second_object_storage_conflict_rolls_back_batch(storage, tmp_path, monkeypatch, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    before = _state(console, sid)
    original = console.workflow_document_store.apply_review_changes
    calls = []
    def conflict_after_sql(*args, **kwargs):
        original(*args, **kwargs)
        calls.append(True)
        raise WorkflowDocumentStoreError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
    monkeypatch.setattr(console.workflow_document_store, 'apply_review_changes', conflict_after_sql)
    with pytest.raises(ConsoleError, match=SNAPSHOT_OBJECT_WRITE_CONFLICT):
        _confirm(console, accounts, sid, ids, before[3])
    assert calls == [True]  # Both members reached SQL; none may survive refusal.
    assert _state(storage(tmp_path), sid) == before


def test_stale_account_roles_are_rechecked(tmp_path, *, production_console):
    console, accounts, sid, ids = _setup_paths(tmp_path, production_console=production_console)
    other = _console(tmp_path, production_console=production_console)
    account = accounts["reviewer"]["account_id"]
    other.workflow_identity_store.update_roles(account, ["publisher"])
    before = _state(console, sid)
    with pytest.raises(ConsoleError, match="reviewer_role_required"):
        confirm_heading_batch(console, actor_id=account, snapshot_id=sid, object_ids=ids, expected_revision=before[3])
    assert _state(_console(tmp_path, production_console=production_console), sid) == before


@pytest.mark.parametrize("rejection", ["role", "unsuitable"])
def test_retired_prose_heading_command_does_not_write(storage, tmp_path, rejection, *, production_app, production_console):
    console, accounts, sid, ids = _setup(tmp_path, storage, production_console=production_console)
    client = _client(console, production_app=production_app)
    if rejection == "role":
        assert client.post("/login", data={"username": "publisher.carla", "password": "carla-secret"}, follow_redirects=False).status_code == 303
    else:
        ids.append(next(row["object_id"] for row in console.snapshot_objects(sid) if row.get("object_type") != "heading"))
    before = _state(console, sid)
    response = client.post("/review/headings/batch-confirm", data={
        "snapshot_id": sid, "object_ids": ids, "snapshot_revision": before[3],
        "structure_confirmation": "true", "confirmed_object_type": "heading"}, follow_redirects=False)
    assert response.status_code == 404
    assert _state(storage(tmp_path), sid) == before


def test_new_process_restart_preserves_failed_and_committed_batch(storage, tmp_path, monkeypatch, *, production_console):

    console, accounts, sid, ids = _setup_paths(tmp_path, storage, production_console=production_console)
    mode = "postgres"
    before = _state(console, sid)
    original = console.review_object

    def fail_second(**command):
        if command["object_id"] == ids[1]:
            raise RuntimeError("a08_restart_failure")
        return original(**command)


    monkeypatch.setattr(console, "review_object", fail_second)
    with pytest.raises(RuntimeError, match="a08_restart_failure"):
        confirm_heading_batch(console, actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid,
                                       object_ids=ids, expected_revision=before[3])
    assert _new_process_state(tmp_path, sid, mode) == json.loads(json.dumps(before))
    monkeypatch.setattr(console, "review_object", original)
    confirm_heading_batch(console, actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid,
                                   object_ids=ids, expected_revision=before[3])
    assert _new_process_state(tmp_path, sid, mode) == json.loads(json.dumps(_state(console, sid)))


@pytest.mark.parametrize("table", ["documents", "document_objects", "publish_authorizations", "review_events"])
@pytest.mark.parametrize("member", [0, 1])
def test_native_sql_write_failure_rolls_back_batch(workflow_postgres, tmp_path, monkeypatch, table, member, *, production_console):
    import psycopg
    from tests.test_review_batch_atomic_postgres import _console as native
    factory = lambda root: native(root, workflow_postgres)
    console, accounts, sid, ids = _setup_paths(tmp_path, factory, production_console=production_console)
    before = _state(console, sid)
    failures = _observe_command_failures(console, monkeypatch, sid)
    _fail_native_write(console, sid, table,
        object_id=None if table == 'documents' else ids[member],
        timing='BEFORE' if table == 'documents' and member == 0 else 'AFTER')
    with pytest.raises((ConsoleError, psycopg.Error, RuntimeError)):
        _confirm(console, accounts, sid, ids, before[3])
    assert len(failures) == 1 and isinstance(failures[0], psycopg.errors.RaiseException)
    assert 'a08_native_write_failure' in str(failures[0])
    assert _state(factory(tmp_path), sid) == before


def test_boom_heading_post_uses_review_command(tmp_path, monkeypatch, *, production_app, production_console):
    from src.review.review_duty_v1 import reviewer_route_for
    from src.review.review_passage_read_v1 import _revision
    from tests.test_v225_beslisboom_path import _accounts as boom_accounts, _console as boom_console, _ingest_boom

    console = boom_console(tmp_path, production_console=production_console)
    accounts = boom_accounts(console)
    sid = _ingest_boom(console, accounts)["snapshot_id"]
    reviewer = accounts["reviewer"]["account_id"]
    bindings = console.object_review_bindings(sid)
    rows = console.snapshot_objects(sid)
    selected = [
        row["object_id"] for row in rows
        if (route := reviewer_route_for(row, review_path="boom", reviewer_id=reviewer, bindings=bindings))
        and route.get("actionable") and route.get("canonical_task") == "structure"
    ]
    assert len(selected) == 1
    _, generation = console.workflow_document_store.review_document_input(sid)
    client = _client(console, production_app=production_app)

    connect = psycopg.connect
    backend_pids = []

    def observe_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)
        backend_pids.append(connection.info.backend_pid)
        return connection

    submission = {
        "snapshot_id": sid,
        "snapshot_revision": _revision(sid, generation),
        "object_ids": selected,
    }
    before_failure = _state(console, sid)
    unpinned = client.post("/review/headings/batch-confirm", data={
        "snapshot_id": sid, "object_ids": selected,
    }, follow_redirects=False)
    assert unpinned.status_code == 409
    assert _state(console, sid) == before_failure

    def unavailable_heads(*args, **kwargs):
        raise WorkflowDocumentStoreError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(console.workflow_document_store, "review_command_current_heads", unavailable_heads)
        failed = client.post("/review/headings/batch-confirm", data=submission, follow_redirects=False)
        assert failed.status_code == 400
        assert 'data-error-code="workflow_document_unavailable"' in failed.text
    assert _state(console, sid) == before_failure
    with monkeypatch.context() as patch:
        patch.setattr(psycopg, "connect", observe_connect)
        response = client.post("/review/headings/batch-confirm", data=submission, follow_redirects=False)
    assert response.status_code == 303
    # The same POST on main opened 31 actual backend sessions for this fixture.
    assert 0 < len(backend_pids) <= 31, backend_pids
    committed = _state(console, sid)
    statuses = {row["object_id"]: row["governance"]["validation_status"] for row in committed[0]}
    assert all(statuses[oid] == "approved" for oid in selected)

    stale = client.post("/review/headings/batch-confirm", data=submission, follow_redirects=False)
    assert stale.status_code == 409
    assert _state(console, sid) == committed
