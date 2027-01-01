"""Public editor reads use the prepared source, the current user, and the exact passage.

# release-control-evidence: scope/belofte
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: kwaliteit
# release-control-evidence: releasebewijs
"""
from tests.document_admission_support import admit_test_document
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_v1 as annotations
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command, source


def forbid_extraction_reads(monkeypatch, fail):
    from src.vorming import human_annotation_records_v1 as records

    read = records.read_set

    def header_only(console, snapshot_id):
        if not isinstance(console, records.EditorHeader):
            fail()
        return read(console, snapshot_id)

    monkeypatch.setattr(annotations, '_read_set', fail)
    monkeypatch.setattr(records, 'read_set', header_only)


def test_prepared_window_keeps_exact_anchors_after_restart_without_extraction(production_console, tmp_path, monkeypatch):
    console, actor, _, sid, full, _ = source(production_console, tmp_path)
    request = command(full, ranges=[anchor(full, 'Controleer'), anchor(full, 'Alleen bij', role='condition')])
    annotations.save(console, actor_id=actor, **request)
    resumed = restart_production(console)
    from src.vorming import annotation_editor_read_v1 as reader

    def unexpected_full_read(*args, **kwargs):
        pytest.fail('prepared editor fetched complete extraction or object history')
    forbid_extraction_reads(monkeypatch, unexpected_full_read)
    monkeypatch.setattr(resumed.workflow_document_store, 'list_document_objects', unexpected_full_read)
    monkeypatch.setattr(resumed, '_extract', unexpected_full_read)
    result = reader.overview(resumed, actor_id=actor, snapshot_id=sid, annotation_id=request['annotation_id'])
    restored = result['entries'][0]
    assert [r['quote'] for r in restored['ranges']] == [r['quote'] for r in request['selection']['ranges']]
    by_id = {b['block_id']: b for b in full['blocks']}
    assert all(by_id[b['block_id']] == b for b in result['blocks'] + result['anchor_blocks'])
    assert {m['block_id'] for m in result['marks']} >= {a['block_id'] for a in restored['ranges']}
    listing = reader.cards(resumed, actor_id=actor, snapshot_id=sid)
    assert listing['total'] == 1
    assert listing['entries'][0]['excerpt'].startswith('Controleer')
    assert result['objects_revision'] == reader.basis(resumed, actor_id=actor, snapshot_id=sid)['objects_revision']
    assert reader.search(resumed, actor_id=actor, snapshot_id=sid, query='GELIJKE')['matches']
    with pytest.raises(ConsoleError):
        reader.window(resumed, actor_id=actor, snapshot_id=sid, extraction_hash='other')
    outsider = resumed.create_account(username='no-access', password='fixture-only', roles=('reviewer',))
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        reader.window(resumed, actor_id=outsider['account_id'], snapshot_id=sid)


def test_late_window_is_bounded_even_when_source_has_one_long_section(production_console, tmp_path):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='window', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='lezer', password='fixture-only', roles=('reviewer',))['account_id']
    paragraphs = ''.join(f'<p>Genummerde alinea {n}, met eigen bronpositie.</p>' for n in range(110))
    sid = console.receive_source(actor_id=actor,filename='lang.html',content_type='text/html',
        data=f'<html><body><h1>Hoofdstuk</h1>{paragraphs}</body></html>'.encode(),
        ingest_kind='new',title='Lange bron',version='1.0',date='2026-11-08',live_url='',
        class_='richtlijn',family='test',named_reviewers=[reviewer])['snapshot_id']
    full = annotations.prepare(console, actor_id=actor,snapshot_id=sid,expected_revision=console.objects_revision(sid))
    from src.vorming import annotation_editor_read_v1 as reader
    target = next(b for b in full['blocks'] if 'alinea 90,' in b['text'])
    first = reader.window(console, actor_id=actor,snapshot_id=sid)
    late = reader.window(console, actor_id=actor,snapshot_id=sid,block=target['block_id'])
    assert first['source_window']['total'] == len(full['blocks'])
    assert first['source_window']['end'] < full['blocks'].index(target)
    assert len(late['blocks']) <= 24 and target in late['blocks']
    assert late['source_window']['start'] > 0
    assert not reader.overview(console, actor_id=actor,snapshot_id=sid)['entries']
    assert [r['block_id'] for r in reader.search(console,actor_id=actor,snapshot_id=sid,query='alinea 90')['matches']] == [target['block_id']]
    with pytest.raises(ConsoleError):
        reader.window(console, actor_id=actor,snapshot_id=sid,block=str(uuid4()))


def test_legacy_readers_reuse_one_upgrade_and_corrupt_index_fails_closed(production_console,tmp_path,monkeypatch):
    from src.vorming import annotation_editor_read_v1 as reader
    from src.vorming import annotation_source_window_v1 as index
    with monkeypatch.context() as legacy_writer:
        # Source from the previous release has a real pin and complete raw extraction.
        legacy_writer.setattr(index,'prepare_index',lambda *_:None)
        console, actor, _, sid, full, _ = source(production_console,tmp_path)
    prepared_for = []
    original = index.prepare_index

    def counted(store, record):
        prepared_for.append(record['record_hash'])
        return original(store,record)

    monkeypatch.setattr(index,'prepare_index',counted)
    monkeypatch.setattr(console,'_extract',lambda *a,**kw:pytest.fail('indexed backfill re-extracted the file'))
    def opening():
        return reader.window(console,actor_id=actor,snapshot_id=sid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(opening) for _ in range(2)]
        answers=[f.result(timeout=30) for f in futures]
    assert prepared_for == [full['extraction_hash']]
    assert answers[0] == answers[1]
    restarted=restart_production(console)
    assert reader.window(restarted,actor_id=actor,snapshot_id=sid) == answers[0]
    with console.workflow_document_store._connect() as con:
        con.execute("UPDATE workflow.formation_source_views SET payload=payload || '{\"total\":99999}'::jsonb "
                    'WHERE views_id=%s',(index.navigation_id(full['extraction_hash']),))
    with pytest.raises(ConsoleError,match='annotation_integrity_failed'):
        opening()
    assert prepared_for == [full['extraction_hash']]


@pytest.mark.parametrize('storage',['legacy','v1'])
def test_window_authorizes_without_optional_review_card_projection(production_console,tmp_path,monkeypatch,storage):
    from src.vorming import annotation_editor_read_v1 as reader
    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE',storage)
    if storage=='v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE','v1')
    console, actor, reviewer, sid, expected, _ = source(production_console,tmp_path)
    outsider=console.create_account(username='unassigned',password='fixture-only',roles=('reviewer',))
    # This isolated database represents the supported legacy review-card profile
    # and a pre-backfill document. The actual document and assignment stay intact.
    with console.workflow_document_store._connect() as con:
        con.execute('ALTER TABLE workflow.documents DROP COLUMN IF EXISTS review_card_envelope CASCADE')
        con.execute('ALTER TABLE workflow.documents DISABLE TRIGGER USER')
        try:
            con.execute('UPDATE workflow.documents SET review_read_envelope=NULL,source_selection_summary=NULL '
                        'WHERE snapshot_id=%s',(sid,))
        finally:
            con.execute('ALTER TABLE workflow.documents ENABLE TRIGGER USER')
    # Verify the actual SQL on the caller's connection, including when the cache is absent.
    class HeaderConnection:
        def __init__(self, connection):
            self.connection = connection
            self.calls = 0

        def execute(self, query, params):
            self.calls += 1
            assert 'prepared_extraction_versions' not in query.lower()
            return self.connection.execute(query, params)

    with console.workflow_document_store._connect() as con:
        header = HeaderConnection(con)
        row = reader._document(header, reviewer, sid)
        assert row['snapshot_id'] == sid and 'extraction' not in row
        assert header.calls == 1
    restarted=restart_production(console)
    assert reader.landing(restarted,actor_id=reviewer['account_id'],snapshot_id=sid)['ready']
    assert reader.window(restarted,actor_id=actor,snapshot_id=sid)['blocks']==expected['blocks']
    with pytest.raises(ConsoleError,match='reviewer_not_named_on_snapshot'):
        reader.cards(restarted,actor_id=outsider['account_id'],snapshot_id=sid)


@pytest.mark.parametrize('storage', ['legacy', 'v1'])
def test_empty_card_save_check_and_withdraw_read_no_source(production_console, tmp_path, monkeypatch, storage):
    from src.vorming import annotation_editor_read_v1 as reader
    from src.vorming import annotation_source_window_v1 as index

    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', storage)
    if storage == 'v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, _, sid, full, _ = source(production_console, tmp_path)
    request = command(full)
    args = dict(actor_id=actor, snapshot_id=sid, annotation_id=request['annotation_id'])
    request['expected_objects_revision'] = reader.basis(console, **args)['objects_revision']

    def unexpected_source(*args, **kwargs):
        pytest.fail('an empty prose card reconstructed, indexed or read the pinned text')

    forbid_extraction_reads(monkeypatch, unexpected_source)
    for method in ('navigation', 'read_blocks', 'exact_fragments', 'prepare_index'):
        monkeypatch.setattr(index, method, unexpected_source)
    for status in ('draft', 'withdrawn'):
        request['selection']['status'] = status
        saved = annotations.save(console, actor_id=actor, **request)
        checked = annotations.check_current(console, **args, expected_objects_revision=request['expected_objects_revision'])
        assert checked['revision'] == saved['revision']
        assert checked['basis']['generation'] == saved['generation']
        request.update(command_id=str(uuid4()), expected_revision=saved['revision'],
                       expected_generation=saved['generation'])
    with console.workflow_document_store._connect() as con:
        assert con.execute('SELECT count(*) AS n FROM workflow.annotation_versions WHERE snapshot_id=%s',
                           (sid,)).fetchone()['n'] == 2
        assert not con.execute('SELECT 1 FROM workflow.annotation_build_commands WHERE snapshot_id=%s',
                               (sid,)).fetchone()


def test_frontier_follows_object_move_and_removal_on_both_documents(complete_postgres):
    from src.vorming.annotation_editor_read_v1 import object_witness
    from tests.test_review_command_storage_v1 import seed
    from tests.test_workflow_postgres_concurrency import _envelope

    store, _, origin, reviewer = seed(complete_postgres)
    target = 'second-snapshot'
    source_doc = store.get_envelope(origin)
    admit_test_document(store, envelope=_envelope(target, source_doc['uploader_account_id'], reviewer), objects=[])
    with store._connect() as con:
        con.execute("SET LOCAL metis.document_storage_writer = 'v1'")
        first = object_witness(con, origin)
        empty_target = object_witness(con, target)
        assert first != empty_target
        assert con.execute("UPDATE workflow.document_objects SET snapshot_id=%s WHERE snapshot_id=%s "
                           "AND object_id='delta-b'", (target, origin)).rowcount == 1
    with store._connect() as con:
        con.execute("SET LOCAL metis.document_storage_writer = 'v1'")
        moved_from, moved_to = object_witness(con, origin), object_witness(con, target)
        assert moved_from != first and moved_to != empty_target
        assert con.execute("DELETE FROM workflow.document_objects WHERE snapshot_id=%s AND object_id='delta-b'",
                           (target,)).rowcount == 1
    with store._connect() as con:
        assert object_witness(con, origin) == moved_from
        assert object_witness(con, target) not in {empty_target, moved_to}


@pytest.mark.parametrize('storage', ['legacy', 'v1'])
def test_fresh_compact_frontier_allows_exactly_one_correction(production_console, tmp_path, monkeypatch, storage):
    from src.vorming import annotation_editor_read_v1 as reader
    from tests.test_human_annotation_build_postgres import saved_source
    from tests.test_human_annotation_review_postgres import candidate, correction_request, execute_build

    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', storage)
    if storage == 'v1':
        monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    execute_build(console, actor, sid)
    correction = correction_request(console, sid, original)
    args = dict(actor_id=actor, snapshot_id=sid, annotation_id=original['annotation_id'])
    before = reader.basis(console, **args)
    correction['expected_objects_revision'] = before['objects_revision']
    next(a for a in correction['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    # Normal review mutation after opening, through the supported public command.
    reviewer = console._envelope(sid)['named_reviewers'][0]
    console.confirm_object_type(actor_id=reviewer, snapshot_id=sid, object_id=candidate(console, sid)['object_id'],
                                confirmed_object_type='explanation', expected_revision=console.objects_revision(sid))
    fresh = reader.basis(console, **args)
    assert fresh['objects_revision'] != before['objects_revision']
    with pytest.raises(ConsoleError, match='annotation_objects_stale'):
        annotations.save(console, actor_id=actor, **correction)
    correction.update(command_id=str(uuid4()), expected_objects_revision=fresh['objects_revision'])
    accepted = annotations.save(console, actor_id=actor, **correction)
    assert accepted['revision'] == fresh['revision'] + 1
    assert annotations.save(restart_production(console), actor_id=actor, **correction) == accepted
    assert reader.basis(console, **args)['objects_revision'] == accepted['objects_revision']


def test_selected_pending_edges_match_document_check_in_cycles_and_missing_targets(production_console, tmp_path):
    from psycopg.types.json import Jsonb
    from src.vorming import annotation_editor_read_v1 as reader
    from tests.test_human_annotation_build_postgres import saved_source
    from tests.test_human_annotation_review_postgres import correction_request, execute_build, save_second_claim

    console, actor, sid, original = saved_source(production_console, tmp_path, context_function='supported_by')
    second = save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    objects = {o['metadata']['human_annotation']['annotation_id']: o['object_id']
               for o in console.snapshot_objects(sid) if o.get('metadata', {}).get('human_annotation')}
    first_id, second_id = objects[original['annotation_id']], objects[second['annotation_id']]
    correction = correction_request(console, sid, original)
    next(a for a in correction['selection']['ranges'] if a['role'] == 'evidence')['evidence_function'] = 'explains'
    annotations.save(console, actor_id=actor, **correction)
    # Only the first human statement changed. Probe independent, missing,
    # mutually supporting and hierarchical edges on these actual current KOs.
    for relation, target, expected in (
            ('supported_by', 'absent-object', {first_id}),
            ('supported_by', first_id, {first_id, second_id}),
            ('parent', first_id, {first_id})):
        with console.workflow_document_store._connect() as con:
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            for oid, kind, destination in ((first_id, 'supported_by', second_id), (second_id, relation, target)):
                con.execute("UPDATE workflow.document_objects SET payload=jsonb_set(payload,'{confirmed_relations}',%s) "
                            "WHERE snapshot_id=%s AND object_id=%s",
                            (Jsonb([{'relation_type': kind, 'target_object_id': destination}]), sid, oid))
            oracle = {r['object_id'] for r in con.execute(
                'SELECT object_id FROM workflow.annotation_pending_objects(%s)', (sid,)).fetchall()}
            assert oracle == expected
            for chosen in ([first_id], [second_id], ['absent-object'], [first_id, second_id]):
                assert reader._pending_bindings(con, sid, chosen) == oracle.intersection(chosen)
        selected = reader.overview(console, actor_id=actor, snapshot_id=sid, annotation_id=second['annotation_id'])
        assert selected['object_bindings'][second['annotation_id']]['pending'] == (second_id in expected)


def test_open_round_with_many_cards_keeps_section_checks_off_the_editor_request(
        production_console, production_app, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from src.vorming import annotation_document_check_v1 as rounds
    from src.vorming import annotation_editor_read_v1 as reader
    from src.vorming import annotation_section_coverage_v1 as coverage
    from src.vorming import confirmed_document_structure_v1 as structure

    console = production_console(root=tmp_path)
    actor = console.create_account(username='sections', password='fixture-sections', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='review', password='fixture-review', roles=('reviewer',))['account_id']
    body = ''.join(f'<h2>Sectie {i}</h2><p>Keuze {i} vastgelegd.</p>' for i in range(27))
    sid = console.receive_source(actor_id=actor, filename='secties.html', content_type='text/html',
        data=f'<html><body>{body}</body></html>'.encode(), ingest_kind='new', title='Sectiecontroles',
        version='1', date='2026-11-08', live_url='', class_='richtlijn', family='test', named_reviewers=[reviewer])['snapshot_id']
    access = {'actor_id': actor, 'snapshot_id': sid}
    full = annotations.prepare(console, **access, expected_revision=console.objects_revision(sid))
    structure.confirm(console, **access, extraction_hash=full['extraction_hash'], entries=structure.proposed(full['blocks']))
    for i in range(27):
        request = command(full, ranges=[anchor(full, f'Keuze {i} vastgelegd.')], status='ready')
        full['generation'] = annotations.save(console, actor_id=actor, **request)['generation']
    rounds.transition(console, **access, phase='checking', expected_round=0, expected_generation=full['generation'])
    reference = annotations.overview(console, **access, include_coverage=True)[coverage.KEY]
    coverage.write(console, **access, basis=reference['basis'], scope='full')
    late = reference['sections'][-1]
    coverage.write(console, **access, basis=reference['basis'], section=late['block_id'], fingerprint=late['fingerprint'])
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username':'sections', 'password':'fixture-sections'},
                       follow_redirects=False).status_code == 303

    def forbidden(*args, **kwargs):
        pytest.fail('Opening the editor read other cards or the full section coverage before selection')
    documents, opened_cards = [], []
    read_document, read_entry = reader._document, reader._entry
    def count_document(con, account, snapshot_id):
        documents.append(snapshot_id)
        return read_document(con, account, snapshot_id)

    def count_entry(con, snapshot_id, annotation_id, **options):
        if annotation_id is not None:
            opened_cards.append(annotation_id)
        return read_entry(con, snapshot_id, annotation_id, **options)

    with monkeypatch.context() as guard:
        guard.setattr(reader, '_document', count_document)
        guard.setattr(reader, '_entry', count_entry)
        guard.setattr(reader, '_section_cores', forbidden)
        guard.setattr(reader, 'coverage_view', forbidden)
        guard.setattr(reader, 'cards', forbidden)
        guard.setattr(annotations, '_read_set', forbidden)
        guard.setattr(annotations, '_annotation_heads', forbidden)
        for selected in (None, request['annotation_id']):
            documents.clear()
            opened_cards.clear()
            query = {'document':sid, 'view':'source', 'block':late['block_id']}
            if selected:
                query['annotation'] = selected
            page = client.get('/annotations', params=query)
            assert page.status_code == 200 and 'Keuze 26 vastgelegd.' in page.text
            assert 'Keuze 0 vastgelegd.' not in page.text and 'data-section-status="' not in page.text
            assert 'data-open-document-check' in page.text
            assert documents == [sid], 'the prepared source must authorize and read its envelope exactly once'
            assert opened_cards == ([selected] if selected else [])

    params = {'document':sid, 'extraction_hash':full['extraction_hash'], 'normalization':full['normalization']}
    loaded_intervals = []
    read_cores = reader._section_cores
    def measure(con, row, nav, header, start, end, *, extra=()):
        loaded_intervals.append((start, end))
        assert all(last - first <= 2 for first, last in extra)
        return read_cores(con, row, nav, header, start, end, extra=extra)
    monkeypatch.setattr(reader, '_section_cores', measure)
    authoritative = annotations.overview(console, **access, include_coverage=True)[coverage.KEY]
    all_seen = []
    for offset in range(0, len(authoritative['sections']), reader.COVERAGE_PAGE):
        partial = reader.coverage_view(console, **access, offset=offset)
        assert len(partial[coverage.KEY]['sections']) <= reader.COVERAGE_PAGE
        all_seen.extend(partial[coverage.KEY]['sections'])
        assert partial[coverage.KEY]['chapter_statuses'] == {
            section['block_id']: section['status'] for section in authoritative['sections']
        }
    assert all_seen == authoritative['sections']
    assert len(loaded_intervals) == 3 and all(end - start <= 2 * reader.COVERAGE_PAGE for start, end in loaded_intervals)
    response = client.get('/annotations/section-coverage', params={**params, 'offset':24})
    assert response.status_code == 200 and 'private' in response.headers['Cache-Control']
    assert response.json()['contents'].count('data-section-status=') == 3
    assert response.json()['contents'].count('data-section-status="checked"') == 1
    assert client.get('/annotations/section-coverage', params={**params,'extraction_hash':'stale'}).status_code == 409
    coverage.write(console, **access, basis=reference['basis'], scope='selection')
    with monkeypatch.context() as guard:
        guard.setattr(reader, '_section_cores', forbidden)
        assert reader.coverage_view(console, **access)[coverage.KEY]['scope'] == 'selection'
    outsider = console.create_account(username='outside', password='fixture-outside', roles=('reviewer',))['account_id']
    with pytest.raises(ConsoleError, match='reviewer_not_named_on_snapshot'):
        reader.coverage_view(console, actor_id=outsider, snapshot_id=sid)
    console.workflow_identity_store.update_roles(actor, ['publisher'])
    for path, query in (
        ('/annotations', {'document':sid, 'view':'source', 'block':late['block_id']}),
        ('/annotations/section-coverage', params),
    ):
        denied = client.get(path, params=query, follow_redirects=False)
        assert denied.status_code == 403
        assert 'Keuze 26 vastgelegd.' not in denied.text and 'data-section-status="' not in denied.text
