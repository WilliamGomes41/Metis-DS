"""One delivery authority under backlog, capacity contention and shutdown.
# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.semantic_fixture_support import bind_fixture_selections
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta
import json
import multiprocessing
import os
import sys
from threading import Event

import pytest
from fastapi.testclient import TestClient

from src.vorming.docling_pdf_v1 import reserve_conversion_capacity, release_conversion_capacity, extract
from src.operations_console_v1 import ConsoleError
from src.vorming.processing_retry_v1 import now
from src.vorming.source_processing_dispatch_v1 import SourceProcessingDispatcher, pending, claim
from tests.test_availability_repair import accounts, bind, provider, state, installed_app, login, drain
from tests.test_pre_review_semantic_v1 import _fragment
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401


@pytest.fixture(params=["local", "postgres"])
def console(request, tmp_path, *, production_console):
    if request.param == "postgres":
        return production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    return state(tmp_path, production_console=production_console)


def receive(console, actor, reviewer, name, *, pdf=False):
    return console.receive_source(actor_id=actor, filename=name + (".pdf" if pdf else ".html"),
        data=b"%PDF-1.4\nsynthetic" if pdf else b"<html><body><p>Gebruik geen zalf.</p></body></html>",
        content_type="application/pdf" if pdf else "text/html", ingest_kind="new",
        title=name, version="1", date="2026-10-09", live_url="", class_="richtlijn",
        family=name, named_reviewers=[actor, reviewer], command_id="receipt-" + name)["snapshot_id"]


def reserve(console, actor, sid):
    reserved = console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id="start-" + sid,
        expected_revision=console.objects_revision(sid))[0]
    stored, = console._processing_history_envelope(sid)["processing_attempts"]
    assert {k: v for k, v in stored.items() if k != "_record_version"} == reserved
    return stored


def test_removed_tree_routes_never_reserve_or_execute(console, monkeypatch):
    actor, reviewer = accounts(console)
    bind(console, provider)
    sid = receive(console, actor, reviewer, "technical")
    def forbidden(**kwargs):
        raise AssertionError("technical navigation executed or reserved processing")
    monkeypatch.setattr(console, "retry_pre_review", forbidden)
    monkeypatch.setattr(console, "resume_formation", forbidden)
    monkeypatch.setattr(console, "reserve_source_selection", forbidden)
    app = installed_app(console)
    with TestClient(app, base_url="https://testserver") as client:
        login(client)
        for route in ("/tree/reprocess", "/tree/resume-formation"):
            response = client.post(route, data={"snapshot_id": sid, "command_id": "old",
                "expected_revision": "old"}, follow_redirects=False)
            assert response.status_code == 404
        assert console._processing_history_envelope(sid).get("processing_attempts", []) == []
        assert console.snapshot_objects(sid) == []
        page = client.get("/inzicht/document", params={"document": sid}).text
        assert "Naar Vorming voor Starten of Hervatten" not in page
        stranger = console.create_account(username="stranger", password="fixture-only", roles=("reviewer",))
        login(client, stranger["username"])
        for route in ("/tree/reprocess", "/tree/resume-formation"):
            assert client.post(route, data={"snapshot_id": sid}, follow_redirects=False).status_code == 404


def test_notify_and_scan_bound_handles_shutdown_keeps_unstarted_work(console):
    actor, reviewer = accounts(console)
    entered, release = Event(), Event()
    calls = []
    def paused(*args):
        calls.append(1)
        if len(calls) == 2:
            entered.set()
        assert release.wait(10)
        return provider(*args)
    bind(console, paused)
    ids = [receive(console, actor, reviewer, "backlog" + str(i)) for i in range(6)]
    attempts = [reserve(console, actor, sid) for sid in ids]
    async def scenario():
        dispatcher = SourceProcessingDispatcher(console, shutdown_grace=.01)
        for sid, attempt in zip(ids, attempts):
            dispatcher.notify(sid, attempt)
        try:
            assert len(dispatcher.workers) == 2
            assert await asyncio.to_thread(entered.wait, 5)
            for sid, attempt in zip(ids, attempts):
                assert not dispatcher.notify(sid, attempt)
            await dispatcher.scan()
            assert len(dispatcher.workers) == 2 and len(calls) == 2
            assert len(pending(console, limit=1)) == 1
            await asyncio.wait_for(dispatcher.stop(), timeout=1)
            assert len(dispatcher.workers) == 2  # grace did not pretend threads stopped
            for sid, attempt in zip(ids[2:], attempts[2:]):
                stored = console._processing_history_envelope(sid)["processing_attempts"][-1]
                assert stored == attempt and stored["dispatch"]["state"] == "pending"
            assert not dispatcher.notify(ids[-1], attempts[-1])
        finally:
            release.set()
            await asyncio.gather(*tuple(dispatcher.workers))
        recovered = SourceProcessingDispatcher(console)
        for _ in range(3):
            await recovered.scan()
            await asyncio.gather(*tuple(recovered.workers))
        await recovered.stop()
    asyncio.run(scenario())
    assert len(calls) == 6
    assert all(console._processing_history_envelope(sid)["processing_attempts"][-1]["state"] == "succeeded" for sid in ids)


def test_shutdown_before_scheduled_thread_claim_leaves_pending(console):
    actor, reviewer = accounts(console)
    calls = []
    bind(console, lambda *args: calls.append(1) or provider(*args))
    sid = receive(console, actor, reviewer, "not-started")
    attempt = reserve(console, actor, sid)
    async def scenario():
        dispatcher = SourceProcessingDispatcher(console)
        assert dispatcher.notify(sid, attempt)
        await dispatcher.stop()  # no event-loop yield between notify and stop
        assert not dispatcher.workers
    asyncio.run(scenario())
    assert calls == []
    assert console._processing_history_envelope(sid)["processing_attempts"][-1] == attempt


def test_stop_event_checked_inside_claim_transaction(console, monkeypatch):
    from contextlib import contextmanager
    actor, reviewer = accounts(console)
    bind(console, provider)
    sid = receive(console, actor, reviewer, "claim-stop")
    attempt = reserve(console, actor, sid)
    stop = Event()
    from src.vorming import worker_handover_v1
    original = worker_handover_v1.locked
    @contextmanager
    def stopping_transaction(*args):
        with original(*args) as locked:
            stop.set()
            yield locked
    monkeypatch.setattr(worker_handover_v1, "locked", stopping_transaction)
    assert claim(console, snapshot_id=sid, attempt_id=attempt["attempt_id"], stop_event=stop) is None
    assert console._processing_history_envelope(sid)["processing_attempts"][-1] == attempt


def _hold_conversion_slot(path, entered, release):
    os.environ["METIS_DOCLING_LOCK_PATH"] = path
    with reserve_conversion_capacity() as available:
        assert available
        entered.set()
        assert release.wait(15)


@pytest.mark.parametrize("dispatchers", [1, 2])
def test_pdf_capacity_other_process_keeps_durable_command_pending_then_recovers(console, tmp_path, monkeypatch, dispatchers):
    monkeypatch.setenv("METIS_PDF_EXTRACTOR", "docling")
    monkeypatch.setenv("METIS_DOCLING_LOCK_PATH", str(tmp_path / "conversion.lock"))
    actor, reviewer = accounts(console)
    calls = []
    def checked_provider(*args):
        # Retained/synthetic extraction has released the handoff before inference.
        with reserve_conversion_capacity() as available:
            assert available
        calls.append(1)
        return provider(*args)
    bind(console, checked_provider)
    monkeypatch.setattr(console, "_extract", lambda *args, **kw: [_fragment("p1", "Gebruik geen zalf.")])
    ids = [receive(console, actor, reviewer, "pdf" + str(i), pdf=True) for i in range(2)]
    attempts = [reserve(console, actor, sid) for sid in ids]
    context = multiprocessing.get_context("spawn")
    entered, release = context.Event(), context.Event()
    process = context.Process(target=_hold_conversion_slot,
        args=(str(tmp_path / "conversion.lock"), entered, release))
    process.start()
    try:
        assert entered.wait(5)
        async def blocked():
            deliveries = [SourceProcessingDispatcher(console) for _ in range(dispatchers)]
            for delivery in deliveries:
                await delivery.scan()
                await asyncio.gather(*tuple(delivery.workers))
                await delivery.stop()
        asyncio.run(blocked())
        for sid, attempt in zip(ids, attempts):
            assert console._processing_history_envelope(sid)["processing_attempts"][-1] == attempt
        assert calls == []
        app = installed_app(console)
        with TestClient(app, base_url="https://testserver") as client:
            login(client)
            drain(client, app)
            screen = client.get("/source-selection", params={"document": ids[0]}).text
            assert 'lopende verwerking' in screen and 'data-source-poll' not in screen
            assert console._processing_history_envelope(ids[0])['processing_attempts'][-1]['dispatch']['state'] == 'pending'
            assert 'window.location.reload' not in screen
            assert ">Hervatten</button>" not in screen

            response = client.get("/source-selection/progress", params={"snapshot": ids[0]})
            assert response.status_code == 200
            assert response.json()["rows"] == []
            assert calls == []
            for sid, attempt in zip(ids, attempts):
                assert console._processing_history_envelope(sid)["processing_attempts"] == [attempt]
    finally:
        release.set()
        process.join(5)
        if process.is_alive():
            process.terminate()
            process.join(5)
    assert process.exitcode == 0
    async def recovered():
        delivery = SourceProcessingDispatcher(console)
        for _ in range(3):
            await delivery.scan()
            await asyncio.gather(*tuple(delivery.workers))
        await delivery.stop()
    asyncio.run(recovered())
    assert calls == [1, 1]
    for sid in ids:
        stored = console._processing_history_envelope(sid)["processing_attempts"]
        assert len(stored) == 1 and stored[-1]["state"] == "succeeded"


def test_extractor_consumes_same_descriptor_and_releases_before_scope_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("METIS_DOCLING_LOCK_PATH", str(tmp_path / "conversion.lock"))
    monkeypatch.setenv("METIS_DOCLING_PYTHON", sys.executable)
    monkeypatch.setenv("METIS_DOCLING_ARTIFACTS_PATH", str(tmp_path))
    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"%PDF-1.4\nsynthetic")
    def conversion(command, *, pass_fds, **kw):
        with reserve_conversion_capacity() as available:
            assert not available  # conversion slot remains held through actual worker boundary
        os.write(pass_fds[-1], json.dumps({"result": {"metrics": {}}}).encode())
        return {"worker_reaped": True}
    monkeypatch.setattr("src.vorming.docling_pdf_v1.supervise", conversion)
    monkeypatch.setattr("src.vorming.docling_pdf_v1.translate", lambda *a, **kw: ["translated"])
    with reserve_conversion_capacity() as available:
        assert available
        assert extract(pdf, document_id="document", source_id="source") == ["translated"]
        with reserve_conversion_capacity() as after:
            assert after  # conversion lock is not held during later inference


def test_reserved_capacity_released_on_exception_and_retained_source_path(tmp_path, monkeypatch):
    monkeypatch.setenv("METIS_DOCLING_LOCK_PATH", str(tmp_path / "conversion.lock"))
    with pytest.raises(RuntimeError):
        with reserve_conversion_capacity() as available:
            assert available
            raise RuntimeError("synthetic")
    with reserve_conversion_capacity() as available:
        assert available
        release_conversion_capacity()
        with reserve_conversion_capacity() as second:
            assert second


def test_waiting_keeps_original_expiry_and_retry_budget(console, monkeypatch):
    actor, reviewer = accounts(console)
    bind(console, provider)
    sid = receive(console, actor, reviewer, "expiry")
    attempt = reserve(console, actor, sid)
    future = datetime.fromisoformat(attempt["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr("src.vorming.source_processing_dispatch_v1.now", lambda: future)
    monkeypatch.setattr("src.vorming.worker_handover_v1.now", lambda: future)
    assert pending(console) == []
    stored = console._processing_history_envelope(sid)["processing_attempts"][-1]
    assert stored["expires_at"] == attempt["expires_at"]
    assert stored["state"] == "failed" and stored["dispatch"]["state"] == "blocked"
    assert stored["dispatch"]["blocked_reason"] == "processing_attempt_expired"
    result = console.processing_status(sid, actor_id=actor)
    assert result["retry_attempts_used"] == 1


def test_busy_pdf_prefix_does_not_starve_unrelated_html(console, tmp_path, monkeypatch):
    monkeypatch.setenv("METIS_PDF_EXTRACTOR", "docling")
    monkeypatch.setenv("METIS_DOCLING_LOCK_PATH", str(tmp_path / "fairness.lock"))
    actor, reviewer = accounts(console)
    calls = []
    bind(console, lambda *args: calls.append(1) or provider(*args))
    pdfs = [receive(console, actor, reviewer, "busy" + str(i), pdf=True) for i in range(2)]
    html = receive(console, actor, reviewer, "unrelated")
    for sid in [*pdfs, html]:
        reserve(console, actor, sid)
    async def scenario():
        dispatcher = SourceProcessingDispatcher(console)
        # Match durable enumeration rather than relying on random snapshot ids.
        rows = {row["snapshot_id"]: row for row in console.list_envelopes()}
        monkeypatch.setattr(console, "list_envelopes", lambda: [rows[sid] for sid in [*pdfs, html]])
        with reserve_conversion_capacity() as available:
            assert available
            for _ in range(2):
                await dispatcher.scan()
                await asyncio.gather(*tuple(dispatcher.workers))
            assert console._processing_history_envelope(html)["processing_attempts"][-1]["state"] == "succeeded"
            assert all(console._processing_history_envelope(sid)["processing_attempts"][-1]["dispatch"]["state"] == "pending" for sid in pdfs)
        await dispatcher.stop()
    asyncio.run(scenario())
    assert calls == [1]


def test_stopped_delivery_logs_only_the_bounded_failure_code(caplog):
    # INC-01: the stop warning named no cause; the stored attempt code was
    # needed to explain it. Exception prose never reaches the log.
    dispatcher = SourceProcessingDispatcher(console=None)
    attempt = {"attempt_id": "pa_00000000000000000000000000000000"}
    for error, expected in ((ConsoleError("docling_page_text_unverified", "page 4 text"), "docling_page_text_unverified"),
                            (RuntimeError("provider prose with Secret"), "unclassified")):
        def failing(sid, attempt, error=error):
            raise error
        dispatcher._execute = failing
        caplog.clear()
        with caplog.at_level("WARNING", logger="src.vorming.source_processing_dispatch_v1"):
            asyncio.run(dispatcher._deliver("snap-1", attempt))
        messages = [record.getMessage() for record in caplog.records]
        assert f"source_dispatch_attempt_stopped code={expected}" in messages
        assert not any("page 4" in m or "Secret" in m for m in messages)


def test_scan_outage_skips_full_capacity_and_recovers_pending_command(console, monkeypatch, caplog):
    actor, reviewer = accounts(console)
    calls = []
    bind(console, lambda *args: calls.append(1) or provider(*args))
    sid = receive(console, actor, reviewer, "scan-recovery")
    attempt = reserve(console, actor, sid)
    dispatcher = SourceProcessingDispatcher(console)
    store = console.workflow_document_store
    discover = store.dispatched_snapshot_ids
    scans, waits = [], []
    monkeypatch.setattr("src.vorming.processing_trace_v1.monotonic", lambda: len(waits))

    def interrupted(**kwargs):
        scans.append(len(waits))
        if len(scans) in {1, 2, 4}:
            raise ConnectionError("private connection details")
        return discover(**kwargs)

    async def tick(seconds):
        if len(waits) == 5:
            raise asyncio.CancelledError
        waits.append(seconds)
        # A skipped scan between failures must not announce recovery.
        dispatcher.max_workers = 0 if len(waits) == 2 else 2

    async def scenario():
        with monkeypatch.context() as outage:
            outage.setattr(store, "dispatched_snapshot_ids", interrupted)
            outage.setattr(asyncio, "sleep", tick)
            with pytest.raises(asyncio.CancelledError):
                await dispatcher._poll()
        await asyncio.gather(*tuple(dispatcher.workers))
        await dispatcher.stop()

    with caplog.at_level("INFO", logger="src.vorming.source_processing_dispatch_v1"):
        asyncio.run(scenario())
    assert waits == [1] * 5 and scans == [1, 3, 4, 5]
    assert calls == [1]
    stored = console._processing_history_envelope(sid)["processing_attempts"]
    assert len(stored) == 1 and stored[0]["attempt_id"] == attempt["attempt_id"]
    assert stored[0]["state"] == "succeeded"
    messages = [m for m in caplog.messages if m.startswith("source_dispatch_scan_")]
    assert [m.split()[0] for m in messages] == [
        "source_dispatch_scan_failed", "source_dispatch_scan_failed",
        "source_dispatch_scan_recovered", "source_dispatch_scan_failed",
    ]
    assert "consecutive_failures=1" in messages[0] and "seconds_since_success=unknown" in messages[0]
    assert "consecutive_failures=2" in messages[1]
    assert "consecutive_failures=1" in messages[3] and "seconds_since_success=1" in messages[3]
    assert "private connection details" not in caplog.text


@pytest.mark.parametrize("stale_scan", [False, True])
def test_expired_inline_command_is_not_rewritten(tmp_path, production_console, monkeypatch, stale_scan):
    from tests.historical_receipt_support import historical_receipt

    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    actor, reviewer = accounts(console)
    bind(console, provider)
    historical_receipt(monkeypatch, tasks=False)
    sid = receive(console, actor, reviewer, "expired-inline")
    attempt = reserve(console, actor, sid)
    before = console._processing_history_envelope(sid)
    future = datetime.fromisoformat(attempt["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr("src.vorming.source_processing_dispatch_v1.now", lambda: future)
    store = console.workflow_document_store
    if stale_scan:
        monkeypatch.setattr(store, "dispatched_snapshot_ids", lambda **kwargs: [sid])
    else:
        assert store.dispatched_snapshot_ids(clock=future) == []
    assert pending(console) == []
    assert console._processing_history_envelope(sid) == before


@pytest.mark.parametrize("operation", ["claim", "expire"])
def test_unleased_task_uses_attempt_row_only(tmp_path, production_console, monkeypatch, operation):
    from tests.test_processing_document_budget_v1 import document

    console, actor, sid, attempt, calls, *_ = document(
        tmp_path, production_console, monkeypatch, mode="semantic-source-bound-v1")
    assert attempt["dispatch"]["version"] == "source-dispatch-v1"
    aid = attempt["attempt_id"]
    def forbidden(*args, **kwargs):
        pytest.fail("dispatcher used document envelope for a task")

    with monkeypatch.context() as guard:
        guard.setattr(console, "_processing_command_envelope", forbidden)
        guard.setattr(console, "_commit_prepared_store", forbidden)
        if operation == "expire":
            future = datetime.fromisoformat(attempt["expires_at"]) + timedelta(seconds=1)
            guard.setattr("src.vorming.source_processing_dispatch_v1.now", lambda: future)
            guard.setattr("src.vorming.worker_handover_v1.now", lambda: future)
            assert pending(console) == []
        else:
            assert [(s, a["attempt_id"]) for s, a in pending(console)] == [(sid, aid)]
            from concurrent.futures import ThreadPoolExecutor
            from threading import Barrier

            ready = Barrier(2)

            def compete():
                ready.wait(timeout=10)
                return claim(console, snapshot_id=sid, attempt_id=aid, actor_id=actor)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [pool.submit(compete) for _ in range(2)]
            owned, = [result for future in results if (result := future.result()) is not None]
            assert owned["dispatch"]["token"] and "lease_expires_at" not in owned["dispatch"]
            assert claim(console, snapshot_id=sid, attempt_id=aid) is None
    stored = console._processing_history_envelope(sid)["processing_attempts"][-1]
    if operation == "expire":
        assert stored["state"] == "interrupted" and stored["error_code"] == "processing_attempt_expired"
    else:
        assert stored["dispatch"] == owned["dispatch"]
    assert calls == []


def test_dispatch_scans_only_task_storage(tmp_path, production_console, monkeypatch):
    from tests.historical_receipt_support import historical_receipt

    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    actor, reviewer = accounts(console)
    bind(console, provider)
    historical_receipt(monkeypatch, tasks=False)
    old = receive(console, actor, reviewer, 'inline')
    reserve(console, actor, old)
    current = receive(console, actor, reviewer, 'compact')
    attempt = reserve(console, actor, current)
    store = console.workflow_document_store
    assert store.dispatched_snapshot_ids(clock=now()) == [current]
    assert store.dispatched_snapshot_ids(clock=now(), limit=1, after_snapshot=current) == [current]
    assert [(sid, row['attempt_id']) for sid, row in pending(console)] == [(current, attempt['attempt_id'])]
    # A stale expiry candidate must never dispatch an inline attempt under lock.
    monkeypatch.setattr(store, 'dispatched_snapshot_ids', lambda **kwargs: [old])
    assert pending(console) == []


def test_inline_attempt_rejects_both_writers(tmp_path, production_console, monkeypatch):
    from tests.historical_receipt_support import historical_receipt

    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    actor, reviewer = accounts(console)
    bind(console, provider)
    with monkeypatch.context() as setup:
        historical_receipt(setup, tasks=False)
        sid = receive(console, actor, reviewer, 'historical')
        aid = reserve(console, actor, sid)['attempt_id']
    before = console._processing_history_envelope(sid)
    with pytest.raises(ConsoleError, match='processing_storage_compatible_writer_required'):
        console._diagnostic_writer(sid, aid)
    with pytest.raises(ConsoleError, match='processing_storage_compatible_writer_required'):
        console._record_processing_failure(sid, aid, ConsoleError('processing_old_worker'))
    assert console._processing_history_envelope(sid) == before


@pytest.mark.parametrize('operation', ['reserve', 'claim', 'execute', 'retry'])
def test_inline_attempt_rejected_before_mutation(tmp_path, production_console, monkeypatch, operation):
    from tests.historical_receipt_support import historical_receipt

    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    actor, reviewer = accounts(console)
    bind(console, provider)
    with monkeypatch.context() as setup:
        historical_receipt(setup, tasks=False)
        sid = receive(console, actor, reviewer, 'pre-cutover')
        if operation in {'claim', 'execute'}:
            attempt = reserve(console, actor, sid)
    before = console._processing_history_envelope(sid)
    with pytest.raises(ConsoleError, match='processing_storage_compatible_writer_required'):
        if operation == 'reserve':
            reserve(console, actor, sid)
        elif operation == 'claim':
            claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'])
        elif operation == 'retry':
            console.retry_pre_review(actor_id=actor, snapshot_id=sid, command_id='retry')
        else:
            console.execute_source_selection(snapshot_id=sid, attempt=attempt, actor_id=actor)
    assert console._processing_history_envelope(sid) == before


def test_missing_dispatch_cannot_fail_unclaimed_task(tmp_path, production_console, monkeypatch):
    from tests.test_worker_handover_v1 import setup_command, stored_attempts

    console, actor, sid, attempt, calls, _ = setup_command(tmp_path, production_console, monkeypatch, storage='v1')
    before = stored_attempts(console, sid)
    attempt.pop('dispatch')
    with pytest.raises(ConsoleError, match='processing_command_conflict'):
        console.execute_source_selection(snapshot_id=sid, actor_id=actor, attempt=attempt)
    assert stored_attempts(console, sid) == before
    assert not calls
