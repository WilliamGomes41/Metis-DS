"""Temporary native worker ownership of the existing authorized attempt.

No new command, retry or budget authority. Locks are document then attempt,
matching TaskCheckpointWriter and activation. A lost provider response may be
retried after lease loss; committed task results are never repeated.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Thread
import logging
from copy import deepcopy
from datetime import datetime, timedelta
import uuid

from src.console_error import ConsoleError
from src.vorming.processing_trace_v1 import ProcessingLoopHealth
from src.vorming import processing_retry_v1 as retry_clock
from src.vorming.processing_document_budget_v1 import leased, document_scoped, budget as document_budget, worker_expired
from src.vorming.source_selection_authorization_v1 import authorize_account
from src.vorming import source_processing_configuration_v1 as processing_configuration
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.processing_attempt_lock_v1 import locked

def now():
    return retry_clock.now()


_STOP = ContextVar('source_worker_stop', default=None)
HEARTBEAT_SECONDS = 30
LOG = logging.getLogger(__name__)


@contextmanager
def worker_execution(stop_event, *, console, sid, attempt):
    token = _STOP.set(stop_event)
    ended = Event()
    heartbeat = None
    if leased(attempt):
        def maintain():
            health = ProcessingLoopHealth(LOG, 'source_worker_lease_renewal', attempt=attempt.get('attempt_id'))
            while not ended.wait(HEARTBEAT_SECONDS):
                try:
                    renewed = renew(console, sid, attempt)
                except Exception:
                    # Loss of a database connection grants no additional time.
                    # Existing protected writes still reject an expired lease.
                    health.failed()
                    continue
                if not renewed:
                    health.failed(terminal_event='source_worker_lease_lost')
                    return
                health.succeeded()
        heartbeat = Thread(target=maintain, daemon=True, name='source-worker-lease')
        heartbeat.start()
    try:
        yield
    finally:
        ended.set()
        if heartbeat is not None:
            heartbeat.join(timeout=6)
        _STOP.reset(token)


class WorkerHandover(ConsoleError):
    def __init__(self):
        super().__init__('processing_worker_handover')


def validate(console, con, document, row, active):
    # Worker leases do not grant authorization and never extend the hard limit.
    if datetime.fromisoformat(active['expires_at']) <= now():
        raise ConsoleError('source_task_budget_exhausted' if document_scoped(active) else 'processing_attempt_expired')
    document_budget(active)
    dispatch = active['dispatch']
    if dispatch.get('budget_expires_at') and datetime.fromisoformat(dispatch['budget_expires_at']) <= now():
        raise ConsoleError('source_task_budget_exhausted')
    if (active['source_hash'] != document['sha256'] or active['source_version'] != document['version']
            or row['object_generation'] != document['object_generation']):
        raise ConsoleError('processing_command_conflict')
    if active.get('kind') == 'human_annotation_build':
        from src.vorming.human_annotation_contract_v1 import MODE
        from src.vorming.annotation_storage_guards_v1 import require_storage
        require_storage(con)
        if active.get('producer_contract') != MODE or not con.execute(
                'SELECT workflow.annotation_seal_current(%s,%s) AS valid',
                (document['snapshot_id'], active.get('annotation_seal_id'))).fetchone()['valid']:
            raise ConsoleError('annotation_seal_stale')
    elif active.get('kind') == 'human_annotation_source':
        from src.vorming.annotation_source_configuration_v1 import require_storage, validate_configuration
        require_storage(con)
        validate_configuration(console, document, active)
    elif active.get('processing_configuration') != processing_configuration.configuration(console):
        raise ConsoleError('processing_configuration_changed')
    _authorize_worker(con, document, active)
    if console.workflow_document_store._release_history_locked(con, document['snapshot_id'], include_objects=True):
        raise ConsoleError('published_objects_must_not_be_rewritten')


def _authorize_worker(con, document, active):
    account = con.execute('SELECT account_id,roles,retirement FROM workflow.accounts WHERE account_id=%s FOR SHARE',
        (active['actor_id'],)).fetchone()
    if not account:
        raise ConsoleError('not_authenticated')
    document['named_reviewers'] = [r['account_id'] for r in con.execute(
        'SELECT account_id FROM workflow.document_reviewers WHERE snapshot_id=%s', (document['snapshot_id'],)).fetchall()]
    authorize_account(account, document)


def block(con, snapshot_id, active, error):
    from src.vorming.human_annotation_recovery_v1 import finish_task_failure
    finish_task_failure(con, snapshot_id, active, error)
    active['dispatch'].update(state='blocked', blocked_reason=error.code,
        required_action='Nieuwe geautoriseerde start of herstel na oplossen van de blokkade.')


def native_attempt(console, sid, attempt_id=None):
    attempt = FormationTaskStore(console.workflow_document_store).native_attempt(sid, attempt_id)
    return attempt if attempt and leased(attempt) else None


def discover(console, sid, attempt):
    """Recheck a scan candidate against the locked task before recovery."""
    if attempt is None:
        return None
    with locked(console, sid, attempt['attempt_id']) as (con, document, row, active):
        if active['state'] != 'running':
            return None
        if not leased(active):
            dispatch = active.get('dispatch') or {}
            if dispatch.get('version') != 'source-dispatch-v1':
                return None
            retry_clock.expire_running({retry_clock.KEY: [active]}, now())
            return deepcopy(active) if active['state'] == 'running' and dispatch.get('state') == 'pending' else None
        try:
            validate(console, con, document, row, active)
        except ConsoleError as error:
            block(con, sid, active, error)
            return None
        dispatch = active['dispatch']
        if dispatch['state'] == 'claimed' and (datetime.fromisoformat(dispatch['lease_expires_at']) <= now() or worker_expired(active, now())):
            dispatch.update(state='pending', token=None, released_at=now().isoformat(), release_reason='lease_expired')
        return deepcopy(active) if dispatch['state'] == 'pending' else None


def claim_native(console, sid, attempt_id, *, actor_id=None, stop_event=None, worker_seconds):
    result = None
    denied = None
    with locked(console, sid, attempt_id) as (con, document, row, active):
        if actor_id is not None and active['actor_id'] != actor_id:
            raise ConsoleError('processing_command_conflict')
        dispatch = active.get('dispatch') or {}
        with_lease = leased(active)
        if not with_lease:
            retry_clock.assert_active({retry_clock.KEY: [active]}, attempt_id, now())
            _authorize_worker(con, document, active)
            if dispatch.get('version') != 'source-dispatch-v1':
                return None
        if active['state'] != 'running' or dispatch.get('state') != 'pending':
            return None
        if stop_event is not None and stop_event.is_set():
            return None
        try:
            if with_lease:
                validate(console, con, document, row, active)
        except ConsoleError as error:
            block(con, sid, active, error)
            denied = error
        else:
            clock = now()
            dispatch.update(state='claimed', token=uuid.uuid4().hex, claimed_at=clock.isoformat())
            from src.vorming.processing_trace_v1 import runtime_identity
            active.setdefault('diagnostic', {})['execution_runtime'] = runtime_identity()
            if with_lease:
                expires = datetime.fromisoformat(active['expires_at'])
                if document_scoped(active):
                    dispatch['worker_expires_at'] = min(expires, clock+timedelta(seconds=min(active['limits']['attempt'],active['document_budget']['max_worker_seconds']))).isoformat()
                    expires = datetime.fromisoformat(dispatch['worker_expires_at'])
                dispatch.update(claim_number=dispatch.get('claim_number', 0)+1,
                    worker_until=(clock+timedelta(seconds=worker_seconds)).isoformat(),
                    lease_expires_at=min(expires, clock+timedelta(seconds=worker_seconds+180)).isoformat())
                FormationTaskStore.checkpoint(con, attempt_id, 'worker_claimed', {
                    'worker_claim': {k:dispatch[k] for k in ('claim_number','claimed_at','lease_expires_at','worker_until','worker_expires_at') if k in dispatch}})
            result = deepcopy(active)
    if denied:
        raise denied
    return result


def renew(console, sid, claimed):
    """Keep long preparation alive without renewing command authorization.

    The same token is required. Hard expiry and formation budget never move;
    process death stops this disposable timer, leaving a discoverable SQL lease.
    """
    with locked(console, sid, claimed['attempt_id']) as (con, document, row, active):
        dispatch = active.get('dispatch') or {}
        if (active['state'] != 'running' or dispatch.get('state') != 'claimed'
                or dispatch.get('token') != claimed['dispatch']['token']):
            return False
        if datetime.fromisoformat(dispatch['lease_expires_at']) <= now() or worker_expired(active, now()):
            return False  # A worker cannot revive its already lost ownership.
        try:
            validate(console, con, document, row, active)
        except ConsoleError as error:
            block(con, sid, active, error)
            return False
        boundary = datetime.fromisoformat(active['expires_at'])
        if document_scoped(active):
            boundary = min(boundary, datetime.fromisoformat(dispatch['worker_expires_at']))
        if dispatch.get('budget_expires_at'):
            boundary = min(boundary, datetime.fromisoformat(dispatch['budget_expires_at']))
        dispatch['lease_expires_at'] = min(boundary, max(datetime.fromisoformat(dispatch['lease_expires_at']),
            now()+timedelta(seconds=180))).isoformat()
        dispatch['heartbeat_at'] = now().isoformat()
        return True


def before_task(writer):
    """Check the current owner and durable budget before each external call.

    A fixed wall-clock allowance is conservative across crashes/downtime and
    preserves the existing elapsed-time budget; switching worker never renews it.
    """
    handover = False
    with writer._locked() as (con, active):
        dispatch = active.get('dispatch') or {}
        if not leased(active):
            return None
        clock = now()
        if 'budget_expires_at' not in dispatch:
            dispatch['budget_expires_at'] = min(datetime.fromisoformat(active['expires_at']),
                clock+timedelta(seconds=active['document_budget']['window_seconds'] if document_scoped(active) else active['limits']['total'])).isoformat()
        remaining = (datetime.fromisoformat(dispatch['budget_expires_at'])-clock).total_seconds()
        if remaining <= 0:
            raise ConsoleError('source_task_budget_exhausted')
        lease_remaining = (datetime.fromisoformat(dispatch['lease_expires_at'])-clock).total_seconds()-5
        stop = _STOP.get()
        if lease_remaining <= 0 or ((datetime.fromisoformat(dispatch['worker_until']) <= clock or (stop is not None and stop.is_set())) and getattr(writer, 'committed_this_worker', False)):
            dispatch.update(state='pending', token=None, released_at=clock.isoformat(), release_reason='worker_boundary')
            writer.store.checkpoint(con, writer.attempt_id, 'worker_handover', {
                'worker_handover': {'claim_number':dispatch['claim_number'], 'released_at':dispatch['released_at'],
                    'task_plan_ref':writer.plan_reference, 'validator_input_ref':writer.input_reference}})
            handover = True
        elif writer._next_cursor is not None:
            cursor = dispatch.get('formation_cursor')
            if cursor is None or cursor['phase'] != writer._next_cursor['phase']:
                dispatch['formation_cursor'] = {'phase':writer._next_cursor['phase'], 'position':-1}
    if handover:
        raise WorkerHandover()
    return min(remaining, lease_remaining)
