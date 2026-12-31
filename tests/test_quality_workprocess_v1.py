"""Workprocess counts use exact authorized statement, object and release identities.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit teller noemer score-must-drop
# release-control-evidence: metrics teller noemer score-must-drop
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

import pytest

from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_annotation_review_postgres import approve, candidate, correction_request, execute_build
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore, _complete_review
from src.vorming import human_annotation_v1 as annotation


def test_workprocess_counts_follow_one_statement_through_active_publication(
    tmp_path, production_console, monkeypatch,
):
    from src.settings.quality_workprocess_v1 import Workprocess

    console, actor, sid, original = saved_source(
        production_console, tmp_path, context_function="supported_by", review_option="uploader_sole",
        source_status="established", for_build=False, immutable_source_store=MemorySourceStore(),
    )
    work = Workprocess(console)
    publisher = console.create_account(username="report-publisher", password="isolated-test-account",
                                       roles=("publisher",))["account_id"]

    def measure(expected):
        with monkeypatch.context() as guarded:
            guarded.setattr(console, 'review_source_fragments', lambda *args, **kwargs: 1 / 0)
            guarded.setattr(console.workflow_document_store, 'list_object_histories_batch', lambda *a, **k: 1 / 0)
            result = work.measure(actor, {})
        totals = result['counts']
        assert tuple(totals[k] for k in ('statements', 'built', 'published')) == expected
        rows = result['members']
        for k in totals:
            assert len(rows[k]) == totals[k]
        assert {r['object_id'] for r in rows['published']} <= {r['object_id'] for r in rows['built']}
        return result

    first = measure((1, 0, 0))
    assert {r["role"] for r in original["selection"]["ranges"]} == {"core", "condition", "evidence", "context"}
    execute_build(console, actor, sid)
    oid = candidate(console, sid)["object_id"]
    assert measure((1, 1, 0))['members']['built'][0]['object_id'] == oid
    _complete_review(console, {"reviewer": {"account_id": actor}}, {"snapshot_id": sid})
    request = deepcopy(correction_request(console, sid, original))
    next(r for r in request["selection"]["ranges"] if r["role"] == "evidence")["evidence_function"] = "explains"
    annotation.save(console, actor_id=actor, **request)
    assert measure((1, 1, 0))['members']['built'][0]['update_pending']
    execute_build(console, actor, sid)
    assert not measure((1, 1, 0))['members']['built'][0]['update_pending']
    approve(console, sid, oid, actor)
    measure((1, 1, 0))
    release = console.publish(actor_id=publisher, snapshot_id=sid)
    assert release["status"] == "PASS"
    with monkeypatch.context() as missing_registry:
        missing_registry.setattr(console, 'canonical_publication_store', None)
        unknown = work.measure(actor, {})
        assert unknown['counts'] == {'statements':1, 'built':1, 'published':None}
        assert unknown['members']['published'] == [] and unknown['unknown_sources']['published'] == [sid]
    assert measure((1, 1, 1))['members']['published'][0]['release_id'] == release['release_id']
    assert console.publish(actor_id=publisher, snapshot_id=sid)["release_id"] == release["release_id"]
    measure((1, 1, 1))
    console.withdraw_document(actor_id=publisher, snapshot_id=sid, expected_release_id=release["release_id"],
                              reason="Einde van de gecontroleerde publicatieproef")
    current = measure((1, 1, 0))
    assert current['id'] != first['id']
    empty = work.measure(actor, {'kind': 'ontbreekt'})
    assert empty['counts'] == dict(statements=0, built=0, published=0)


def test_current_and_frozen_dashboard_share_members_scope_and_rights(tmp_path, production_console, production_app, monkeypatch):
    from starlette.testclient import TestClient
    from tests.test_human_annotation_postgres import anchor, command, source
    from src.settings import quality_workprocess_v1 as report_reader

    console, actor, reviewer, sid, view, _ = source(production_console, tmp_path)
    app = production_app(console)
    client = TestClient(app, base_url='https://testserver')
    assert client.post('/login', data={'username': 'observer', 'password': 'annotation-secret'},
                       follow_redirects=False).status_code == 303
    requests = []
    original = report_reader._workflow_members
    def observed(con, ids):
        requests.extend(ids)
        return original(con, ids)
    monkeypatch.setattr(report_reader, '_workflow_members', observed)
    def live(**filters):
        response = client.get('/inzicht/api/quality', params=filters)
        assert response.status_code == 200
        return response.json()

    select = command(view)
    span = anchor(view, 'Controleer')
    select['selection']['pending_range'] = span
    annotation.save(console, actor_id=actor, **select)
    first = live()
    assert first['counts']['statements'] == 0 and requests == [sid]
    requests.clear()
    assert live()['id'] == first['id'] and not requests
    assert live(kind='absent')['documents'] == [] and not requests
    updated = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    select = command(updated, ranges=[span])
    annotation.save(console, actor_id=actor, **select)
    second = live()
    assert second['counts']['statements'] == 1 and requests == [sid]
    assert first['id'] != second['id'] and live(measurement=first['id'])['as_of'] == first['as_of']
    download = client.get('/inzicht/api/quality', params={'measurement':second['id'],'download':'1'})
    assert 'attachment' in download.headers['Content-Disposition']
    member, = download.json()['members']['statements']
    assert member['annotation_id'] == select['annotation_id']
    table = client.get('/inzicht', params={'tab':'kwaliteit','view':'table','metric':'statements','measurement':second['id']})
    assert table.status_code == 200 and member['annotation_id'] in table.text and second['as_of'] in table.text
    assert 'Open passages' not in table.text and 'Rapporthistorie' in table.text
    # Dashboard, plain table and historical summary use the physical row stamp. A changed
    # stamp may hydrate a new compact header; a matching stamp transfers no JSON at all.
    work = app.state.workprocess
    observed = []
    project = work.store.workprocess_view
    def projection(*args, **options):
        result = project(*args, **options)
        observed.append((options['metric'], options['snapshot_id'], result[1] if result else None))
        return result
    def unexpected_full_read(*args, **options):
        raise AssertionError('a summary or selected member list fetched the complete immutable measurement')
    with monkeypatch.context() as guarded:
        guarded.setattr(work.store, 'workprocess_view', projection)
        guarded.setattr(work.store, 'get_measurement', unexpected_full_read)
        guarded.setattr(work.store, '_read', unexpected_full_read)
        guarded.setattr(work, '_freeze', unexpected_full_read)
        assert live()['id'] == second['id']
        assert client.get('/inzicht',params={'tab':'kwaliteit','view':'table','measurement':second['id']}).status_code == 200
        assert live(measurement=second['id'])['as_of'] == second['as_of']
        assert observed == [(None,None,None)] * 3
        with console.workflow_document_store._connect() as con:
            # Even maintenance that preserves the timestamp changes the physical row version.
            con.execute('UPDATE workflow.quality_measurements SET updated_at=updated_at WHERE calculation_id=%s',
                        (second['id'],))
        assert live(measurement=second['id'])['as_of'] == second['as_of']
        assert 'members' not in observed[-1][2]
        detail = work.saved(reviewer['account_id'], second['id'], detail='statements', document=sid)
        assert detail['members'] == {'statements':[member]}
        assert observed[-1][:2] == ('statements',sid) and list(observed[-1][2]['members']) == ['statements']
        with console.workflow_document_store._connect() as con:
            con.execute('DELETE FROM workflow.quality_measurements WHERE calculation_id=%s', (first['id'],))
        deleted = client.get('/inzicht/api/quality',params={'measurement':first['id']})
        assert deleted.status_code == 404
    filtered = live(kind='absent')
    assert filtered['counts'] == {'statements':0, 'built':0, 'published':0}
    for path, route_params in (
        ('/inzicht/api/quality', {}),
        ('/inzicht/api/quality', {'analysis': 'review'}),
        ('/inzicht', {'tab': 'kwaliteit', 'view': 'table'}),
        ('/inzicht', {'tab': 'kwaliteit', 'view': 'table', 'analysis': 'review'}),
    ):
        invalid = client.get(path, params={**route_params, 'from': '2026-02-01', 'to': '2026-01-01'})
        assert invalid.status_code == 400 and 'Ongeldige periode' in invalid.text
    store = console.workflow_document_store
    envelope = store.get_envelope(sid)
    envelope['named_reviewers'] = []
    store.write_bundle(envelope=envelope)
    assert live()['documents'] == []
    for path in ('/inzicht/api/quality', '/inzicht?tab=kwaliteit&view=table'):
        response = client.get(path + ('&' if '?' in path else '?') + 'measurement=' + second['id'])
        assert response.status_code == 404 and member['annotation_id'] not in response.text


def test_frozen_ko_and_publication_follow_cutover_and_partial_evidence(tmp_path, production_console, monkeypatch):
    from src.settings.quality_workprocess_ui_v1 import _rows
    from src.settings.quality_workprocess_v1 import Workprocess
    from tests.test_human_annotation_postgres import anchor, command

    monkeypatch.setenv('METIS_DOCUMENT_INPUT_STORAGE', 'v1')
    monkeypatch.setenv('METIS_FORMATION_TASK_STORAGE', 'v1')
    console, actor, old, sample = saved_source(production_console, tmp_path, review_option='uploader_sole',
        source_status='established', for_build=False, immutable_source_store=MemorySourceStore())
    publisher = console.create_account(username='cutover-publisher', password='isolated-test-account',
                                       roles=('publisher',))['account_id']
    report = Workprocess(console)

    def formed(title, version, *, replaces=None):
        sid = console.receive_source(actor_id=actor, filename='kwaliteit.html', content_type='text/html',
            data=f'<html><body><p>De kwetsbare huid verklaart de pijn.</p><!-- {title} {version} --></body></html>'.encode(),
            ingest_kind='new_version' if replaces else 'new', replaces_snapshot_id=replaces,
            title=title, version=version, date='2026-11-09', live_url='', class_='richtlijn', family='test',
            source_status='established', named_reviewers=[], review_choice={'contract':'review-configuration-v2',
            'option':'uploader_sole','four_eyes_required':False,'reviewers':[],'readers':[]})['snapshot_id']
        view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
        core = anchor(view, 'De kwetsbare')
        selection = command(view, ranges=[core], status='ready')
        fields = deepcopy(sample['selection']['field_evidence'])
        for field in fields.values():
            if field.get('span'):
                field['span']['block_id'] = core['block_id']
        selection['selection'].update(object_type='explanation', evidence_not_applicable=True, field_evidence=fields)
        from tests.test_human_annotation_postgres import prior_guideline_card
        prior_guideline_card(console, actor, selection)
        execute_build(console, actor, sid)
        return sid

    def publish(sid):
        _complete_review(console, {'reviewer': {'account_id':actor}}, {'snapshot_id':sid})
        release = console.publish(actor_id=publisher, snapshot_id=sid)
        assert release['status'] == 'PASS', release
        return release['release_id']

    execute_build(console, actor, old)
    old_release = publish(old)
    other = formed('Afzonderlijk advies', '1.0')
    other_release = publish(other)
    second = formed('Menselijke opbouw', '2.0', replaces=old)
    frozen = report.measure(actor, {})
    assert {r['snapshot_id'] for r in frozen['members']['published']} == {old, other}
    new_release = publish(second)
    after = report.measure(actor, {})
    assert {r['release_id'] for r in after['members']['published']} == {other_release, new_release}
    siblings = report.saved(actor, after['id'], detail='published', document=second)
    assert siblings['as_of'] == after['as_of'] and siblings['counts'] == after['counts']
    assert siblings['members'] == {'published':[r for r in after['members']['published'] if r['snapshot_id'] == second]}
    assert [r['counts']['published'] for r in after['documents'] if r['snapshot_id'] == old] == [0]
    assert report.saved(actor, frozen['id']) == frozen
    old_html = _rows(frozen, 'published', old)
    old_obj = next(r for r in frozen['members']['published'] if r['snapshot_id'] == old)
    assert all(value in old_html for value in (old_obj['object_id'], old_obj['object_version'],
                                               old_release, 'Open actuele annotatie'))
    # Deliberately break one source binding in the disposable native store, keeping the active registry row.
    with console.canonical_publication_store._connect() as con:
        con.execute('DELETE FROM canonical_object_sources WHERE snapshot_id=%s', (second,))
    partial = report.measure(actor, {})
    assert partial['counts'] == {'statements':3, 'built':3, 'published':None}
    assert partial['unknown_sources']['published'] == [second]
    assert [r['release_id'] for r in partial['members']['published']] == [other_release]
    assert other_release in _rows(partial, 'published', other)
    assert 'niet volledig beschikbaar' in _rows(partial, 'published', second)
    # Reorder the immutable revisions in this disposable v1 fixture. The current KO follows
    # append position; its earlier version has no membership in the active release.
    current = next(r for r in partial['members']['built'] if r['snapshot_id'] == other)
    with console.workflow_document_store._connect() as con:
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        old_version = con.execute('SELECT object_version FROM workflow.document_objects WHERE snapshot_id=%s '
            'AND object_id=%s ORDER BY position LIMIT 1', (other,current['object_id'])).fetchone()['object_version']
        assert old_version != current['object_version']
        con.execute('UPDATE workflow.document_objects SET position=(SELECT max(position)+1 FROM workflow.document_objects '
            'WHERE snapshot_id=%s) WHERE snapshot_id=%s AND object_id=%s AND object_version=%s',
            (other,other,current['object_id'],old_version))
    moved = report.measure(actor, {})
    assert next(d['counts'] for d in moved['documents'] if d['snapshot_id'] == other) == dict(statements=1,built=1,published=0)
    assert next(r['object_version'] for r in moved['members']['built'] if r['snapshot_id'] == other) == old_version
    assert partial == report.saved(actor, partial['id'])


def test_unchanged_large_cohort_retains_every_workflow_and_publication_detail(monkeypatch, tmp_path):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from src.settings import quality_workprocess_v1 as model

    count = 512
    rows = [dict(snapshot_id=f'source-{n:03d}',working_revision_id='work',source_sha256='src',
                 prepared_at='start',extraction_hash='extraction',generation=1,object_basis='initial') for n in range(count)]
    sids = [r['snapshot_id'] for r in rows]
    published = dict.fromkeys(sids, 'first')
    con = SimpleNamespace(execute=lambda *args: None)
    def connect():
        return nullcontext(con)

    store = SimpleNamespace(_connect=connect, open_independent_connection=connect)
    service = model.Workprocess(SimpleNamespace(workflow_document_store=store,canonical_publication_store=store,runtime=tmp_path))
    workflow_reads, publication_reads = [], []
    def facts(_con, ids):
        workflow_reads.extend(ids)
        return {sid:{'statements':[], 'built':[{'object_id':sid}]} for sid in ids}
    def exact(_store, _con, sid, items):
        publication_reads.append(sid)
        return items
    monkeypatch.setattr(model, '_cohort', lambda *_: rows)
    monkeypatch.setattr(model, 'workflow_read_transaction', lambda *_: nullcontext(con))
    monkeypatch.setattr(model, '_workflow_members', facts)
    monkeypatch.setattr(model.publication, 'release_bases', lambda _con, ids: {
        sid:dict(valid=True,release_basis=published[sid],registry_basis='active',lineage_basis='lineage') for sid in ids})
    monkeypatch.setattr(model.publication, 'published_objects', exact)
    def reads():
        workflow_reads.clear()
        publication_reads.clear()
        cohort, current = service._capture('researcher', {})
        assert len(service._active(cohort, current)) == count
        return set(workflow_reads), set(publication_reads)
    assert reads() == (set(sids),set(sids))
    assert reads() == (set(),set())
    rows[0]['object_basis'] = 'updated'
    published[sids[1]] = 'successor'
    assert reads() == ({sids[0]},set(sids[:2]))
    assert reads() == (set(),set())
    assert len(service._facts) <= count and len(service._publications) <= count


def test_canonical_lineage_does_not_rescan_audit_per_selected_document(tmp_path, production_console):
    from hashlib import sha256
    from src.settings.workprocess_publication_v1 import RELEASE_BASES_SQL, release_bases
    from tests.test_successor_release_cutover_v1 import _object

    store = production_console(root=tmp_path).canonical_publication_store
    snapshots = [f'quality-source-{n}' for n in range(27)]
    for n, sid in enumerate(snapshots):
        checksum = sha256(sid.encode()).hexdigest()
        objects = [_object(object_id=f'obj-{n}-{j}',version='1.0',document_id=sid,
                           checksum=checksum,text=f'Uitspraak {j}') for j in range(3)]
        store.persist_published_release(snapshot_id=sid,logical_document_id=f'logical-{n}',working_revision_id=f'work-{n}',
            source_sha256=checksum,source_locator=f'g2://sha256/{checksum}/source.html',release_id=f'release-{n}',
            release_version=f'1.0.{n}',release_owner='local-test',published_at='2026-11-08T00:00:00Z',objects=objects)

    def inspect():
        with store._connect() as con:
            for table in ('audit_events','publication_releases','publication_registry','publication_release_items',
                          'canonical_object_sources','canonical_object_versions'):
                con.execute('ANALYZE ' + table)
            plan = con.execute('EXPLAIN (ANALYZE, FORMAT JSON) ' + RELEASE_BASES_SQL,
                               {'ids':snapshots}).fetchone()['QUERY PLAN'][0]['Plan']
            bases = release_bases(con, snapshots)
        assert set(bases) == set(snapshots) and all(b['valid'] for b in bases.values())
        nodes = [plan]
        audit = []
        while nodes:
            node = nodes.pop()
            if node.get('Relation Name') == 'audit_events':
                audit.append(node)
            nodes.extend(node.get('Plans', []))
        assert audit
        assert all(n['Actual Loops'] <= 1 for n in audit if n['Node Type'] == 'Seq Scan')
        return bases

    before = inspect()
    store.withdraw_logical_document(logical_document_id='logical-0',expected_release_id='release-0',
        actor='local-test',reason='Controle van de actuele registerleden',withdrawn_at='2026-11-09T00:00:00Z')
    after = inspect()
    assert [s for s in snapshots if before[s] != after[s]] == [snapshots[0]]


@pytest.mark.parametrize("storage", ["legacy", "v1"])
def test_quality_access_rejects_inconsistent_assignment(production_console, tmp_path, monkeypatch, storage):
    from src.settings.quality_scope_v1 import QualityViewError, current_quality_scope
    from src.settings.quality_workprocess_v1 import _cohort
    from tests.test_human_annotation_postgres import source

    if storage == "legacy":
        from tests.historical_receipt_support import historical_receipt
        historical_receipt(monkeypatch, tasks=True)
    console, actor, _, sid, *_ = source(production_console, tmp_path)
    account = {"account_id": actor}
    store = console.workflow_document_store
    assert current_quality_scope(console, account) == {sid}
    with store._connect() as con:
        assert [row["snapshot_id"] for row in _cohort(con, actor, {})] == [sid]
        version = con.execute("SELECT document_storage_version FROM workflow.documents WHERE snapshot_id=%s",
                              (sid,)).fetchone()
        assert version["document_storage_version"] == (1 if storage == "v1" else 0)
        # The uploader still qualifies, so only the assignment check can deny access.
        assert con.execute("DELETE FROM workflow.document_reviewers WHERE snapshot_id=%s", (sid,)).rowcount == 1
        if storage == "legacy":
            # Simulate a restored card agreeing with the missing assignment but not the document.
            con.execute("SET CONSTRAINTS ALL IMMEDIATE")
            con.execute("ALTER TABLE workflow.documents DISABLE TRIGGER zzzz_refresh_review_card_envelope")
            con.execute("UPDATE workflow.documents SET review_card_envelope=jsonb_set("
                        "review_card_envelope,'{named_reviewers}','[]') WHERE snapshot_id=%s", (sid,))
            con.execute("ALTER TABLE workflow.documents ENABLE TRIGGER zzzz_refresh_review_card_envelope")
    assert current_quality_scope(console, account) == set()
    with store._connect() as con, pytest.raises(QualityViewError) as failure:
        _cohort(con, actor, {})
    assert failure.value.status == 409
