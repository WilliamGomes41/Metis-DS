"""Review navigation and labels are inputs to the renderer.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from src.review import review_disposition_choices_ui_v1 as choices
from src.review.first_review_card_ui_v1 import _render_review_card
from tests.test_decision_graph_chain import _accounts, _console, ingest
from tests.test_formation_repair_workplace import form_data
from tests.test_review_direct_workspace_v1 import Console, client, document
from tests.test_v233_review_audit_regressions import review_system  # noqa: F401


class Controls(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = {}
        self.legends = []
        self.statuses = []
        self.options = {}
        self.current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('a', 'legend') or attrs.get('role') == 'status':
            self.current = (tag, attrs)
            self.label = ''
        if tag == 'input' and attrs.get('name') == 'suitability':
            assert attrs['type'] == 'radio'
            self.options[attrs['value']] = 'checked' in attrs

    def handle_data(self, data):
        if self.current:
            self.label += data

    def handle_endtag(self, tag):
        if self.current and tag == self.current[0]:
            _, attrs = self.current
            if tag == 'a':
                self.links[self.label.strip()] = attrs
            elif tag == 'legend':
                self.legends.append(self.label.strip())
            else:
                self.statuses.append(self.label.strip())
            self.current = None


def test_question_is_independent_of_default_copy(review_system, monkeypatch):
    console, _, sid, _, ids = review_system
    objects = console.snapshot_objects(sid)
    obj = next(row for row in objects if row['object_id'] == ids[0])
    question = 'Zelfstandig <bruikbaar> & volledig?'
    monkeypatch.setattr(choices, 'SUITABILITY_QUESTION', question)
    default = Controls(choices.suitability_choices_html('mist_context'))
    card = Controls(_render_review_card(console, sid, obj, objects, 'richtlijn',
                                        {'suitability': 'mist_context'}, ''))
    assert default.legends == [question]
    assert 'Is dit toepasbaar?' in card.legends and question not in card.legends
    assert default.options == card.options == {
        value: value == 'mist_context' for value in choices.SUITABILITY_VALUES
    }


def test_workboard_preserves_context_and_manage_link(review_system):
    title = 'Huid & <zorg>'
    console = Console(documents=[(str(i), document(f'{title} {i}')) for i in range(26)])
    console.list_document_cards = console.list_envelopes
    board = client(console)
    for work in ('mine', 'all'):
        filters = {'q': title, 'theme': 'Test', 'work': work}
        first = board.get('/review', params=filters)
        assert first.status_code == 200
        link = Controls(first.text).links['Volgende']['href']
        assert parse_qs(urlsplit(link).query) == {k: [v] for k, v in dict(filters, page='2').items()}
        assert 'Vorige' in Controls(board.get(link).text).links

    _, http, sid, _, _ = review_system
    params = {'document': sid, 'q': title, 'theme': 'begrippen', 'page': '2'}
    room = http.get('/review', params=dict(params, task='inventory'))
    back = Controls(room.text).links['Terug naar documenten']['href']
    assert urlsplit(back).path == '/review'
    assert parse_qs(urlsplit(back).query) == {k: [v] for k, v in params.items()}
    trajectory = http.get('/review/trajectory', params={'document': sid})
    manage = Controls(trajectory.text).links['Deelnemers beheren']
    assert 'btn-secondary' in manage['class'].split()
    assert urlsplit(manage['href']).path == '/review/participants'
    assert parse_qs(urlsplit(manage['href']).query) == {'document': [sid]}


def test_graph_save_notice_only_on_success(tmp_path, production_console, production_app, monkeypatch):
    console = _console(tmp_path, production_console=production_console)
    sid = ingest(console, _accounts(console))['snapshot_id']
    http = TestClient(production_app(console))
    http.post('/login', data={'username': 'researcher.anne', 'password': 'anne-secret'})
    owner = http.get('/source-selection', params={'document': sid, 'task': 'graph'})
    notice = 'De beslisstructuur is opgeslagen. Beoordeel de huidige graaf in Review.'
    assert notice not in Controls(owner.text).statuses
    data = form_data(owner, '/review/decision-graph')
    data.update(action='graph', reason='Broncontrole')
    # The current annotation route refuses edits to the graph by hand.
    refused = http.post('/review/decision-graph', data=data)
    assert refused.status_code == 400
    assert notice not in Controls(refused.text).statuses

    # Exercise the successful manual editor redirect without writing an annotated graph.
    commands = []
    monkeypatch.setattr(console, 'update_decision_graph', lambda **command: commands.append(command))
    saved = http.post('/review/decision-graph', data=data)
    assert len(commands) == 1 and commands[0]['snapshot_id'] == sid
    assert saved.status_code == 200 and saved.history[0].status_code == 303
    assert Controls(saved.text).statuses.count(notice) == 1
