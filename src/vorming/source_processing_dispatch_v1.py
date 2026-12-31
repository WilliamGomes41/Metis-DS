"""Kernel delivery over existing durable attempts; memory is only a wake hint."""
import asyncio
import logging
from contextlib import nullcontext
from threading import Event

from src.console_error import ConsoleError
from src.vorming.source_selection_authorization_v1 import authorize
from src.vorming.processing_trace_v1 import ProcessingLoopHealth
from src.vorming.processing_retry_v1 import now

LOG = logging.getLogger(__name__)
WORKER_SECONDS = 240


def claim(console, *, snapshot_id, attempt_id, actor_id=None, stop_event=None):
    """One short SQL row transaction chooses the only executing worker."""
    from src.vorming.worker_handover_v1 import native_attempt, claim_native
    if actor_id is not None:
        native = native_attempt(console, snapshot_id, attempt_id)
        # A denied first caller must not block an authorized worker's command.
        if native and (actor_id != native["actor_id"] or not native["dispatch"].get("claim_number")):
            authorize(console, actor_id, console._envelope(snapshot_id))
    result = claim_native(console, snapshot_id, attempt_id, actor_id=actor_id,
                          stop_event=stop_event, worker_seconds=WORKER_SECONDS)
    if result is not None:
        from src.vorming.processing_trace_v1 import observe
        observe("processing_claimed", snapshot_id, result)
    return result


def pending(console, *, limit=None, after_snapshot=None):
    """Discover authorized unclaimed work; never turn receipt into a command."""
    found = []
    if limit is not None and limit <= 0:
        return found
    rows = console.workflow_document_store.dispatched_snapshot_ids(
        # Expired documents consume discovery capacity, not the returned task limit.
        clock=now(), limit=max(50, limit) if limit is not None else None, after_snapshot=after_snapshot)
    from src.vorming.worker_handover_v1 import discover
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    tasks = FormationTaskStore(console.workflow_document_store)
    for sid in rows:
        available = discover(console, sid, tasks.native_attempt(sid, None))
        if available is not None:
            found.append((sid, available))
            if limit is not None and len(found) >= limit:
                break
    return found


def retire_open_tree_attempts(console):
    """Close pre-cutover model commands under their ordinary activation lock."""
    from src.vorming.human_annotation_decision_tree_v1 import RETIRED
    from src.vorming.processing_retry_v1 import finish

    with console.workflow_document_store._connect() as con:
        rows = con.execute("""
            SELECT d.snapshot_id, a.payload->>'attempt_id' AS attempt_id
              FROM workflow.processing_attempts a JOIN workflow.documents d USING(snapshot_id)
             WHERE d.class='beslisboom' AND a.payload->>'state'='running'
               AND a.payload->>'kind' NOT IN ('human_annotation_source','human_annotation_build')
        """).fetchall()
    for row in rows:
        sid, aid = row['snapshot_id'], row['attempt_id']
        with console._reprocessing_transaction(sid):
            envelope = console._processing_command_envelope(sid, attempt_id=aid)
            active = next((a for a in envelope.get('processing_attempts', []) if a['attempt_id'] == aid), None)
            if active and active['state'] == 'running':
                finish(envelope, aid, state='failed', error=ConsoleError(RETIRED))
                if active.get('dispatch'):
                    active['dispatch'].update(state='blocked', token=None, blocked_reason=RETIRED)
                console._commit_prepared_store(envelopes={sid: envelope}, snapshot_id=sid)


class SourceProcessingDispatcher:
    def __init__(self, console, *, shutdown_grace=5):
        self.console = console
        self.workers = set()
        self.scheduled = set()
        self.poller = None
        self.max_workers = 2
        self.shutdown_grace = shutdown_grace
        self.stopping = Event()
        self.scan_health = ProcessingLoopHealth(LOG, "source_dispatch_scan")
        self.scan_after = None  # disposable fairness cursor, never command state

    def notify(self, sid, attempt):
        key = (sid, attempt["attempt_id"])
        if self.stopping.is_set() or key in self.scheduled or len(self.workers) >= self.max_workers:
            return False
        self.scheduled.add(key)
        task = asyncio.create_task(self._deliver(sid, attempt))
        self.workers.add(task)
        def finished(done):
            self.workers.discard(done)
            self.scheduled.discard(key)
        task.add_done_callback(finished)
        return True

    def _execute(self, sid, attempt):
        if self.stopping.is_set():
            return
        # Acquire the extractor's existing shared lock before the durable claim.
        # A busy slot leaves this exact command pending, without failure/retry.
        from src.vorming.docling_pdf_v1 import reserve_conversion_capacity
        uses_docling = (attempt.get("processing_configuration") or {}).get("docling")
        needs_slot = uses_docling and self.console._envelope(sid)["content_kind"] == "pdf"
        with reserve_conversion_capacity() if needs_slot else nullcontext(True) as available:
            if available and not self.stopping.is_set():
                self.console.execute_source_selection(actor_id=attempt["actor_id"],
                    snapshot_id=sid, attempt=attempt, _dispatch_stop=self.stopping)

    async def _deliver(self, sid, attempt):
        try:
            from src.request_diagnostics_v1 import detached_request_diagnostics
            from src.console_performance_v1 import detached_performance_scope
            from src.console_read_snapshot_v1 import detached_document_reads
            with detached_request_diagnostics(), detached_performance_scope(), detached_document_reads():
                await asyncio.to_thread(self._execute, sid, attempt)
        except Exception as exc:
            # Kernel failure evidence/expiry remains authoritative. Do not
            # print provider prose, source text or credentials: only the
            # kernel-bounded code that the failed attempt also stores.
            from src.vorming.processing_trace_v1 import observe, token
            observe('processing_delivery_stopped', sid, attempt)
            LOG.warning("source_dispatch_attempt_stopped code=%s",
                        token(getattr(exc, "code", None), r'[a-z][a-z0-9_]{0,95}') or "unclassified")

    async def scan(self):
        room = self.max_workers - len(self.workers)
        if self.stopping.is_set() or room <= 0:
            return
        for sid, attempt in await asyncio.to_thread(pending, self.console, limit=room, after_snapshot=self.scan_after):
            self.scan_after = sid
            self.notify(sid, attempt)
        self.scan_health.succeeded()

    async def _poll(self):
        while True:
            await asyncio.sleep(1)
            try:
                await self.scan()
            except Exception:
                self.scan_health.failed()

    async def start(self):
        await asyncio.to_thread(retire_open_tree_attempts, self.console)
        await self.scan()
        self.poller = asyncio.create_task(self._poll())

    async def stop(self):
        self.stopping.set()
        if self.poller:
            self.poller.cancel()
            await asyncio.gather(self.poller, return_exceptions=True)
        # Do not cancel to_thread handles: cancellation does not stop a thread.
        # After this grace, active threads still own their original expiry/fences.
        # This bounds the ASGI hook, not whole-process termination.
        if self.workers:
            _, unfinished = await asyncio.wait(tuple(self.workers), timeout=self.shutdown_grace)
            if unfinished:
                LOG.warning("source_dispatch_shutdown_execution_unresolved")


def install_dispatcher(app, console):
    dispatcher = SourceProcessingDispatcher(console)
    app.state.source_selection_workers = dispatcher.workers  # diagnostics only
    app.add_event_handler("startup", dispatcher.start)
    app.add_event_handler("shutdown", dispatcher.stop)
    return dispatcher
