"""Native source batches reuse the guarded command; no generic history reseal.

# release-control-evidence: scope/belofte opslag concurrent stale recovery
# release-control-evidence: toegang kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from contextlib import contextmanager, nullcontext
import json
from time import perf_counter
from types import SimpleNamespace

import psycopg
import pytest

from src.review import review_command_v1 as commands
from src.review.source_context_commands_v1 import confirm_source_exclusions
from src.operations_console_v1 import ConsoleError
from src.review.review_passage_read_v1 import read_review_document
from tests.test_source_accountability_v1 import system
from src.workflows import revision_frontiers_postgres_v1 as frontiers


def test_native_source_batch_uses_existing_delta_and_keeps_prepared_frontiers(
    tmp_path,production_console,production_app,monkeypatch,
):
    console,initial,command=system(tmp_path,production_console=production_console)
    sid=command['snapshot_id'];reviews=console.workflow_review_store
    def forbidden(*args,**kwargs):raise AssertionError('batch used full/global write work')
    with monkeypatch.context() as patch:
        patch.setattr(frontiers,'seal_complete',forbidden)
        patch.setattr(console,'_reload_store_locked',forbidden)
        patch.setattr(reviews,'read_events',forbidden)
        patch.setattr(console.workflow_document_store,'write_bundle',forbidden)
        confirm_source_exclusions(console, **command)
    window=console.workflow_document_store.review_command_window(sid,[row['object_id'] for row in initial])
    assert window is not None
    for obj in window:
        if obj['object_id'] in command['source_object_ids']:
            assert obj['governance']['validation_status']=='rejected'


@contextmanager
def _measure_source_batch(console, patch, history_rows, clock=perf_counter):
    lock = console._store_write_lock
    phase = commands.diagnostic_phase
    holds = []
    current = None

    @contextmanager
    def measured_lock():
        nonlocal current
        with lock():
            if current is not None:
                yield
                return
            started = clock()
            current = dict(transaction_seconds=0., sql_calls=0, sql_seconds=0., longest_sql_seconds=0.)
            try:
                yield
            finally:
                current['outer_hold_seconds'] = clock() - started
                holds.append(current)
                current = None

    @contextmanager
    def measured_phase(name):
        # The command enters its preconnected transaction inside this phase.
        with phase(name):
            if current is None or name != 'store_transaction':
                yield
                return
            started = clock()
            try:
                yield
            finally:
                current['transaction_seconds'] += clock() - started

    def timed_sql(execute):
        def measured_execute(*args, **kwargs):
            if current is None:
                return execute(*args, **kwargs)
            started = clock()
            try:
                return execute(*args, **kwargs)
            finally:
                duration = clock() - started
                current['sql_calls'] += 1
                current['sql_seconds'] += duration
                current['longest_sql_seconds'] = max(current['longest_sql_seconds'], duration)
        return measured_execute

    patch.setattr(console, '_store_write_lock', measured_lock)
    patch.setattr(commands, 'diagnostic_phase', measured_phase)
    for method in ('execute', 'executemany'):
        patch.setattr(psycopg.Cursor, method, timed_sql(getattr(psycopg.Cursor, method)))
    started = clock()
    yield
    elapsed = clock() - started
    report = json.dumps(dict(source_history_rows=history_rows, command_seconds=elapsed, locks=holds))
    print(report)
    assert elapsed <= 3, report
    assert holds and max(row['outer_hold_seconds'] for row in holds) <= .250, report
    assert any(row['transaction_seconds'] and row['sql_calls'] for row in holds), report


def test_source_batch_lock_diagnostics_distinguish_sql_delay(monkeypatch, capsys):
    console = SimpleNamespace(_store_write_lock=nullcontext)
    # Equal lock holds, with different contributions from two SQL calls.
    for durations, outside_sql in (((.250, .125), 0.), ((.09375, .03125), .250)):
        now = 0.
        calls = iter(durations)

        def execute(*args):
            nonlocal now
            now += next(calls)

        with monkeypatch.context() as patch:
            patch.setattr(psycopg.Cursor, 'execute', execute)
            with pytest.raises(AssertionError) as failure:
                with _measure_source_batch(console, patch, 6, clock=lambda: now):
                    with console._store_write_lock(), commands.diagnostic_phase('store_transaction'):
                        psycopg.Cursor.execute(None, 'private query')
                        psycopg.Cursor.execute(None, 'another query')
                        now += outside_sql
            output = capsys.readouterr().out.strip()
            assert output in str(failure.value)
            assert json.loads(output) == dict(source_history_rows=6, command_seconds=.375, locks=[
                dict(outer_hold_seconds=.375, transaction_seconds=.375, sql_calls=2,
                     sql_seconds=sum(durations), longest_sql_seconds=max(durations))])


@pytest.mark.parametrize('history_count', [6, 1500])
def test_generation_source_batch_keeps_history_outside_command_and_rejects_stale(
    tmp_path, production_console, production_app, monkeypatch, history_count,
):
    from copy import deepcopy
    from src.review.revision_workflow import revise_object
    from tests.test_review_command_bounded_http_v1 import bounded_post_only, physical_state
    console, initial, command = system(tmp_path, production_console=production_console)
    sid = command['snapshot_id']
    documents = console.workflow_document_store
    rows = console._load_objects(sid)
    previous = next(obj for obj in initial if obj.get('proposed_object_type') == 'definition')
    while len(rows) < history_count:
        previous = revise_object(previous, deepcopy(previous), snapshot_id=sid,
            reason='Retained-history source command cost proof', actor='synthetic-fixture', force=True)
        rows.append(previous)
    console._save_objects(sid, rows, expected_revision=console.objects_revision(sid))
    with monkeypatch.context() as patch:
        def no_history(*args, **kwargs):
            raise AssertionError('source read loaded complete retained history')
        patch.setattr(documents, 'list_document_objects', no_history)
        inputs = read_review_document(console, console._account(command['actor_id']), sid, current_only=True)
    command['expected_revision'] = inputs.revision
    assert inputs.revision.startswith('review-generation-v1:') and len(inputs.revision) < 512
    with bounded_post_only(console, sid, monkeypatch), monkeypatch.context() as patch:
        with _measure_source_batch(console, patch, len(rows)):
            confirm_source_exclusions(console, **command)
    durable = physical_state(console, sid)
    with pytest.raises(ConsoleError, match='snapshot_object_write_conflict'):
        confirm_source_exclusions(console, **command)
    assert physical_state(console, sid) == durable
    assert documents.review_command_window(sid, [obj['object_id'] for obj in initial]) is not None


def test_group_capture_includes_nonadjacent_automatic_context_target(complete_postgres):
    """The current group oracle consumes block-span links without an OID edge."""
    from copy import deepcopy
    from src.integrity_kernel import stamp_canonical_hashes
    from src.review.review_command_v1 import capture_histories
    from src.review.source_context_commands_v1 import source_group_candidates
    from src.vorming.source_containers_v1 import partition
    from src.workflows.workflow_transaction_v1 import workflow_transaction
    from tests.test_review_command_storage_v1 import seed
    from tests.test_source_containers_v1 import context_story
    store, _, sid, _ = seed(complete_postgres)
    rows = context_story()
    knowledge = partition(rows)['knowledge'][0]
    source = next(row['record'] for row in partition(rows)['source'] if row['usage']['kind'] == 'linked_context')
    # Place unrelated structural heads on either side of the shown source;
    # nearest-neighbour discovery cannot accidentally supply the distant target.
    source['structure']['sequence'] = 10
    knowledge['structure']['sequence'] = 1000
    for obj in rows:
        stamp_canonical_hashes(obj)
    rows += [{'object_id': 'unrelated-heading-' + str(seq), 'object_version':'1.0',
              'object_type':'heading', 'structure': {'sequence':seq}, 'text':'Synthetic unrelated heading'}
             for seq in (9, 11, 999)]
    oid = source['object_id']
    assert oid not in {obj['object_id'] for group in source_group_candidates(rows).values() for obj in group}
    assert oid in {obj['object_id'] for group in source_group_candidates([source]).values() for obj in group}
    store.write_bundle(envelope=store.get_envelope(sid), objects=rows)
    with workflow_transaction(store):
        histories = capture_histories(SimpleNamespace(workflow_document_store=store), sid, oid,
            {'_dependency_ids':[oid]}, admission_context=True)
    assert knowledge['object_id'] in {obj['object_id'] for obj in histories}
    assert oid not in {obj['object_id'] for group in source_group_candidates(histories).values() for obj in group}


def test_source_batch_final_audit_failure_rolls_back_all_native_state(tmp_path, production_console):
    from src.review.source_context_commands_v1 import confirm_source_exclusions
    from tests.test_review_command_bounded_http_v1 import physical_state
    console, initial, command = system(tmp_path, production_console=production_console)
    store = console.workflow_document_store
    sid = command['snapshot_id']
    before = physical_state(console, sid)
    window = store.review_command_window(sid, [obj['object_id'] for obj in initial])
    events = console.workflow_review_store.read_events()
    with store._connect() as con:
        con.execute("CREATE FUNCTION workflow.test_batch_audit_failure() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN RAISE EXCEPTION 'late_source_audit_failure'; END $$")
        con.execute('CREATE CONSTRAINT TRIGGER test_batch_audit_failure AFTER INSERT ON workflow.review_events '
                    'DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION workflow.test_batch_audit_failure()')
    with pytest.raises(Exception, match='late_source_audit_failure'):
        confirm_source_exclusions(console, **command)
    assert physical_state(console, sid) == before
    assert store.review_command_window(sid, [obj['object_id'] for obj in initial]).frontiers == window.frontiers
    assert console.workflow_review_store.read_events() == events


def test_group_reset_requires_original_source_fragments(tmp_path, production_console, monkeypatch):
    from src.operations_console_v1 import ConsoleError
    from src.review.source_context_commands_v1 import confirm_source_group, reset_source_group
    from tests.test_b6_source_group_command import _document, _by_text, _command, FIRST
    from tests.test_review_command_bounded_http_v1 import physical_state
    console, sid, reviewer = _document(tmp_path, production_console=production_console)
    member = _by_text(console, sid, FIRST)
    confirm_source_group(console, **_command(console, sid, reviewer, ids=[member['object_id']]))
    revision = console.objects_revision(sid)
    before = physical_state(console, sid)
    def unavailable(*args, **kwargs):
        raise ConsoleError('source_read_fragments_unavailable')
    monkeypatch.setattr(console, '_read_source_fragments', unavailable)
    with pytest.raises(ConsoleError, match='source_read_fragments_unavailable'):
        reset_source_group(console, actor_id=reviewer, snapshot_id=sid, group_command_id='group-1',
                           reason='Recheck original source', command_id='reset-failure', expected_revision=revision)
    assert physical_state(console, sid) == before


def test_group_validates_changed_unchecked_member_with_fresh_generation(tmp_path, production_console):
    from src.operations_console_v1 import ConsoleError
    from src.review.review_passage_read_v1 import _revision
    from src.review.source_context_commands_v1 import confirm_source_group, confirm_source_context
    from tests.test_b6_source_group_command import _document, _by_text, _command, FIRST, SECOND
    from tests.test_review_command_bounded_http_v1 import physical_state
    console, sid, reviewer = _document(tmp_path, production_console=production_console)
    selected, unchecked = _by_text(console, sid, FIRST), _by_text(console, sid, SECOND)
    command = _command(console, sid, reviewer, ids=[selected['object_id']])
    confirm_source_context(console, actor_id=reviewer, snapshot_id=sid,
        source_object_id=unchecked['object_id'], role='excluded', target_object_ids=[],
        reason='Independent source decision', command_id='changed-unchecked', expected_revision=console.objects_revision(sid))
    _, generation = console.workflow_document_store.review_document_input(sid)
    before = physical_state(console, sid)
    events = console.workflow_review_store.read_events()
    with pytest.raises(ConsoleError, match='source_group_members_changed'):
        confirm_source_group(console, **{**command, 'expected_revision':_revision(sid, generation)})
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events() == events
