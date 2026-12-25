"""MET-408. Visual references plus real saved selections and build receipts.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from html.parser import HTMLParser
import json
import os
import subprocess

import pytest

from src.console_error import ConsoleError
from src.vorming import annotation_editor_read_v1 as reader
from src.vorming import annotation_finish_ui as finish
from src.vorming import human_annotation_build_v1 as build
from tests import test_guideline_selection_overview as regression
from tests.test_browser_deploy_check import browser_server
from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_annotation_review_postgres import execute_build


class Forms(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.fields = {}
        self.links = []
        self.feed(response.text)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'input':
            self.fields[values['name']] = values.get('value')
        if tag == 'a':
            self.links.append(values['href'])


@pytest.fixture(scope='module')
def browser(tmp_path_factory):
    if not (os.environ.get('METIS_BROWSER_EXECUTABLE') or os.environ.get('METIS_PLAYWRIGHT_MODULE')):
        pytest.skip('Requires Chromium')
    output = tmp_path_factory.mktemp('finish')
    for root, env in browser_server(output, 'tests.browser_annotation_finish_fixture:app'):
        subprocess.run([env.get('METIS_BROWSER_NODE', 'node'), 'tests/browser_annotation_finish.cjs'],
                       cwd=root, env=env, check=True, timeout=100)
    return json.loads((output/'finish.json').read_text())


def verify_anchors(rows, anchors):
    for index, (x, y) in anchors.items():
        assert abs(rows[index][1] - x) <= 3 and abs(rows[index][2] - y) <= 3, rows[index]


@pytest.mark.parametrize('criterion', [f'AF{i:02}' for i in range(1, 16)])
def test_annotation_finish(criterion, request, production_console, production_app, tmp_path, monkeypatch):
    if criterion not in {'AF11', 'AF12', 'AF13', 'AF15'}:
        data = request.getfixturevalue('browser')
        assert data['total'] == 43 and data['confirmations'] == 1
        assert data['generation'][0] == data['generation'][1]
        if criterion == 'AF02':
            assert data['closed'][-1][2] + data['closed'][-1][4] <= 838
        if criterion == 'AF03':
            verify_anchors(data['closed'], {0:(23,23), 1:(23,62), 2:(23,108), 3:(23,142), 5:(23,192),
                                            6:(23,242), 8:(23,293), 9:(23,352), 10:(23,437), 11:(23,509)})
            verify_anchors(data['expanded'], {4:(45,191), 5:(45,240), 6:(45,289), 7:(67,340), 8:(23,375),
                                              9:(23,425), 11:(23,475), 12:(23,534), 13:(23,620), 14:(23,691)})
            verify_anchors(data['detail'], {5:(45,240), 6:(60,254), 7:(60,310), 8:(60,365), 9:(60,445),
                                            12:(45,537), 13:(45,586), 15:(23,672), 16:(23,722)})
        return
    console, actor, sid, _ = saved_source(production_console, tmp_path)
    scope = dict(actor_id=actor, snapshot_id=sid)
    app = production_app(console)
    client = regression.login(app)
    url = finish.url(sid, overview='true', finish='true')
    page = client.get(url)
    assert page.status_code == 200 and 'Het vastgelegde kennisobject is gereed' in page.text
    form = Forms(page).fields
    assert form['finish'] == 'true' and form['overview_hash'] == build.overview(console, **scope)['overview_hash']
    assert not regression.attempts(console, sid)
    if criterion == 'AF11':
        def unavailable(*args, **kwargs):
            raise ConsoleError('annotation_overview_stale')

        with monkeypatch.context() as patch:
            patch.setattr(build, 'overview', unavailable)
            failure = client.get(url)
            assert failure.status_code == 503 and 'Opnieuw proberen' in failure.text
            assert 'command_id' not in Forms(failure).fields
        colleague = regression.login(app)
        change = regression.withdraw(reader.cards(console, **scope, selection=True), 0)
        assert colleague.post('/annotations/api', json=change).status_code == 200
        stale = client.post('/annotations/finalize', data=form)
        assert 'De selectie is gewijzigd' in stale.text and 'geen kennisobjecten vastgelegd' in stale.text
        assert 'command_id' not in Forms(stale).fields and not regression.attempts(console, sid)
    if criterion == 'AF12':
        assert 'Controleer sectie' not in page.text
        result = client.post('/annotations/coverage', data=dict(document=sid, basis=form['basis'],
                                                               finish='true', scope='full'))
        coverage = build.overview(console, **scope, include_coverage=True)['section_coverage']
        section, = coverage['sections']
        assert 'Controleer sectie Hele document' in result.text
        assert any(link.endswith('#'+section['block_id']) for link in Forms(result).links)
        assert 'command_id' not in Forms(result).fields
    if criterion == 'AF13':
        resume = next(link for link in Forms(page).links if 'view=source' in link)
        assert client.get(resume).status_code == 200 and not regression.attempts(console, sid)

        def submit(session):
            result = session.post('/annotations/finalize', data=form, follow_redirects=False)
            assert result.status_code == 303
            return result.headers['location']

        with ThreadPoolExecutor(2) as pool:
            links = list(pool.map(submit, [client, regression.login(app)]))
        assert links[0] == links[1] == submit(client)
        assert len(regression.attempts(console, sid)) == 1
    if criterion == 'AF15':
        console.create_account(username='outside', password='outside-secret', roles=('reviewer',))
        outsider = regression.login(app, 'outside', 'outside-secret')
        assert outsider.get(url).status_code == 403
        assert outsider.post('/annotations/finalize', data=form).status_code == 403
        execute_build(console, actor, sid)
        built = client.get(url)
        assert 'command_id' not in Forms(built).fields and 'gebouwd' in built.text
        regression.test_preserve_history_review_and_other_profiles(partial(production_console, isolated=True), production_app,
                                                                   tmp_path/'review', monkeypatch)


def test_finish_links_only_restore_a_valid_source_range():
    blocks = [dict(block_id='known', text='ABCDE')]
    assert finish.return_position(blocks, dict(block='other')) == {}
    for start, end in [('0', '6'), ('2', '1'), ('1', '1'), ('" & <', '3')]:
        assert finish.return_position(blocks, dict(block='known', start=start, end=end)) == {'block': 'known'}
    assert finish.return_position(blocks, dict(block='known', start='0', end='5')) == {
        'block': 'known', 'start': 0, 'end': 5}
