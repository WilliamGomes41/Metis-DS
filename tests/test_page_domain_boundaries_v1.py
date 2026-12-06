"""#862: concrete evidence links reuse the authorized owner without GET writes.

# release-control-evidence: scope/belofte toegang kwaliteit slop releasebewijs
"""
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest

from src.vorming.processing_diagnostics_v1 import processing_diagnostics, processing_diagnostic_rows
from src.publication.publish_readiness_ui_v1 import _blocker_view
from src.review.review_ledger import read_events
from tests.production_support import restart_production
from tests.test_document_diagnosis_redesign_v1 import _system, _client
from tests.test_insight_diagnostics_navigation_v1 import Links


def test_diagnosis_opens_each_actual_passage_and_no_get_changes_native_work(tmp_path, *, production_console, production_app):
    console, sid = _system(tmp_path, production_console=production_console)
    browser = _client(console, production_app, 'reviewer.854')
    def state():
        fresh = restart_production(console)
        return deepcopy((fresh._envelope(sid), fresh.snapshot_objects(sid), fresh.objects_revision(sid),
                         fresh.object_review_bindings(sid), read_events(fresh._ledger_path)))
    before = state()
    diagnosis = browser.get('/inzicht/document', params={'document': sid})
    assert diagnosis.status_code == 200
    assert diagnosis.url.path == "/tree"
    assert 'id="bewijs"' in diagnosis.text
    details = browser.get("/inzicht/document/detaildiagnostiek", params={"document": sid})
    assert details.status_code == 200
    assert processing_diagnostic_rows(console.snapshot_objects(sid))
    assert state() == before

    # Audit the installed pages, including their response transforms, rather
    # than inferring an editable entrance from a historical POST URL.
    from html.parser import HTMLParser
    class Forms(HTMLParser):
        def __init__(self, html):
            super().__init__()
            self.actions = set()
            self.feed(html)

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'form' and attrs.get('method', 'get').lower() == 'post':
                self.actions.add(attrs.get('action'))

    uploader = _client(console, production_app, 'uploader.854')
    for path, allowed in [('/', {'/logout'}), ('/tree', {'/logout', '/tree/move', '/tree/promote', '/documents/delete'}),
                          ('/ingest', {'/logout', '/ingest'}),
                          ('/publish?document=' + sid, {'/logout', '/publish/document-release', '/publish/document-release/withdraw'}),
                          ('/tree?document=' + sid, {'/logout', '/tree/move', '/tree/promote', '/documents/delete', '/inzicht/document/weergavecontrole'})]:
        response = uploader.get(path)
        assert response.status_code == 200, response.text
        assert Forms(response.text).actions <= allowed
    assert state() == before


@pytest.mark.parametrize(('code', 'path', 'task'), [
    ('source_passage_review_incomplete', '/tree', None),
    ('source_formation_incomplete', '/tree', None),
    ('pre_review_processing_incomplete', '/source-selection', None),
    ('review_work_incomplete', '/review', None),
    ('four_eyes_required', '/review', None),
    ('second_named_reviewer_required', '/review', None),
])
def test_publication_explains_blocker_and_opens_its_existing_owner(code, path, task):
    view = _blocker_view(code, 'snapshot & exact')
    url = urlsplit(view['recovery_href'])
    assert url.path == path
    assert parse_qs(url.query) == {'document': ['snapshot & exact'], **({'task': [task]} if task else {})}
    assert view['code'] == code
    if code in {'source_passage_review_incomplete', 'source_formation_incomplete'}:
        tree = _blocker_view(code, 'snapshot & exact', decision_tree=True)
        assert urlsplit(tree['recovery_href']).path == '/source-selection'


def test_unknown_publication_gate_does_not_invent_a_human_task():
    assert _blocker_view('unknown_integrity_gate', 'snapshot')['recovery_href'] is None


@pytest.mark.parametrize('code', ['review_disposition_inconsistent', 'review_repair_incomplete'])
def test_publication_repair_blocker_has_no_retired_repair_link(code):
    view = _blocker_view(code, 'snapshot & exact')
    assert view['recovery_href'] is None and view['recovery_label'] is None
    assert view['code'] == code


def _publication_owner(client, sid, code):
    publication = client.get('/publish', params={'document': sid})
    assert publication.status_code == 200
    blocker = publication.text.split(f'data-blocker-code="{code}">', 1)[1].split('</li>', 1)[0]
    links = Links(blocker).hrefs
    assert len(links) == 1
    return links[0]


def test_publication_source_blocker_opens_its_blocked_candidates(tmp_path, *, production_console, production_app):
    console, sid = _system(tmp_path, production_console=production_console)
    readiness = console.publication_readiness(sid)
    blocked = {row['object_id'] for row in processing_diagnostic_rows(console.snapshot_objects(sid))}
    assert blocked and blocked <= set(readiness['unresolved_source_passage_ids'])
    publisher = _client(console, production_app, 'uploader.854')
    href = _publication_owner(publisher, sid, 'source_passage_review_incomplete')
    reviewer = _client(console, production_app, 'reviewer.854')
    before = deepcopy((console.snapshot_objects(sid), console.objects_revision(sid),
                       console.object_review_bindings(sid), read_events(console._ledger_path)))
    owner = reviewer.get(href)
    assert owner.status_code == 200
    passages = {}
    for link in Links(owner.text).hrefs:
        url = urlsplit(link)
        params = parse_qs(url.query)
        if url.path == '/review' and params.get('document') == [sid] and params.get('task') == ['inventory'] and params.get('object'):
            passages[params['object'][0]] = link
    assert blocked <= passages.keys()
    for oid in blocked:
        passage = reviewer.get(passages[oid], follow_redirects=False)
        assert passage.status_code == 200 and oid in passage.text
    assert (console.snapshot_objects(sid), console.objects_revision(sid),
            console.object_review_bindings(sid), read_events(console._ledger_path)) == before


def test_publication_repair_blocker_shows_the_reason_without_a_repair_link(tmp_path, *, production_console, production_app):
    from fastapi.testclient import TestClient
    from tests.test_closed_review_loop_v1 import _system as setup
    console, _, reviewer, sid, ids = setup(tmp_path, production_console=production_console)
    console.create_account(username='publisher.862', password='publisher-862-secret', roles=('publisher',))
    oid = ids[0]
    from tests.semantic_fixture_support import install_fixture_history
    rows = console._load_objects(sid)
    current = console._current_object(sid, oid)
    legacy = next(row for row in rows if (row['object_id'], row['object_version']) ==
                  (oid, current['object_version']))
    legacy['governance']['validation_status'] = 'revise'
    install_fixture_history(console, sid, rows)
    readiness = console.publication_readiness(sid)
    assert oid in readiness['review_repair_object_ids']
    publisher = TestClient(production_app(console), base_url='https://testserver')
    assert publisher.post('/login', data={'username': 'publisher.862', 'password': 'publisher-862-secret'},
                          follow_redirects=False).status_code == 303
    publication = publisher.get('/publish', params={'document': sid})
    assert publication.status_code == 200
    blocker = publication.text.split('data-blocker-code="review_repair_incomplete">', 1)[1].split('</li>', 1)[0]
    assert Links(blocker).hrefs == [], 'The retired repair task must not be linked from Publicatie'
    assert 'task=repair' not in publication.text
    assert 'review_repair_incomplete' in console.publication_readiness(sid)['blockers']
