"""Inzicht: one room for system, quality, documents and checks; existing owners reused.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: metrics teller noemer score-must-drop
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from fastapi.testclient import TestClient

from src.settings.quality_metrics_app_v1 import capture
from src.settings.quality_metrics_v1 import build_report
from src.request_diagnostics_v1 import doc_ref
from tests.test_d5_4_review_interaction_evidence import PASSWORD, _system


def _login(console, username, *, production_app):
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': username, 'password': PASSWORD}, follow_redirects=False).status_code == 303
    return client


def test_inzicht_requires_login_and_has_four_tabs(tmp_path, *, production_app, production_console):
    console, users, _sid, _oid = _system(tmp_path, production_console=production_console)
    anonymous = TestClient(production_app(console), base_url='https://testserver')
    for path in ('/inzicht', '/inzicht/api/quality', '/inzicht/api/documents', '/telemetry/api/summary'):
        assert anonymous.get(path).status_code == 401
    client = _login(console, users['researcher']['username'], production_app=production_app)
    page = client.get('/inzicht?tab=kwaliteit')
    assert page.status_code == 200 and 'data-initial-tab="kwaliteit"' in page.text
    for key in ('systeem', 'kwaliteit', 'documenten', 'controles'):
        assert f'href="/inzicht?tab={key}"' in page.text and f'data-panel="{key}"' in page.text
    assert 'aria-selected="true" aria-current="page">Kwaliteit &amp; werkproces' in page.text
    assert 'data-initial-tab="systeem"' in client.get('/inzicht?tab=onbekend').text

    system_panel, rest = page.text.split('data-panel="systeem"', 1)[1].split('data-panel="kwaliteit"', 1)
    quality_panel = rest.split('data-panel="documenten"', 1)[0]
    for panel, card_ids in (
        (system_panel, ('tm-p95', 'chart-latency', 'tm-volume', 'chart-volume')),
        (quality_panel, ('q-flow', 'q-documents', 'q-download', 'q-analysis', 'q-sources')),
    ):
        for card_id in card_ids:
            assert f'id="{card_id}"' in panel
            assert page.text.count(f'id="{card_id}"') == 1
    assert 'Hoeveel passages staan open?' not in quality_panel
    assert 'Van uitspraak tot publicatie' in quality_panel


def test_quality_api_is_the_same_measurement_as_the_table_page(tmp_path, *, production_app, production_console):
    console, users, sid, _oid = _system(tmp_path, production_console=production_console)
    client = _login(console, users['researcher']['username'], production_app=production_app)
    data = client.get('/inzicht/api/quality?analysis=review').json()
    expected = build_report(capture(console, users['researcher'])['documents'], as_of=data['as_of'])
    assert data['cohort_size'] == expected['cohort_size'] == 1
    assert 'open_passages' not in data
    frozen_new = client.get('/inzicht/api/quality',params={'report':data['calculation_id']}).json()
    assert 'open_passages' not in frozen_new and 'open' not in frozen_new['definitions']
    assert 'Open passages' not in client.get('/inzicht',params={'tab':'kwaliteit','view':'table','report':data['calculation_id']}).text
    old_input = capture(console, users['researcher'])
    old_report = production_app(console).state.quality_store.calculate(owner=users['researcher']['account_id'],
        inputs=old_input, build=lambda i: build_report(i['documents'], as_of=i['observed_at']))
    archived = client.get('/inzicht/api/quality', params={'report':old_report['calculation_id']}).json()
    assert archived['definition_version'] != data['definition_version'] and archived['open_passages'] == expected['open_passages']
    assert data['routes'] == expected['routes']
    assert data['documents'][0]['snapshot_id'] == sid and data['documents'][0]['doc_ref'] == doc_ref(sid)
    assert data['trend'] and data['trend'][-1]['calculation_id'] == data['calculation_id']
    table = client.get('/inzicht?tab=kwaliteit&view=table')
    assert 'href="/inzicht?tab=kwaliteit"' in table.text and 'aria-current="page">Kwaliteit' in table.text
    assert client.get('/inzicht/api/quality?from=invalid').status_code == 400


def test_documents_api_only_shows_authorized_documents_with_diagnostics(tmp_path, *, production_app, production_console):
    console, users, sid, _oid = _system(tmp_path, production_console=production_console)
    rows = _login(console, users['researcher']['username'], production_app=production_app).get('/inzicht/api/documents').json()['documents']
    assert [row['snapshot_id'] for row in rows] == [sid]
    row = rows[0]
    assert row['doc_ref'] == doc_ref(sid) and row['blocked'] is not None
    assert set(row['telemetry']) == {'requests', 'errors'}
    outsider = console.create_account(username='outsider.inzicht', password=PASSWORD, roles=('reviewer',))
    assert _login(console, outsider['username'], production_app=production_app).get('/inzicht/api/documents').json()['documents'] == []


def test_settings_hub_channels_inzicht_beheer_and_uitleg(tmp_path, *, production_app, production_console):
    console, users, _sid, _oid = _system(tmp_path, production_console=production_console)
    client = _login(console, users['researcher']['username'], production_app=production_app)
    settings = client.get('/settings').text
    for heading in ('<h2>Inzicht</h2>', '<h2>Beheer</h2>', '<h2>Uitleg</h2>'):
        assert heading in settings
    for key in ('systeem', 'kwaliteit', 'documenten', 'controles'):
        assert f'href="/inzicht?tab={key}"' in settings
    assert 'href="/settings/quality"' not in settings and 'href="/telemetry"' not in settings
    technical = client.get('/settings/llm').text
    assert 'href="/settings/llm"' in settings
    for removed in ('href="/inzicht', 'href="/inzicht?tab=kwaliteit&view=table', 'href="/inzicht/document', 'Verwerkingsproblemen herstellen'):
        assert removed not in technical


def test_quality_projection_keeps_teller_noemer_and_shows_a_score_drop():
    """metrics: the chart projection passes the measured teller (direct) and noemer
    (first decisions) unchanged, and a later lower score MUST show as a drop."""
    from src.settings.insight_v1 import quality_projection

    def report(as_of, direct, first):
        rate = direct / first if first else None
        return {"as_of": as_of, "definition_version": "v", "filters": {}, "cohort_size": 1, "open_passages": 3,
                "oldest_unfinished_source_days": 1.0, "publication_duration_seconds": {"samples": 0, "median": None, "p90": None},
                "burden": {"review_interactions": 1, "object_decisions": 1},
                "routes": {"semantic": {"direct": direct, "first_decisions": first, "known_comparisons": first,
                                        "direct_rate": rate, "changed_fields": {"text": 1}}},
                "documents": [], "processing_runs": {}, "definitions": {}, "limitations": [],
                "readiness_duration": {"reason": "r"}, "clinical_errors": {"reason": "c"}}
    earlier = {"calculation_id": "a", "report": report("2026-10-16T08:00:00Z", 4, 5)}
    later = {"calculation_id": "b", "completed_at": "2026-10-17T08:01:00Z", "report": report("2026-10-17T08:00:00Z", 4, 8)}
    data = quality_projection({"record": later, "report": later["report"], "history": [later, earlier]})
    semantic = data["routes"]["semantic"]
    assert (semantic["direct"], semantic["first_decisions"]) == (4, 8)
    rates = [point["direct_rate"]["semantic"] for point in data["trend"]]
    assert rates == [0.8, 0.5] and rates[-1] < rates[0], "score-must-drop: the drop MUST stay visible"


def test_documents_are_paged_and_searched_over_the_whole_authorized_list():
    from src.settings.insight_v1 import _documents_page as documents_page

    class Inputs:
        state = None
        metadata_partial = False

        @property
        def documents(self):
            return self.list_envelopes()

        def select(self, ids):
            pass

        def status_and_diagnostics(self, envelope):
            return self.processing_status(envelope["snapshot_id"]), {"blocked_candidate_count": 0, "by_reason_code": {}}
        def list_envelopes(self):
            return [{'snapshot_id': f'snap-{i:016x}-0000000{i}', 'title': f'Richtlijn {i}'} for i in range(5)]

        def processing_status(self, *_args, **_kwargs):
            return {'state': 'ready'}

        def snapshot_objects(self, _sid):
            return []

    account = {'account_id': 'a', 'roles': ['researcher']}
    first = documents_page(Inputs(), account, offset=0, limit=2)
    assert first['total'] == 5 and [d['title'] for d in first['documents']] == ['Richtlijn 0', 'Richtlijn 1']
    last = documents_page(Inputs(), account, offset=4, limit=2)
    assert [d['title'] for d in last['documents']] == ['Richtlijn 4']
    found = documents_page(Inputs(), account, query='richtlijn 4', limit=2)
    assert found['total'] == 1 and found['documents'][0]['title'] == 'Richtlijn 4'
    Inputs.processing_status = lambda self, sid, **_kwargs: {'state': 'failed', 'retry_allowed': sid.endswith('4')}
    retry = documents_page(Inputs(), account, state_filter='retry', limit=2)
    assert [d['title'] for d in retry['documents']] == ['Richtlijn 4']
    assert retry['total'] is None and retry['next_offset'] is None


def test_quality_batches_assigned_documents_with_identical_inputs(tmp_path, production_console, monkeypatch):
    import psycopg
    from tests.test_console_read_architecture import _received

    console, users, sid, _ = _system(tmp_path, production_console=production_console)
    second = _received(console, users, 'Tweede bron')
    expected = {}
    for key in (sid, second):
        expected[key] = (console._receipt(console._envelope(key)), console.snapshot_objects(key),
                         console.object_review_bindings(key))
    queries = []
    execute = psycopg.Cursor.execute

    def counted(cursor, statement, *args, **kwargs):
        queries.append(' '.join(str(statement).lower().split()))
        return execute(cursor, statement, *args, **kwargs)

    monkeypatch.setattr(psycopg.Cursor, 'execute', counted)
    documents = capture(console, users['reviewer_a'])['documents']
    assert {doc['envelope']['snapshot_id']: (doc['envelope'], doc['objects'], doc['bindings'])
            for doc in documents} == expected
    assert sum('from workflow.document_objects' in sql and 'payload' in sql for sql in queries) == 1


def test_quality_refresh_and_history_follow_assignment(tmp_path, production_app, production_console):
    console, users, sid, _ = _system(tmp_path, production_console=production_console)
    client = _login(console, users['reviewer_a']['username'], production_app=production_app)
    url = '/inzicht/api/quality?analysis=review'
    first = client.get(url).json()
    historical = '/inzicht/api/quality?report=' + first['calculation_id']
    assert client.get(url).json()['calculated_at'] == first['calculated_at']
    table = client.get('/inzicht?tab=kwaliteit&view=table&analysis=review').text
    assert 'Verversen' in table and first['calculated_at'] in table

    store = console.workflow_document_store
    env = store.get_envelope(sid)
    env['title'] = 'Gewijzigde titel'
    store.write_bundle(envelope=env)
    fresh = client.get(url).json()
    assert fresh['documents'][0]['title'] == 'Gewijzigde titel'
    assert first['calculation_id'] != fresh['calculation_id']
    old = client.get(historical).json()['documents']
    assert [row['title'] for row in old] == [row['title'] for row in first['documents']]

    env['named_reviewers'] = [users['reviewer_b']['account_id']]
    store.write_bundle(envelope=env)
    assert client.get(url).json()['documents'] == []
    assert client.get(historical).status_code == 404
