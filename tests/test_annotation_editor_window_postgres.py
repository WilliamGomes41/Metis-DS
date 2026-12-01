"""Public editor reads use the prepared source, the current user, and the exact passage.

# release-control-evidence: scope/belofte
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: kwaliteit
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_v1 as annotations
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command, source


def test_prepared_window_keeps_exact_anchors_after_restart_without_extraction(production_console, tmp_path, monkeypatch):
    console, actor, _, sid, full, _ = source(production_console, tmp_path)
    request = command(full, ranges=[anchor(full, 'Controleer'), anchor(full, 'Alleen bij', role='condition')])
    annotations.save(console, actor_id=actor, **request)
    resumed = restart_production(console)
    from src.vorming import annotation_editor_read_v1 as reader

    def unexpected_full_read(*args, **kwargs):
        pytest.fail('prepared editor fetched complete extraction or object history')
    monkeypatch.setattr(annotations, '_read_set', unexpected_full_read)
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
    restarted=restart_production(console)
    assert reader.landing(restarted,actor_id=reviewer['account_id'],snapshot_id=sid)['ready']
    assert reader.window(restarted,actor_id=actor,snapshot_id=sid)['blocks']==expected['blocks']
    with pytest.raises(ConsoleError,match='reviewer_not_named_on_snapshot'):
        reader.cards(restarted,actor_id=outsider['account_id'],snapshot_id=sid)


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
    original = reader.overview
    def narrow(*args, **kwargs):
        assert not kwargs.get('include_coverage'), 'ordinary editor requested coverage for every saved card'
        return original(*args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(reader, 'overview', narrow)
        guard.setattr(reader, 'coverage_view', forbidden, raising=False)
        guard.setattr(reader, 'cards', forbidden)
        guard.setattr(annotations, '_read_set', forbidden)
        guard.setattr(annotations, '_annotation_heads', forbidden)
        page = client.get('/annotations', params={'document':sid, 'view':'source', 'block':late['block_id']})
        assert page.status_code == 200 and 'Keuze 26 vastgelegd.' in page.text
        assert 'Keuze 0 vastgelegd.' not in page.text and 'data-section-status=' not in page.text
        assert 'data-open-document-check' in page.text
