"""Active-request diagnostics: not a performance repair claim.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# Request-local diagnostics: concurrent IDs stay isolated and cancelled requests
# clear stale context. Authenticated reads preserve the object snapshot.
# Durable storage algorithms are unchanged; these are not write-conflict tests.
# release-control-evidence: slop
# release-control-evidence: metrics
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: releasebewijs
"""
import asyncio
import contextlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.request_diagnostics_v1 import (
    RequestDiagnostics, diagnostic_phase, _LOGGER, _CURRENT, MAX_PHASE_EVENTS,
)


@pytest.fixture
def events(monkeypatch):
    monkeypatch.delenv('APPLICATIONINSIGHTS_CONNECTION_STRING', raising=False)
    records=[]
    monkeypatch.setattr(_LOGGER, 'info', lambda fmt, msg: records.append(json.loads(msg)))
    return records


def test_blocked_request_is_visible_before_response_and_redacted(events):
    app=FastAPI(); entered=threading.Event(); release=threading.Event()
    @app.get('/source-selection')
    def blocked():
        with diagnostic_phase('document_list'):
            entered.set(); assert release.wait(5)
        return {'unchanged': True}
    app.add_middleware(RequestDiagnostics, heartbeat_seconds=0.01)
    with TestClient(app) as client, ThreadPoolExecutor() as pool:
        pending=pool.submit(client.get, '/source-selection?token=private-secret',
                            headers={'Authorization':'Bearer private-token'})
        try:
            assert entered.wait(2)
            limit=time.monotonic()+2
            while not any(r['event']=='request_running' for r in events) and time.monotonic()<limit:
                time.sleep(0.005)
            assert not pending.done()
            assert any(r['event']=='request_started' for r in events)
            heartbeat=next(r for r in events if r['event']=='request_running')
            assert heartbeat['phase']=='document_list'
            assert not any(r['event']=='request_finished' for r in events)
        finally:release.set()
        response=pending.result(2)
        assert response.json()=={'unchanged':True}
        assert response.headers['x-metis-request-id']==heartbeat['request_id']
    finished=next(r for r in events if r['event']=='request_finished')
    assert finished['status']==200 and finished['outcome']=='completed'
    assert finished['phases']['document_list']['calls']==1
    assert finished['unattributed_lower_bound_ms'] >= 0
    assert 'private' not in json.dumps(events)
    assert _CURRENT.get() is None


def test_concurrent_requests_have_distinct_ids_and_bounded_phase_logs(events):
    barrier=threading.Barrier(2);app=FastAPI()
    @app.get('/review')
    def review():
        barrier.wait(timeout=3)
        for _ in range(150):
            with diagnostic_phase('objects_read'):pass
        return 'ok'
    app.add_middleware(RequestDiagnostics)
    with TestClient(app) as client,ThreadPoolExecutor() as pool:
        results=list(pool.map(lambda _:client.get('/review'),range(2)))
    ids={r.headers['x-metis-request-id'] for r in results}
    assert len(ids)==2
    for rid in ids:
        rows=[r for r in events if r.get('request_id')==rid]
        assert sum(r['event']=='phase_started' for r in rows)==MAX_PHASE_EVENTS
        assert rows[-1]['phases']['objects_read']['calls']==150


def test_failures_and_telemetry_outage_do_not_change_http_behavior(events,monkeypatch):
    app=FastAPI()
    @app.get('/review')
    def review():raise ValueError('private exception payload')
    app.add_middleware(RequestDiagnostics)
    with TestClient(app,raise_server_exceptions=False) as client:
        assert client.get('/review').status_code==500
    assert events[-1]['outcome']=='exception'
    assert 'private' not in json.dumps(events)
    def broken(*args,**kwargs):raise OSError('private exporter error')
    fake=type('Broken',(),{'request':broken,'emit':broken,'shutdown':broken})()
    good=FastAPI()
    @good.get('/review')
    def ok():return {'ok':True}
    good.add_middleware(RequestDiagnostics,telemetry=fake)
    monkeypatch.setattr(_LOGGER,'info',broken)
    with TestClient(good) as client:
        assert client.get('/review').json()=={'ok':True}


def test_cancelled_request_has_final_evidence_and_cleans_context(events):
    async def run():
        entered=asyncio.Event()
        async def blocked(scope,receive,send):
            with diagnostic_phase('source_read'):
                entered.set();await asyncio.Future()
        observer=RequestDiagnostics(blocked,heartbeat_seconds=0.01)
        async def call():
            try:await observer({'type':'http','method':'GET','path':'/review'},None,None)
            finally:assert _CURRENT.get() is None
        task=asyncio.create_task(call());await entered.wait();task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    asyncio.run(run())
    assert events[-1]['outcome']=='cancelled'
    assert events[-1]['phases']['source_read']['calls']==1


def test_unrelated_routes_are_not_collected(events):
    app=FastAPI()
    @app.get('/session/status')
    def status():return {'ok':True}
    app.add_middleware(RequestDiagnostics)
    with TestClient(app) as client:
        response=client.get('/session/status')
        assert response.status_code==200 and 'x-metis-request-id' not in response.headers
    assert not any(r['event']=='request_started' for r in events)


def test_actual_authenticated_routes_report_owner_phases(review_client,events):
    console,client,sid=review_client
    observed=client  # Production already installs the diagnostics middleware.
    before=json.dumps(console.snapshot_objects(sid),sort_keys=True)
    for route,phase in [('/source-selection','document_list'),('/review','review_render')]:
        response=observed.get(route,params={'document':sid})
        assert response.status_code==200
        finished=[r for r in events if r['event']=='request_finished' and r['route']==route][-1]
        assert finished['phases'][phase]['calls']>=1
        if route == '/source-selection':
            assert finished['phases']['document_load']['calls'] >= 1
        else:
            # The direct card uses the scoped work projection without loading a full envelope.
            assert finished['phases']['review_work_items']['calls'] == 1
            assert 'document_load' not in finished['phases']
    assert before==json.dumps(console.snapshot_objects(sid),sort_keys=True)
    assert sid not in json.dumps(events)


@pytest.mark.parametrize('review_client', [None, 'raw'], indirect=True)
def test_review_document_reports_preparation_and_capture_without_mutation(review_client, events, request):
    console, client, sid = review_client
    before = json.dumps(console.snapshot_objects(sid), sort_keys=True)
    response = client.get('/review', params={'document': sid, 'task': 'inventory'})
    assert response.status_code == 200
    finished = [r for r in events if r['event'] == 'request_finished' and r['route'] == '/review'][-1]
    phases = finished['phases']
    for phase in ('review_capture', 'review_revision', 'source_prepare'):
        assert phases[phase]['calls'] >= 1
    if request.node.callspec.params['review_client'] == 'raw':
        assert phases['source_build_blocks']['calls'] >= 1
    else:
        assert phases['source_views_read_records']['calls'] >= 1
        assert 'source_build_blocks' not in phases
    tree = finished['phase_tree']
    assert tree['review_capture/source_prepare']['calls'] >= 1
    assert tree['review_capture']['inclusive_ms'] >= tree['review_capture/source_prepare']['inclusive_ms']
    assert before == json.dumps(console.snapshot_objects(sid), sort_keys=True)
    assert sid not in json.dumps(events)


from tests.test_review_render_source_reuse import review_client  # real authenticated route fixture


def test_real_azure_sdk_exports_start_before_request_finishes(events,monkeypatch):
    """Actual exporter serialization + HTTP transport to a local intake endpoint.

    Does not claim Azure resource credentials/ingestion are verified.
    """
    import gzip
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from src.request_diagnostics_v1 import AzureTelemetry
    # Some executor sandboxes expose /proc in the host PID namespace while
    # getpid() reports a virtual PID. Adapt only this irrelevant process probe;
    # leave the Azure SDK serialization, batching and HTTP transport real.
    import os
    from pathlib import Path
    import psutil
    proc_stat=Path('/proc/self/stat')
    if proc_stat.exists():
        proc_pid=int(proc_stat.read_text().split()[0])
        if proc_pid != os.getpid():
            original_process=psutil.Process
            monkeypatch.setattr(psutil,'Process',lambda pid=None: original_process(proc_pid if pid is None else pid))
    received=[];started_exported=threading.Event()
    class Intake(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            raw=self.rfile.read(int(self.headers['Content-Length']))
            if self.headers.get('Content-Encoding')=='gzip':raw=gzip.decompress(raw)
            data=json.loads(raw)
            received.extend(data if isinstance(data,list) else [data])
            if 'request_started' in raw.decode():started_exported.set()
            response=json.dumps({'itemsReceived':len(data),'itemsAccepted':len(data),'errors':[]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(response)));self.end_headers();self.wfile.write(response)
    server=ThreadingHTTPServer(('127.0.0.1',0),Intake)
    listener=threading.Thread(target=server.serve_forever,daemon=True);listener.start()
    telemetry=AzureTelemetry('InstrumentationKey=00000000-0000-0000-0000-000000000001;'
        f'IngestionEndpoint=http://127.0.0.1:{server.server_port}',{'version':'test-build','instance':'test-instance'})
    entered=threading.Event();release=threading.Event();app=FastAPI()
    @app.get('/source-selection')
    def blocked():
        with diagnostic_phase('source_read'):
            entered.set();assert release.wait(8)
        return {'ok':True}
    app.add_middleware(RequestDiagnostics,telemetry=telemetry,heartbeat_seconds=0.05)
    try:
        with TestClient(app) as client,ThreadPoolExecutor() as pool:
            pending=pool.submit(client.get,'/source-selection?secret=never-export',
                                headers={'Cookie':'secret-cookie'})
            try:
                assert entered.wait(2)
                assert started_exported.wait(5), 'SDK failed to export while HTTP request was unfinished'
                assert not pending.done()
            finally:release.set()
            assert pending.result(2).status_code==200
        serialized=json.dumps(received)
        assert 'request_running' in serialized and 'request_finished' in serialized
        assert 'never-export' not in serialized and 'secret-cookie' not in serialized
        requests=[r for r in received if r['data']['baseType']=='RequestData']
        assert requests, 'No completed request trace exported'
        request=requests[0]
        assert request['data']['baseData']['responseCode']=='200'
        assert request['tags']['ai.application.ver']=='test-build'
        operation=request['tags']['ai.operation.id']
        logs=[r for r in received if r['data']['baseType']=='MessageData']
        assert any(r['tags'].get('ai.operation.id')==operation and
                   'request_started' in r['data']['baseData']['message'] for r in logs)
    finally:
        server.shutdown();server.server_close();listener.join(2)


def test_pre_response_attempt_correlation_and_distinct_send_boundaries(events):
    async def run():
        app_entered = asyncio.Event()
        release = asyncio.Event()
        async def app(scope, receive, send):
            app_entered.set()
            await release.wait()
            await send({'type':'http.response.start', 'status':200, 'headers':[]})
            await send({'type':'http.response.body', 'body':b'ok'})
        async def send(message):
            pass
        scope = {'type':'http', 'method':'GET', 'path':'/source-selection',
                 'headers':[(b'x-metis-attempt-id', b'a'*32)]}
        task = asyncio.create_task(RequestDiagnostics(app)(scope, None, send))
        await app_entered.wait()
        try:
            started = next(row for row in events if row['event'] == 'request_started')
            assert started['attempt_id'] == 'a'*32
            assert started['timestamp'].endswith('Z')
        finally:
            release.set()
            await task
    asyncio.run(run())
    names = [row['event'] for row in events]
    assert names.index('response_started') < names.index('response_completed') < names.index('request_finished')


def test_untrusted_attempt_header_is_not_arbitrary_log_input(events):
    app = FastAPI()
    @app.get('/login')
    def login(): return 'unchanged'
    app.add_middleware(RequestDiagnostics)
    with TestClient(app) as client:
        response = client.get('/login', headers={'x-metis-attempt-id':'private-secret'})
        assert response.status_code == 200
        assert 'x-metis-request-id' in response.headers
    assert 'private-secret' not in json.dumps(events)
    assert all(row.get('attempt_id') is None for row in events)


def test_failed_response_transport_does_not_claim_completed_body(events):
    async def app(scope, receive, send):
        await send({'type':'http.response.start','status':200,'headers':[]})
        await send({'type':'http.response.body','body':b'body'})
    async def broken_send(message):
        if message['type'] == 'http.response.body':
            raise OSError('private transport failure')
    with pytest.raises(OSError):
        asyncio.run(RequestDiagnostics(app)({'type':'http','method':'GET','path':'/review'}, None, broken_send))
    names = [r['event'] for r in events]
    assert 'response_started' in names and 'response_completed' not in names
    assert events[-1]['outcome'] == 'exception'
    assert 'private' not in json.dumps(events)


# --- database JSON bytes attributed to the reading phase -----------------------

ONE_MB_JSON = '"private-value-' + 'a' * (1_000_000 - len('"private-value-') - 1) + '"'


class _JsonReads:
    """Real psycopg JSON loads through the console's measured connection."""

    def __init__(self, dsn):
        self.dsn = dsn

    def connect(self):
        import psycopg
        from src.console_performance_v1 import connect_postgres
        return connect_postgres(psycopg, self.dsn)

    @staticmethod
    def read(connection, text):
        # The column alias is a marker that MAG NIET reach telemetry.
        return connection.execute('SELECT %s::jsonb AS private_column', (text,)).fetchone()[0]


def _measured_app():
    from src.console_performance_v1 import install_console_performance
    app = FastAPI()
    install_console_performance(app)
    return app


def _finished_for(events, route):
    return [r for r in events if r['event'] == 'request_finished' and r['route'] == route][-1]


def test_json_bytes_are_attributed_to_the_reading_phase(events, postgres_template):
    db = _JsonReads(postgres_template[0])
    assert len(ONE_MB_JSON.encode()) == 1_000_000
    app = _measured_app()

    @app.get('/review')
    def review():
        with db.connect() as connection:
            with diagnostic_phase('review_render'):
                with diagnostic_phase('source_views_read_records'):
                    value = db.read(connection, ONE_MB_JSON)
            with diagnostic_phase('document_load'):
                db.read(connection, '{"k": 1}')
            db.read(connection, '[1, 2]')  # outside every phase
        return {'length': len(value)}

    with TestClient(app) as client:
        assert client.get('/review').json() == {'length': 999_998}
    finished = _finished_for(events, '/review')
    by_phase = finished['db_json_bytes_by_phase']
    assert by_phase == {'review_render/source_views_read_records': 1_000_000,
                        'document_load': len('{"k": 1}'), '_none': len('[1, 2]')}
    assert sum(by_phase.values()) == finished['db']['db_json_bytes']
    # Every phase key names a node of the request's own phase tree.
    assert set(by_phase) - {'_none'} <= set(finished['phase_tree'])
    assert 'db_json_bytes_by_phase_truncated' not in finished
    serialized = json.dumps(events)
    assert 'private' not in serialized and 'SELECT' not in serialized


def test_request_without_json_reads_has_an_empty_map(events, postgres_template):
    db = _JsonReads(postgres_template[0])
    app = _measured_app()

    @app.get('/tree')
    def tree():
        with db.connect() as connection, diagnostic_phase('document_list'):
            connection.execute('SELECT 1').fetchone()
        return 'ok'

    with TestClient(app) as client:
        assert client.get('/tree').status_code == 200
    finished = _finished_for(events, '/tree')
    assert finished['db_json_bytes_by_phase'] == {}
    assert finished['db']['db_json_bytes'] == 0


def test_json_byte_map_is_bounded_like_the_phase_tree(events, postgres_template):
    from src.request_diagnostics_v1 import MAX_TREE_NODES, PHASES
    db = _JsonReads(postgres_template[0])
    app = _measured_app()
    names = sorted(PHASES - {'db_connect', 'db_execute', 'db_fetch'})
    pairs = [(outer, inner) for outer in names[:9] for inner in names[9:18]]
    assert len(pairs) > MAX_TREE_NODES

    @app.get('/review')
    def review():
        with db.connect() as connection:
            db.read(connection, '22')  # outside every phase
            for outer, inner in pairs:
                with diagnostic_phase(outer), diagnostic_phase(inner):
                    db.read(connection, '1')
        return 'ok'

    with TestClient(app) as client:
        assert client.get('/review').status_code == 200
    finished = _finished_for(events, '/review')
    by_phase = finished['db_json_bytes_by_phase']
    # Both reserved buckets fit inside the bound; overflow is explicit, never dropped.
    assert len(by_phase) == MAX_TREE_NODES
    assert by_phase['_none'] == 2
    assert by_phase['_overflow'] == len(pairs) - (MAX_TREE_NODES - 2)
    assert finished['db_json_bytes_by_phase_truncated'] is True
    assert finished['phase_tree_truncated'] is True
    assert sum(by_phase.values()) == finished['db']['db_json_bytes'] == len(pairs) + 2


def test_json_byte_map_survives_a_failing_request_and_the_hub(events, postgres_template):
    from src.telemetry.hub import _clean
    db = _JsonReads(postgres_template[0])
    app = _measured_app()

    @app.get('/review')
    def review():
        with db.connect() as connection:
            db.read(connection, '[1, 2]')  # outside every phase: the reserved bucket
            with diagnostic_phase('document_load'):
                db.read(connection, '{"k": 1}')
                raise ValueError('private failure')

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get('/review').status_code == 500
    finished = _finished_for(events, '/review')
    assert finished['outcome'] == 'exception' and finished['error']['type'] == 'ValueError'
    assert finished['db_json_bytes_by_phase'] == {'document_load': len('{"k": 1}'), '_none': len('[1, 2]')}
    # The hub keeps every key, reserved buckets included, so the stored map still sums to the total.
    assert _clean(finished)['db_json_bytes_by_phase'] == finished['db_json_bytes_by_phase']
    assert sum(_clean(finished)['db_json_bytes_by_phase'].values()) == finished['db']['db_json_bytes']
    assert 'private' not in json.dumps(events)


def test_json_byte_keys_longer_than_the_hub_allows_go_to_overflow(events, postgres_template):
    from contextlib import ExitStack
    from src.request_diagnostics_v1 import PHASES
    from src.telemetry.hub import _KEY, _clean
    db = _JsonReads(postgres_template[0])
    app = _measured_app()
    names = sorted(PHASES - {'db_connect', 'db_execute', 'db_fetch'}, key=len, reverse=True)[:8]
    assert len('/'.join(names)) > 121

    @app.get('/review')
    def review():
        with db.connect() as connection, ExitStack() as stack:
            for name in names:
                stack.enter_context(diagnostic_phase(name))
            db.read(connection, '{"k": 1}')
        return 'ok'

    with TestClient(app) as client:
        assert client.get('/review').status_code == 200
    finished = _finished_for(events, '/review')
    by_phase = finished['db_json_bytes_by_phase']
    assert all(_KEY.fullmatch(key) for key in by_phase)
    assert by_phase == {'_overflow': len('{"k": 1}')}
    assert finished['db_json_bytes_by_phase_truncated'] is True
    cleaned = _clean(finished)['db_json_bytes_by_phase']
    assert sum(cleaned.values()) == finished['db']['db_json_bytes']
