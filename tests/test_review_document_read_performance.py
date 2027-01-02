"""Real HTTP regression for the document path left expensive after passage reads.

# release-control-evidence: scope/belofte toegang kwaliteit metrics releasebewijs
"""
from collections import Counter
from copy import deepcopy
import re

import pytest

from tests.test_review_render_source_reuse import review_client  # noqa: F401


@pytest.mark.parametrize('task', ['contextual', 'second_review', 'batch', 'inventory'])
def test_document_tasks_use_compact_inputs_and_prepared_source(review_client, monkeypatch, task):
    import src.vorming.source_block_reads_v1 as source_block_reads

    console, client, sid = review_client
    before = deepcopy(console.snapshot_objects(sid))
    envelope_before = deepcopy(console._envelope(sid))
    counts = Counter()
    equality = source_block_reads._SourceNumber.__eq__

    def compare(self, other):
        counts['source_comparisons'] += 1
        return equality(self, other)

    monkeypatch.setattr(source_block_reads._SourceNumber, '__eq__', compare)
    real_status = console.processing_status
    real_envelope = console.workflow_document_store.get_envelope
    real_objects = console.workflow_document_store.list_document_objects

    def status(*args, **kwargs):
        counts['deep_status'] += 1
        return real_status(*args, **kwargs)

    def envelope(*args, **kwargs):
        counts['full_envelope'] += 1
        return real_envelope(*args, **kwargs)

    def objects(*args, **kwargs):
        counts['objectset'] += 1
        return real_objects(*args, **kwargs)

    monkeypatch.setattr(console, 'processing_status', status)
    monkeypatch.setattr(console.workflow_document_store, 'get_envelope', envelope)
    monkeypatch.setattr(console.workflow_document_store, 'list_document_objects', objects)
    response = client.get('/review', params={'document': sid, 'task': task})
    assert response.status_code == 200
    assert not counts['source_comparisons'], counts
    assert not counts['deep_status'], counts
    assert not counts['full_envelope'], counts
    assert counts['objectset'] == (1 if task == 'inventory' else 0), counts
    assert console.snapshot_objects(sid) == before
    assert console._envelope(sid) == envelope_before


@pytest.mark.parametrize('review_client', ['large'], indirect=True)
@pytest.mark.parametrize('task', ['contextual', 'inventory'])
def test_document_queue_pages_preserve_every_candidate(review_client, task):
    console, client, sid = review_client
    before = deepcopy(console.snapshot_objects(sid))
    candidates = {o['object_id'] for o in before
                  if (o.get('metadata') or {}).get('semantic_passage', {}).get('spans')}
    seen = set()
    for page in (1, 2, 3):
        response = client.get('/review', params={'document': sid, 'task': task, 'queue_page': page})
        assert response.status_code == 200
        ids = set(re.findall(r'object=([^&"#]+)', response.text)) & candidates
        assert ids and len(ids) <= 25
        assert not seen & ids
        seen.update(ids)
        assert f'pagina {page} van 3' in response.text
    assert seen == candidates
    assert console.snapshot_objects(sid) == before


def test_complete_document_does_not_transfer_processing_archives(review_client, monkeypatch):
    import src.console_performance_v1 as performance

    console, client, sid = review_client
    sizes = []
    monkeypatch.setattr(performance._LOGGER, 'info', lambda _format, *args: sizes.append(args[-1]))
    params = {'document': sid, 'task': 'contextual'}
    assert client.get('/review', params=params).status_code == 200
    baseline = sizes[-1]
    store = console.workflow_document_store
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    with store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        attempt = FormationTaskStore.attempts(con, sid, include_versions=True)[-1]
        attempt['diagnostic']['large_fixture'] = [
            {'index': i, 'text': 'synthetic archived processing evidence' * 8} for i in range(10000)]
        FormationTaskStore.save_attempts(con, sid, [attempt])
    before = store.processing_history_input(sid)
    assert len(before['processing_attempts'][-1]['diagnostic']['large_fixture']) == 10000
    response = client.get('/review', params=params)
    assert response.status_code == 200
    assert sizes[-1] <= baseline + 1024, 'GET transferred an unused multi-megabyte attempt archive'
    assert store.processing_history_input(sid) == before


@pytest.mark.parametrize('review_client', ['batch-large'], indirect=True)
def test_batch_pages_keep_every_candidate_and_the_existing_form_pin(review_client):
    console, client, sid = review_client
    candidates = {o['object_id'] for o in console.snapshot_objects(sid)
                  if (o.get('metadata') or {}).get('semantic_passage', {}).get('spans')}
    before = console.objects_revision(sid)
    seen = set()
    for page in (1, 2, 3):
        response = client.get('/review', params={'document': sid, 'task': 'batch', 'queue_page': page})
        assert response.status_code == 200
        ids = set(re.findall(r'name="object_ids" value="([^"]+)"', response.text))
        assert ids and len(ids) <= 25
        assert not seen & ids
        seen.update(ids)
        assert f'pagina {page} van 3' in response.text
        from src.review.review_passage_read_v1 import resolve_review_revision
        pin = re.search(r'name="snapshot_revision" value="([^"]+)"', response.text)[1]
        assert pin.startswith('review-generation-v1:')
        assert resolve_review_revision(console, sid, pin) == before
    assert seen == candidates
    for task in ('contextual', 'second_review'):
        response = client.get('/review', params={'document': sid, 'task': task, 'queue_page': 3})
        assert response.status_code == 200
        assert set(re.findall(r'name="object_ids" value="([^"]+)"', response.text)) == ids
        assert re.search(r'name="snapshot_revision" value="([^"]+)"', response.text)[1] == pin


@pytest.mark.parametrize('review_client', ['batch-large'], indirect=True)
@pytest.mark.parametrize('completed', [False, True])
def test_stale_second_batch_keeps_retry_selection_visible(review_client, completed):
    console, client, sid = review_client
    page = client.get('/review', params={'document': sid, 'task': 'batch', 'queue_page': 2})
    ids = re.findall(r'name="object_ids" value="([^"]+)"', page.text)
    pin = re.search(r'name="snapshot_revision" value="([^"]+)"', page.text)[1]
    assert len(ids) == 20
    if completed:
        from tests.ko_review_fixture_support import affirmative_assessment
        reviewer = console.session_account(client.cookies.get('console_session'))
        console.batch_review_normal_risk(actor_id=reviewer['account_id'], snapshot_id=sid,
            object_ids=ids[:1], expected_revision=console.objects_revision(sid),
            assessment=affirmative_assessment(), evidence_not_applicable=True)
    else:
        changed = deepcopy(console._load_objects(sid))
        changed[0]['concurrent_read_test_marker'] = 'another commit'
        console._save_objects(sid, changed)
    before = deepcopy(console.snapshot_objects(sid))
    events = console.workflow_review_store.read_events()
    response = client.post('/review/normal-risk/batch-confirm', data={
        'snapshot_id': sid, 'object_ids': ids, 'snapshot_revision': pin}, follow_redirects=False)
    assert response.status_code == 409
    checked = set(re.findall(r'name="object_ids" value="([^"]+)" checked', response.text))
    assert checked == set(ids[1:] if completed else ids)
    assert ('data-partial-batch-conflict' in response.text) == completed
    if completed:
        assert '1 geselecteerde passage is al opgeslagen.' in response.text
    assert 'pagina 2 van 3' in response.text
    assert console.snapshot_objects(sid) == before
    assert console.workflow_review_store.read_events() == events


@pytest.mark.parametrize('review_client', ['large'], indirect=True)
def test_queue_navigation_keeps_document_return_filters(review_client):
    from html import unescape
    from urllib.parse import parse_qs, urlsplit
    _console, client, sid = review_client
    page = client.get('/review', params={'document': sid, 'task': 'contextual',
        'q': 'zorg & huid', 'page': 2, 'theme': 'huid'})
    assert page.status_code == 200
    next_link = re.search(r'href="([^"]+)">Volgende</a>', page.text)[1]
    query = parse_qs(urlsplit(unescape(next_link)).query)
    assert query['q'] == ['zorg & huid'] and query['page'] == ['2'] and query['theme'] == ['huid']
    next_page = client.get(unescape(next_link))
    assert next_page.status_code == 200
    back = re.search(r'href="([^"]+)">Terug naar documenten</a>', next_page.text)[1]
    query = parse_qs(urlsplit(unescape(back)).query)
    assert query['q'] == ['zorg & huid'] and query['page'] == ['2'] and query['theme'] == ['huid']


@pytest.mark.parametrize('task', ['contextual', 'inventory', 'batch'])
def test_open_document_keeps_full_formation_warning(tmp_path, production_console, monkeypatch, task):
    import src.vorming.source_block_reads_v1 as source_block_reads
    from fastapi.testclient import TestClient
    from tests.test_review_formation_problems import received, execute
    from tests.test_availability_repair import login

    console, sid, author, _reviewer, _calls, _mode, _provider = received(
        tmp_path, production_console, monkeypatch)
    execute(console, sid, author, 'read-cost-partial')
    before = deepcopy(console.snapshot_objects(sid)), deepcopy(console._envelope(sid))
    assert console.processing_status(sid)['formation_incomplete']
    calls, comparisons = [], []
    original = console.processing_status
    equality = source_block_reads._SourceNumber.__eq__

    def status(*args, **kwargs):
        from src.vorming.prepared_source_views_v1 import SourceFragments
        assert isinstance(kwargs.get('formation_fragments'), SourceFragments)
        calls.append(1)
        return original(*args, **kwargs)

    def compare(self, other):
        comparisons.append(1)
        return equality(self, other)

    monkeypatch.setattr(console, 'processing_status', status)
    monkeypatch.setattr(source_block_reads._SourceNumber, '__eq__', compare)
    with TestClient(console._metis_test_application) as client:
        login(client, 'reviewer')
        page = client.get('/review', params={'document': sid, 'task': task})
    assert page.status_code == 200
    assert 'data-formation-incomplete' in page.text and f'href="/tree?document={sid}">Bekijk bewijs en downloads' in page.text
    assert calls == [1] and not comparisons
    assert (console.snapshot_objects(sid), console._envelope(sid)) == before


def test_document_capture_keeps_objectset_pin_when_a_writer_commits(review_client, monkeypatch):
    from src.review.review_passage_read_v1 import read_review_document
    from src.workflows.workflow_document_concurrency_v1 import PostgresConcurrentWorkflowDocumentStore

    console, _client, sid = review_client
    store = console.workflow_document_store
    other = PostgresConcurrentWorkflowDocumentStore(store.config)
    old = deepcopy(store.list_document_objects(sid))
    envelope = other.get_envelope(sid)
    changed = deepcopy(old)
    changed[-1]['read_race_marker'] = 'new-committed-state'
    old_pin = store.revision_for_rows(old)
    original = store.review_document_input
    captured = []

    def capture(snapshot_id):
        result = original(snapshot_id)
        if not captured:
            captured.append(1)
            other.write_bundle(envelope=envelope, objects=changed, expected_revision=old_pin)
        return result

    monkeypatch.setattr(store, 'review_document_input', capture)
    actor = {'account_id': envelope['named_reviewers'][0], 'roles': ['reviewer']}
    with console.document_read_operation():
        inputs = read_review_document(console, actor, sid)
    assert inputs.revision == old_pin
    assert all(o.get('read_race_marker') is None for o in inputs.objects)
    assert store.revision_for_rows(other.list_document_objects(sid)) != inputs.revision
    with console.document_read_operation():
        fresh = read_review_document(console, actor, sid)
    assert any(o.get('read_race_marker') == 'new-committed-state' for o in fresh.objects)


def test_complete_source_validates_shared_block_maps_once(review_client, monkeypatch):
    from src.vorming import prepared_source_views_v1 as prepared_views

    console, _client, sid = review_client
    original = prepared_views.source_block_id
    verified = []

    def observe(source, text):
        result = original(source, text)
        verified.append(result)
        return result

    monkeypatch.setattr(prepared_views, 'source_block_id', observe)
    fragments = console.review_source_fragments(sid)
    assert fragments.root.complete
    views = fragments.root.payload['views']
    unique = {id(view['blocks']): view['blocks'] for view in views.values()}
    assert len(unique) < len(views)
    assert Counter(verified) == Counter(block['block_id'] for blocks in unique.values() for block, _ in blocks)
    for name in views:
        carrier = fragments.root.carriers[name]
        assert list(carrier.block_index) == [block['block_id'] for block, _ in carrier.blocks]
