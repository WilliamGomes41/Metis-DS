"""#1258: Toepassing proposals keep only exact source ranges and never store anything.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: opslag concurrent stale recovery
"""
from functools import partial
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_application_proposal_v1 as proposals
from src.vorming import human_annotation_suggestion_v1 as meaning
from src.vorming import human_annotation_v1 as annotation
from tests.test_annotation_suggestions import configure, provider
from tests.test_human_annotation_postgres import anchor, command, source


def _blocks():
    return [{'block_id': 'a', 'text': 'Controleer de huid dagelijks.', 'start': 0},
            {'block_id': 'b', 'text': 'Dit geldt voor patiënten in de thuiszorg en patiënten thuis.', 'start': 0},
            {'block_id': 'c', 'text': 'Alleen bij jeuk.', 'start': 0}]


def test_window_stays_in_the_focus_section():
    blocks = [dict(block_id=str(i), text='tekst', section_path=[s]) for i, s in enumerate('AABBBBA')]
    assert [b['block_id'] for b in proposals.window(blocks, '3')] == ['2', '3', '4', '5']
    with pytest.raises(ConsoleError):
        proposals.window(blocks, 'missing')


def test_window_always_keeps_a_long_focus_block():
    blocks = [dict(block_id='before', text='x' * 11000, section_path=['A']),
              dict(block_id='focus', text='y' * 13000, section_path=['A']),
              dict(block_id='after', text='z', section_path=['A'])]
    assert [b['block_id'] for b in proposals.window(blocks, 'focus')] == ['focus']
    blocks[1]['text'] = 'y' * 500
    assert [b['block_id'] for b in proposals.window(blocks, 'focus')] == ['before', 'focus', 'after']


def test_proposals_past_the_cap_count_as_dropped():
    text = ' '.join(f'regel{i:02d}' for i in range(20))
    block = [{'block_id': 'b', 'text': text, 'start': 0}]
    raw = {'proposals': [{'role': 'context', 'block_id': 'b', 'quote': f'regel{i:02d}'} for i in range(20)]}
    kept, dropped = proposals.bind(raw, block, [])
    assert len(kept) == proposals.MAX_PROPOSALS and dropped == 20 - proposals.MAX_PROPOSALS


def test_bind_keeps_exact_unique_quotes_only():
    raw = {'proposals': [
        {'role': 'population', 'block_id': 'b', 'quote': 'patiënten in de thuiszorg'},
        {'role': 'condition', 'block_id': 'c', 'quote': 'Alleen bij jeuk.'},
        {'role': 'scope', 'block_id': 'b', 'quote': 'Niet in de bron.'},          # invented
        {'role': 'population', 'block_id': 'b', 'quote': 'patiënten'},            # ambiguous
        {'role': 'context', 'block_id': 'a', 'quote': 'Controleer de huid'},      # the statement itself
        {'role': 'evidence', 'block_id': 'zz', 'quote': 'Alleen bij jeuk.'},      # unknown block
        {'role': 'actor', 'block_id': 'c', 'quote': 'jeuk'},                      # not a Toepassing row
    ]}
    taken = [{'block_id': 'a', 'start': 0, 'end': 29}]
    kept, dropped = proposals.bind(raw, _blocks(), taken)
    assert [(p['role'], p['quote']) for p in kept] == [('population', 'patiënten in de thuiszorg'),
                                                       ('condition', 'Alleen bij jeuk.')]
    assert kept[0]['block_id'] == 'b' and kept[0]['start'] == 15 and kept[0]['end'] == 40
    assert dropped == 5


def test_bind_never_proposes_overlapping_ranges_twice():
    raw = {'proposals': [{'role': 'condition', 'block_id': 'c', 'quote': 'Alleen bij jeuk.'},
                         {'role': 'exception', 'block_id': 'c', 'quote': 'bij jeuk.'}]}
    kept, dropped = proposals.bind(raw, _blocks(), [])
    assert [p['role'] for p in kept] == ['condition'] and dropped == 1


def test_bind_refuses_a_malformed_answer():
    with pytest.raises(ConsoleError):
        proposals.bind({'ranges': []}, _blocks(), [])


def test_answers_are_counts_per_row_without_text(monkeypatch):
    recorded = []
    monkeypatch.setattr('src.telemetry.hub.record_event', lambda event, **fields: recorded.append((event, fields)))
    counts = proposals.record_answers({'accepted': {'population': 1}, 'declined': {'evidence': 2}})
    assert counts['accepted']['population'] == 1 and counts['declined']['evidence'] == 2
    assert recorded[0][0] == 'annotation_application_proposal_answered'
    for bad in ({'accepted': {'quote': 1}, 'declined': {}}, {'accepted': {'population': 'x'}, 'declined': {}},
                {'accepted': {'population': 99}, 'declined': {}}, {'accepted': {}}):
        with pytest.raises(ConsoleError):
            proposals.record_answers(bad)


def test_recommendation_local_rows_keep_literals_and_stop_at_another_statement():
    texts = [
        'Controleer de huid dagelijks.', 'Dit geldt voor patiënten in de thuiszorg.',
        'Setting: wijkverpleging.', 'Situatie: bij het eerste contact.',
        'Alleen bij jeuk.', 'Dit blijkt uit het onderzoek.',
        'Bespreek het zorgplan.', 'Alleen bij pijn.',
    ]
    blocks = [dict(block_id=str(i), text=text, start=0) for i, text in enumerate(texts)]
    core = {'block_id': '0', 'start': 0, 'end': len(texts[0]), 'role': 'core'}
    def read_fields(ranges):
        return [row for task in proposals.card_tasks('recommendation')
                for row in proposals.adjacent_rows(blocks, ranges, 'recommendation', task)[0]]

    result = read_fields([core])
    assert [(p['task'], p['role'], p['quote']) for p in result] == [
        ('K01', 'population', 'patiënten in de thuiszorg'),
        ('K02', 'scope', texts[2]), ('K03', 'scope', texts[3]),
        ('K04', 'condition', texts[4]), ('K10', 'evidence', texts[5]),
    ]
    for p in result:
        assert texts[int(p['block_id'])][p['start']:p['end']] == p['quote']
    linked = {**result[0], 'role': 'context'}
    repeated = read_fields([core, linked])
    assert repeated == result[1:]


@pytest.mark.parametrize('other_section', [True, False])
def test_incomplete_core_window_never_links_the_first_fragments_neighbours(other_section):
    blocks = _blocks()
    blocks[1]['text'] = 'Alleen bij jeuk.'
    if not other_section:
        blocks.extend(dict(block_id=str(i), text='Tekst.') for i in range(10))
    blocks.append(dict(block_id='last', text='En droog goed af.', section_path=['B'] if other_section else None))
    core = [{'role': 'core', 'block_id': b['block_id'], 'start': 0, 'end': len(b['text'])}
            for b in (blocks[0], blocks[-1])]
    window = proposals.window(blocks, 'a')
    assert proposals.adjacent_rows(window, core[:1], 'recommendation', 'K04')[0]
    assert proposals.adjacent_rows(window, core, 'recommendation', 'K04') == ([], 0)


def test_application_rows_must_belong_to_the_selected_statement_even_within_one_block():
    blocks = _blocks()
    core = {'role': 'core', 'block_id': 'a', 'start': 0, 'end': len(blocks[0]['text'])}
    blocks[0]['text'] += ' Breng een zalf aan.'
    blocks[1]['text'] = 'Alleen bij ernstige klachten.'
    for task in proposals.card_tasks('recommendation'):
        assert proposals.adjacent_rows(blocks, [core], 'recommendation', task) == ([], 0)


@pytest.mark.parametrize('other', [
    'Dit geldt voor verpleegkundigen.', 'Dit geldt niet voor kinderen.',
    'Alleen bij jeuk. Geef dan een andere behandeling.', 'Bewijskracht: sterk.',
    'Deskundigenoordeel: dit is wenselijk.', 'Afbakening: kinderen.',
    'Setting: -', 'Voorwaarde: jeuk\nGebruik een zalf.',
])
def test_recommendation_ignores_unclear_or_unrelated_rows(other):
    blocks = _blocks()
    blocks[1]['text'] = other
    core = {'block_id': 'a', 'start': 0, 'end': len(blocks[0]['text']), 'role': 'core'}
    for task in proposals.card_tasks('recommendation'):
        assert proposals.adjacent_rows(blocks, [core], 'recommendation', task) == ([], 0)


def test_definition_requires_an_explicit_link_to_the_literal_term_in_the_same_section():
    texts = [
        'A+B', 'Een combinatie van verschijnselen.', 'Setting: wijkverpleging.',
        'Voorwaarde: pijn.', 'Afbakening: alleen pijn.', 'Afbakening van AAAB: pijn.',
        'Onder A+B vallen uitsluitend pijnklachten. Gebruik een zalf.',
        'Onder A+B vallen uitsluitend pijnklachten.', 'Uitsluitingscriteria voor A+B: koorts.',
        'Onderscheidend kenmerk van A+B: jeuk.', 'Afbakening van A+B: al gekoppeld.',
        'Afbakening van A+B: andere sectie.',
    ]
    blocks = [dict(block_id=str(i), text=text, section_path=['A']) for i, text in enumerate(texts)]
    blocks[-1]['section_path'] = ['B']
    ranges = [dict(block_id=str(i), start=0, end=len(texts[i]), role=role)
              for i, role in [(0, 'core'), (1, 'core'), (10, 'context')]]
    rows, dropped = proposals.definition_rows(proposals.window(blocks, '1'), ranges, 'A+B')
    assert rows == [dict(block_id=str(i), start=0, end=len(texts[i]), quote=texts[i],
                         task='K11', role='condition') for i in (7, 8, 9)]
    assert dropped == 1


@pytest.mark.parametrize('row', [
    'Onder huidletsel vallen uitsluitend open wonden.',
    'Onder huidletsel valt geen intacte blaar.',
    'Insluitingscriteria voor huidletsel: een open wond.',
    'Onderscheidend criterium voor huidletsel: een open wond.',
])
def test_definition_without_its_own_boundary_stays_empty(row):
    blocks = [{'block_id': 'a', 'text': row, 'start': 0}]
    assert proposals.definition_rows(blocks, [], 'Huidletsel')[0][0]['quote'] == row
    assert proposals.definition_rows(blocks, [], 'Huid') == ([], 0)
    assert proposals.definition_rows(_blocks(), [], 'Huidletsel') == ([], 0)


@pytest.mark.parametrize('case', ['unbound', 'term_only', 'outside_core', 'linked', 'in_core'])
def test_definition_does_not_open_a_window_without_an_actionable_boundary(monkeypatch, case):
    core = dict(role='core', block_id='a', start=3, end=23, quote='Koorts is verhoging.')
    fields = {'defined_term': {'span': dict(block_id='a', start=3, end=9)},
              'definiens_span': {'span': dict(block_id='a', start=13, end=23)}}
    entry = dict(status='draft', ranges=[core], field_evidence=fields)
    if case == 'unbound':
        del entry['field_evidence']
    elif case == 'term_only':
        fields['definiens_span']['span'] = None
    elif case == 'outside_core':
        fields['defined_term']['span']['start'] = 0
    elif case == 'linked':
        entry['ranges'].append(dict(role='condition', block_id='b', start=0, end=6))
    else:
        fields['condition_span'] = {'span': fields['definiens_span']['span']}
    request = dict(snapshot_id='snap', question='definition', task='K11', annotation_id='id', revision=1,
                   basis=dict.fromkeys(meaning.BASIS, 1))
    monkeypatch.setattr(meaning, 'read_card', lambda *args: ({}, entry))
    monkeypatch.setattr(meaning.editor, 'basis', lambda *args, **kwargs: dict(request['basis'], revision=1))
    monkeypatch.setattr(proposals.fields, 'read_source', lambda *args: pytest.fail('unexpected window'))
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model request'))
    assert proposals.suggest(None, actor_id='owner', request=request)['proposals'] == []


def test_application_request_is_local_read_only_and_bound_to_stored_question(
        production_console, production_app, tmp_path, monkeypatch):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    cmd = command(view, ranges=[anchor(view, 'Controleer')])
    annotation.save(console, actor_id=actor, **cmd)
    before = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    body = dict(snapshot_id=sid, annotation_id=cmd['annotation_id'], revision=1,
                question='recommendation', task='K04', basis={k: before[k] for k in meaning.BASIS})
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model request'))
    client = TestClient(production_app(console), base_url='https://testserver')
    client.post('/login', data={'username': 'annotator', 'password': 'annotation-secret'})
    path = '/annotations/application-proposal'
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    condition = anchor(before, 'Alleen bij klachten.')
    assert result['proposals'] == [{**{k: condition[k] for k in ('block_id', 'start', 'end', 'quote')},
                                    'role': 'condition', 'task': 'K04'}]
    assert result['basis'] == body['basis'] and result['revision'] == 1
    assert client.post(path, json=body).json() == result
    assert client.post(path, json={**body, 'revision': 2}).status_code == 409
    for invalid in [None, 'definition', '']:
        assert client.post(path, json={**body, 'question': invalid}).status_code == 422
    assert annotation.overview(console, actor_id=actor, snapshot_id=sid) == before


def test_updated_card_rejects_late_application_rows_and_still_supports_legacy_request(
        production_console, tmp_path, monkeypatch):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    cmd = command(view, ranges=[anchor(view, 'Controleer')])
    annotation.save(console, actor_id=actor, **cmd)

    def request(revision):
        state = annotation.overview(console, actor_id=actor, snapshot_id=sid)
        return dict(snapshot_id=sid, annotation_id=cmd['annotation_id'], revision=revision,
                    basis={k: state[k] for k in meaning.BASIS})

    initial = request(1)
    derive = proposals.adjacent_rows

    def change_question(blocks, ranges, kind, task):
        rows = derive(blocks, ranges, kind, task)
        assert rows[0]
        update = dict(cmd, command_id=str(uuid4()), expected_revision=1,
                      expected_generation=initial['basis']['generation'],
                      selection={**cmd['selection'], 'object_type': 'definition'})
        annotation.save(console, actor_id=actor, **update)
        return rows

    monkeypatch.setattr(proposals, 'adjacent_rows', change_question)
    with pytest.raises(ConsoleError, match='annotation_suggestion_stale'):
        proposals.suggest(console, actor_id=actor, request=dict(initial, question='recommendation', task='K04'))
    current = request(2)
    with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
        proposals.suggest(console, actor_id=actor, request=dict(current, question='recommendation', task='K04'))
    configure(monkeypatch)
    calls = []

    def transport(url, headers, body, limits):
        calls.append(body['text']['format']['name'])
        return provider({'proposals': [item]})

    monkeypatch.setattr(meaning, 'logged_post_json', transport)
    item = anchor(view, 'Alleen bij klachten.', role='condition')
    with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
        proposals.suggest(console, actor_id=actor, request=current)
    assert calls == []
    saved = annotation.overview(console, actor_id=actor, snapshot_id=sid)['entries'][0]
    assert saved['object_type'] == 'definition' and saved['revision'] == 2

    # The same legacy input shape is still valid for an article.
    console, actor, _, sid, view, _ = source(partial(production_console, isolated=True),
                                             tmp_path / 'article', profile='artikel')
    cmd = command(view, ranges=[anchor(view, 'Controleer')])
    cmd['selection']['object_type'] = 'definition'
    annotation.save(console, actor_id=actor, **cmd)
    before = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    item = anchor(view, 'Alleen bij klachten.', role='condition')
    result = proposals.suggest(console, actor_id=actor, request=request(1))
    assert calls == ['application_proposal']
    assert result['proposals'] == [{k: item[k] for k in ('block_id', 'start', 'end', 'role', 'quote')}]
    assert annotation.overview(console, actor_id=actor, snapshot_id=sid) == before
