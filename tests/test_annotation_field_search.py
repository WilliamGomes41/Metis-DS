"""One independent field request per missing guideline field (MET-312).

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
"""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import annotation_field_search_v1 as fields
from src.vorming import human_annotation_application_proposal_v1 as application
from src.vorming import human_annotation_suggestion_v1 as meaning
from src.vorming import human_annotation_v1 as annotation
from tests.test_annotation_suggestions import configure, provider
from tests.test_human_annotation_postgres import anchor, command, source


def test_single_task_read_only_authorized_card(production_console, production_app, tmp_path, monkeypatch):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    cmd = command(view, ranges=[anchor(view, 'Controleer')])
    annotation.save(console, actor_id=actor, **cmd)
    before = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    body = {'snapshot_id': sid, 'annotation_id': cmd['annotation_id'], 'revision': 1,
                'question': 'recommendation', 'task': 'K04', 'basis': {k: before[k] for k in meaning.BASIS}}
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
    assert (result['task'], result['status'], result['revision'], result['basis']) == ('K04', 'found', 1, body['basis'])
    assert client.post(path, json=body).json() == result
    assert client.post(path, json={**body, 'revision': 2}).status_code == 409
    for invalid in [None, 'K11', 'K12', 'K13', '', ['K04']]:
        assert client.post(path, json={**body, 'task': invalid}).status_code == 422
    for bad in [{'question': 'definition'}, {'role': 'evidence'}, {'revision': True}]:
        assert client.post(path, json={**body, **bad}).status_code == 422
    assert annotation.overview(console, actor_id=actor, snapshot_id=sid) == before


def _rows(*texts, heading='Advies'):
    return [{'block_id': str(i), 'text': text, 'section_path': [heading]} for i, text in enumerate(texts)]


def _search(task, literal, *passages, kind='recommendation', **kwargs):
    local = _rows(literal, *passages)
    core = [{'block_id': '0', 'start': 0, 'end': len(literal), 'quote': literal, 'role': 'core',
                 'quote_sha256': 'private', 'relationship_id': 'private'}]
    return fields.search(task, core, local, [], kind=kind, **kwargs)


def _select_all(monkeypatch):
    calls = []
    configure(monkeypatch)

    def send(url, headers, payload, limits):
        assert limits.max_attempts == 1 and not payload['store']
        form = payload['text']['format']
        assert set(form['schema']['properties']) == {'status', 'numbers'}
        assert [row['role'] for row in payload['input']] == ['developer', 'user']
        data = json.loads(payload['input'][1]['content'])
        assert set(data) <= {'object_type', 'core', 'passages', 'confirmed'}
        assert all(set(anchor) == {'block_id', 'start', 'end', 'quote'} for anchor in data['core'])
        calls.append((form['name'], data))
        return provider({'status': 'found', 'numbers': [p['number'] for p in data['passages']]})

    monkeypatch.setattr(meaning, 'logged_post_json', send)
    return calls


# The model deliberately selects even misleading passages if we offer them.
# K07 is exercised below with the actual strength binder, never a provider.
_EXAMPLES = [
    ('K01', 'Deze aanbeveling geldt voor patiënten die thuis wonen.', 'De richtlijn is voor verpleegkundigen.'),
    ('K02', 'Dit advies geldt alleen in het verpleeghuis.', 'Het onderzoek vond plaats in de thuiszorg.'),
    ('K03', 'Doe dit bij het eerste contact.', 'De literatuurzoekactie vond in juni plaats.'),
    ('K04', 'Doe dit alleen als de deelnemer toestemming geeft.', 'De studie had als voorwaarde toestemming.'),
    ('K05', 'Een uitzondering geldt voor deelnemers met een digitale bevestiging.', 'Print geen formulier.'),
    ('K06', 'Dit geldt bij de combinatie van roodheid en jeuk.', 'Voor de studie golden de criteria koorts of pijn.'),
    ('K08', 'Alles afwegend adviseert de werkgroep deze controle.', 'De controle kost tijd.'),
    ('K09', 'De werkgroep weegt bij dit advies mee dat deelnemers de controle waarderen.', 'Men waardeert de koffie.'),
    ('K10', 'De studie waarop dit advies steunt vond minder fouten.', 'Een andere studie beschrijft het formulier.'),
    ('K11', 'Een mondeling verslag valt niet onder het begrip formulier.', 'Een enquête omvat geen interviews.'),
    ('K12', 'De bewijskracht voor minder fouten is laag volgens GRADE.', 'Sterkte van deze aanbeveling is sterk.'),
    ('K13', 'Volgens de deskundigen bevestigt praktijkervaring dit verband.', 'De studie vond minder fouten.'),
]


@pytest.mark.parametrize('task,good,misleading', _EXAMPLES)
def test_one_field_with_right_wrong_and_missing_passage(monkeypatch, task, good, misleading):
    calls = _select_all(monkeypatch)
    kind = {'K11': 'definition', 'K12': 'factual_finding', 'K13': 'factual_finding'}.get(task, 'recommendation')
    literal = {'recommendation': 'Controleer het formulier.', 'definition': 'Een formulier is een overzicht.',
               'factual_finding': 'Een kort formulier hangt samen met minder fouten.'}[kind]
    options = {'kind': kind, 'term': 'Een formulier' if task == 'K11' else None}
    status, actual = _search(task, literal, good, **options)
    assert status == 'found' and actual == [{'block_id': '1', 'start': 0, 'end': len(good), 'quote': good}]
    assert len(calls) <= 1
    if calls:
        (name, data), = calls
        assert name == 'annotation_' + task and data['object_type'] == kind
        assert [p['text'] for p in data['passages']] == [good]
    calls.clear()
    for wrong in (misleading, 'De tekst is in december bijgewerkt.'):
        assert _search(task, literal, wrong, **options) == ('empty', [])
    assert not calls


@pytest.mark.parametrize('task,good,wrong', [e for e in _EXAMPLES if e[0] in
                                            ('K01', 'K02', 'K03', 'K04', 'K05', 'K06', 'K10')])
def test_shared_tasks_can_search_a_finding_without_an_advice_prompt(monkeypatch, task, good, wrong):
    calls = _select_all(monkeypatch)
    quote = good.replace('Dit advies', 'Deze bevinding').replace('Deze aanbeveling', 'Deze bevinding')
    quote = quote.replace('dit advies', 'deze bevinding').replace('Doe dit', 'Dit geldt')
    literal = 'Een kort formulier hangt samen met minder fouten.'
    assert _search(task, literal, quote, kind='factual_finding')[1][0]['quote'] == quote
    assert _search(task, literal, wrong, kind='factual_finding') == ('empty', [])
    assert all(data['object_type'] == 'factual_finding' for _, data in calls)


def test_confirmed_population_local_setting_and_list_keep_their_own_meaning(monkeypatch):
    calls = _select_all(monkeypatch)
    core = 'Controleer het formulier.'
    confirmed = ['Deze richtlijn geldt voor volwassenen.']
    assert _search('K01', core, 'Deze aanbeveling geldt voor volwassenen.', confirmed=confirmed) == ('empty', [])
    assert _search('K01', 'Controleer bij volwassenen het formulier.',
                   'Deze aanbeveling geldt voor volwassenen.') == ('empty', [])
    assert not calls
    assert _search('K01', core, 'Deze aanbeveling geldt voor volwassenen met jeuk.', confirmed=confirmed)[1]
    assert _search('K02', core, 'Dit advies geldt alleen in het verpleeghuis.',
                   confirmed=['Deze richtlijn geldt in alle zorgdomeinen.'])[1]
    parts = ['Klinische criteria voor deze controle:', '• Roodheid en jeuk', '• Of pijn in combinatie met koorts.']
    status, rows = _search('K06', core, *parts, 'Doe iets anders.')
    assert status == 'found' and [r['quote'] for r in rows] == parts and not calls
    assert _search('K12', 'Er zijn minder fouten.', 'De bewijskracht voor sterfte is hoog.',
                   kind='factual_finding') == ('empty', [])


def test_existing_core_value_must_match_whole_words():
    core = [{'quote': 'De hoofdpijn is minder bij jongvolwassenen.'}]
    assert not fields.already_known('Pijn', [], core)
    assert not fields.already_known('Dit geldt voor volwassenen.', [], core)
    assert fields.already_known('Hoofdpijn', [], core)
    assert fields.already_known('Dit geldt voor jongvolwassenen.', [], core)


def test_finding_rejects_unrelated_or_conflicting_grades_before_model_selection(monkeypatch):
    calls = _select_all(monkeypatch)
    claim = 'De hoofdpijn neemt mogelijk af.'
    options = {'kind': 'factual_finding'}
    for wrong in ('Bewijskracht voor pijn (GRADE): matig.', 'Sterk geadviseerd volgens GRADE.',
                  'Volgens GRADE sterk ontraden.', 'Kwaliteit van het bewijs voor jeuk: hoog.'):
        assert _search('K12', claim, wrong, **options) == ('empty', [])
    assert _search('K13', claim, 'Volgens de werkgroep blijft het effect op pijn onzeker.',
                   **options) == ('empty', [])
    assert _search('K12', claim, 'Een tweede uitkomst is de slaap.', 'GRADE hoog.',
                   **options) == ('empty', [])
    assert _search('K12', claim, 'Bewijskracht voor hoofdpijn: laag.',
                   'Bewijskracht voor hoofdpijn: hoog.', **options) == ('uncertain', [])
    assert not calls


@pytest.mark.parametrize('answer', [
    {'numbers': [True], 'status': 'found'}, {'numbers': [-1], 'status': 'found'},
    {'numbers': [0, 1], 'status': 'found'}, {'numbers': [], 'status': 'uncertain'},
])
def test_field_provider_cannot_select_an_unknown_or_unoffered_passage(monkeypatch, answer):
    configure(monkeypatch)
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: provider(answer))
    assert _search('K08', 'Doe dit.', 'Alles afwegend weegt de winst zwaarder.') == ('uncertain', [])


def _prepared(production_console, tmp_path, content, *, question='recommendation', core='Controleer het formulier.'):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='synthetic-key', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reviewer', password='synthetic-key', roles=('reviewer',))['account_id']
    sid = console.receive_source(actor_id=actor, filename='zoeker.html', content_type='text/html',
        data=f'<html><body>{content}</body></html>'.encode(), ingest_kind='new', title='Gerichte veldproef',
        version='1', date='2026-07-01', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer])['snapshot_id']
    view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
    cmd = command(view, ranges=[anchor(view, core)])
    cmd['selection']['object_type'] = question
    annotation.save(console, actor_id=actor, **cmd)
    saved = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    body = {'snapshot_id': sid, 'annotation_id': cmd['annotation_id'], 'revision': 1,
                'question': question, 'basis': {k: saved[k] for k in meaning.BASIS}}
    return console, actor, saved, body, cmd


def test_finding_tasks_use_only_matching_outcomes_and_leave_the_card_unchanged(
        production_console, production_app, tmp_path, monkeypatch):
    calls = _select_all(monkeypatch)
    claim = 'De pijn is mogelijk lager met wondgel dan met droog verband.'
    expected = {
        'K01': ('population', 'volwassenen'),
        'K02': ('scope', 'Setting: In de thuiszorg.'),
        'K03': ('scope', 'Situatie: Tijdens de ochtendronde.'),
        'K04': ('condition', 'Voorwaarde: toestemming.'),
        'K05': ('exception', 'Uitzondering: spoed.'),
        'K10': ('evidence', 'Dit blijkt uit het onderzoek.'),
        'K06': ('context', 'Klinische criteria: roodheid en zwelling.'),
        'K12': ('evidence', 'Bewijskracht voor pijn volgens GRADE: laag.'),
        'K13': ('evidence', 'Volgens de werkgroep blijft het effect op pijn onzeker.'),
    }
    passages = [claim, 'Dit geldt voor volwassenen.', *[quote for _, quote in list(expected.values())[1:]],
                'Bewijskracht voor jeuk volgens GRADE: hoog.', 'Sterk ontraden volgens GRADE.',
                'Volgens de werkgroep blijft het effect op jeuk onzeker.']
    console, actor, view, request, _ = _prepared(
        production_console, tmp_path, ''.join(f'<p>{text}</p>' for text in passages),
        question='factual_finding', core=claim)
    path = '/annotations/application-proposal'
    with TestClient(production_app(console), base_url='https://testserver') as client:
        client.post('/login', data={'username': 'annotator', 'password': 'synthetic-key'})
        for task, (role, quote) in expected.items():
            calls.clear()
            response = client.post(path, json=dict(request, task=task))
            assert response.status_code == 200, response.text
            result = response.json()
            block = next(b for b in view['blocks'] if quote in b['text'])
            start = block['text'].index(quote)
            assert result['status'] == 'found', task
            assert result['proposals'] == [{'task': task, 'role': role, 'quote': quote, 'block_id': block['block_id'],
                                                'start': start, 'end': start + len(quote)}]
            assert len(calls) <= 1
            if calls:
                (name, data), = calls
                assert name == 'annotation_' + task and data['object_type'] == request['question']
                assert [p['text'] for p in data['passages']] == [quote]
        calls.clear()
        for task in ('K07', 'K08', 'K09', 'K11'):
            assert client.post(path, json=dict(request, task=task)).status_code == 422
        assert not calls
    assert annotation.overview(console, actor_id=actor, snapshot_id=request['snapshot_id']) == view


_CRITERIA = ['Klinische criteria voor deze controle:', '• Roodheid en jeuk', '• Of pijn in combinatie met koorts.']


def _criteria_model(monkeypatch, answer):
    configure(monkeypatch)
    calls = []

    def select(url, headers, payload, limits):
        assert payload['text']['format']['name'] == 'annotation_K06' and limits.max_attempts == 1
        calls.append(json.loads(payload['input'][1]['content'])['passages'])
        return provider(answer)

    monkeypatch.setattr(meaning, 'logged_post_json', select)
    return calls


def _related_criteria(parts):
    claim = 'Controleer het formulier.'
    rows = _rows(claim, *parts, heading='Klinische criteria')
    core = [{'block_id': '0', 'start': 0, 'end': len(claim), 'quote': claim}]
    return fields.search('K06', core, rows[:1], rows[1:], kind='recommendation')


@pytest.mark.parametrize('answer,expected', [
    ({'numbers': [0], 'status': 'found'}, 'found'),
    ({'numbers': [], 'status': 'not_found'}, 'empty'),
    ({'numbers': [], 'status': 'uncertain'}, 'uncertain'),
])
def test_related_criteria_are_one_choice_per_list_and_expand_only_after_selection(monkeypatch, answer, expected):
    calls = _criteria_model(monkeypatch, answer)
    other = ['Klinische criteria voor de vervolgcontrole:', '1. Roodheid', '2. En koorts.']
    status, proposals = _related_criteria([*_CRITERIA, *other])
    assert calls == [[{'number': i, 'heading': 'Klinische criteria', 'text': '\n'.join(parts)}
                      for i, parts in enumerate((_CRITERIA, other))]]
    assert status == expected
    selected = _CRITERIA if expected == 'found' else []
    assert proposals == [{'block_id': str(i), 'start': 0, 'end': len(text), 'quote': text}
                         for i, text in enumerate(selected, start=1)]


@pytest.mark.parametrize('items', [
    [],
    ['1. Roodheid', '3. Of koorts.'],
    ['1. Roodheid en', 'koorts.', '2. Of jeuk.'],
    ['• Roodheid'] * fields.document.MAX_RESULTS,
    ['• ' + 'x' * fields.document.MAX_CHARS, '• En koorts.'],
])
def test_related_criteria_without_a_complete_bounded_list_are_uncertain(monkeypatch, items):
    calls = _criteria_model(monkeypatch, {'numbers': [0], 'status': 'found'})
    assert _related_criteria([_CRITERIA[0], *items]) == ('uncertain', [])
    assert not calls


def test_detached_criterion_cannot_be_chosen_without_its_intro(monkeypatch):
    calls = _criteria_model(monkeypatch, {'numbers': [0], 'status': 'found'})
    assert _related_criteria([_CRITERIA[-1]]) == ('uncertain', [])
    assert not calls


def test_related_criteria_never_truncate_after_expanding_selected_groups(monkeypatch):
    calls = _criteria_model(monkeypatch, {'numbers': [0, 1], 'status': 'found'})
    items = [f'{i}. Kenmerk {i}' for i in range(1, fields.document.MAX_RESULTS // 2 + 1)]
    parts = [_CRITERIA[0], *items, 'Klinische criteria voor de vervolgcontrole:', *items]
    assert _related_criteria(parts) == ('uncertain', [])
    [choices] = calls
    assert len(choices) == 2


def test_related_criteria_http_keeps_source_order_and_module_boundary(
        production_console, production_app, tmp_path, monkeypatch):
    calls = _criteria_model(monkeypatch, {'numbers': [0], 'status': 'found'})
    content = ('<h1>Module A</h1><h2>Aanbevelingen</h2><p>Controleer het formulier.</p>'
               '<h2>Klinische criteria</h2>' + ''.join(f'<p>{text}</p>' for text in _CRITERIA) +
               '<h1>Module B</h1><h2>Klinische criteria</h2>'
               '<p>Klinische criteria voor een andere controle:</p><p>• Hoesten</p><p>• En koorts.</p>')
    console, actor, view, request, _ = _prepared(production_console, tmp_path, content)
    with TestClient(production_app(console), base_url='https://testserver') as client:
        client.post('/login', data={'username': 'annotator', 'password': 'synthetic-key'})
        response = client.post('/annotations/application-proposal', json=dict(request, task='K06'))
    assert response.status_code == 200, response.text
    assert calls == [[{'number': 0, 'heading': 'Klinische criteria', 'text': '\n'.join(_CRITERIA)}]]
    result = response.json()
    assert result['status'] == 'found'
    assert result['proposals'] == [
        {'task': 'K06', 'role': 'context', 'block_id': anchor(view, text)['block_id'], 'start': 0, 'end': len(text), 'quote': text}
        for text in _CRITERIA]
    assert annotation.overview(console, actor_id=actor, snapshot_id=request['snapshot_id']) == view


def test_criteria_list_is_complete_or_uncertain_across_source_window_edge(production_console, tmp_path, monkeypatch):
    parts = _CRITERIA
    content = '<p>Controleer het formulier.</p>' + ''.join(f'<p>{text}</p>' for text in [*parts, 'Slot.'])
    console, actor, view, request, _ = _prepared(production_console, tmp_path, content)
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model request'))
    for size in (1, 2, 3):
        monkeypatch.setattr(fields.source, 'SIZE', size)
        reply = application.suggest(console, actor_id=actor, request=dict(request, task='K06'))
        if size < len(parts):
            assert reply['status'] == 'uncertain' and not reply['proposals']
        else:
            assert reply['status'] == 'found'
            assert reply['proposals'] == [
                {'task': 'K06', 'role': 'context', 'block_id': anchor(view, text)['block_id'], 'start': 0, 'end': len(text), 'quote': text}
                for text in parts]


def test_bound_strength_label_belongs_only_to_the_right_adjacent_statement(production_console, tmp_path, monkeypatch):
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model request'))
    texts = ['Controleer het formulier.', 'Sterkte van deze aanbeveling is sterk.', 'Controleer de meting.',
             'De bewijskracht van de studie is laag volgens GRADE.', 'Controleer de huid.',
             'Bespreek het advies.', 'Zwakke aanbeveling.', 'Controleer de uitslag.']
    console, actor, view, request, cmd = _prepared(production_console, tmp_path, ''.join(f'<p>{t}</p>' for t in texts))
    task = dict(request, task='K07')
    result = application.suggest(console, actor_id=actor, request=task)
    actual, = result['proposals']
    assert (actual['role'], actual['quote'], actual['task']) == ('strength_label', texts[1], 'K07')
    for index in (2, 4, 7):
        cmd = command(view, ranges=[anchor(view, texts[index])])
        annotation.save(console, actor_id=actor, **cmd)
        view = annotation.overview(console, actor_id=actor, snapshot_id=request['snapshot_id'])
        query = dict(task, annotation_id=cmd['annotation_id'], basis={k: view[k] for k in meaning.BASIS})
        assert application.suggest(console, actor_id=actor, request=query)['status'] == 'empty'


def test_relevant_sibling_section_only_in_this_module(production_console, tmp_path, monkeypatch):
    calls = _select_all(monkeypatch)
    right = 'Alles afwegend geeft deze controle de doorslag.'
    body = ('<h1>Module A</h1><h2>Aanbeveling</h2><p>Controleer het formulier.</p>'
            '<h2>Overwegingen</h2><p>De kosten zijn laag.</p>' + '<p>Overige tekst.</p>' * 30 +
            f'<h2>Rationale</h2><p>{right}</p><h1>Module B</h1><h2>Rationale</h2>'
            '<p>Alles afwegend wegen andere belangen zwaarder.</p>')
    console, actor, view, request, _ = _prepared(production_console, tmp_path, body)
    result = application.suggest(console, actor_id=actor, request=dict(request, task='K08'))
    assert [row['quote'] for row in result['proposals']] == [right]
    (name, data), = calls
    assert name == 'annotation_K08' and [r['text'] for r in data['passages']] == [right]
    assert annotation.overview(console, actor_id=actor, snapshot_id=request['snapshot_id']) == view


@pytest.mark.parametrize('change', ['K04', 'K08', 'core', 'rights'])
def test_delayed_field_survives_only_an_unrelated_change(production_console, tmp_path, monkeypatch, change):
    configure(monkeypatch)
    shared = 'Rationale: Doe dit alleen bij jeuk.'
    content = f'<p>Controleer het formulier.</p><p>Setting: Thuiszorg.</p><p>{shared}</p>'
    console, actor, view, request, cmd = _prepared(production_console, tmp_path, content)
    running, release = Event(), Event()
    calls = []

    def transport(url, headers, payload, limits):
        name = payload['text']['format']['name']
        calls.append(name)
        data = json.loads(payload['input'][1]['content'])
        assert [p['text'] for p in data['passages']] == [shared]
        if name == 'annotation_K08':
            running.set()
            assert release.wait(25)
        elif calls.count('annotation_K04') == 1:
            raise ConsoleError('pre_review_llm_connection_timeout')
        return provider({'numbers': [0, 0], 'status': 'found'})

    def send(task, query=request):
        return application.suggest(console, actor_id=actor, request=dict(query, task=task))

    monkeypatch.setattr(meaning, 'logged_post_json', transport)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(send, 'K08')
        try:
            assert running.wait(10)
            with pytest.raises(ConsoleError, match='pre_review_llm_connection_timeout'):
                send('K04')
            assert send('K04')['proposals'][0]['quote'] == shared
            assert not future.done()
            if change == 'rights':
                console.workflow_identity_store.update_roles(actor, ['publisher'])
            else:
                role = {'K04': 'condition', 'K08': 'evidence', 'core': 'core'}[change]
                value = anchor(view, shared, role=role, function='explains' if role == 'evidence' else None)
                if role != 'core':
                    value['tasks'] = [change]
                cmd['selection']['ranges'].append(value)
                cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=view['generation'])
                receipt = annotation.save(console, actor_id=actor, **cmd)
                if change != 'core':
                    newer = dict(request, revision=receipt['revision'],
                                 basis=dict(request['basis'], generation=receipt['generation']))
                    assert send(change, newer)['status'] == 'empty'
        finally:
            release.set()
        if change == 'K04':
            answer = future.result(timeout=10)
            assert answer['revision'] == request['revision'] and answer['basis'] == request['basis']
            assert [(a['quote'], a['role']) for a in answer['proposals']] == [(shared, 'evidence')]
        else:
            error = 'researcher_role_required' if change == 'rights' else 'annotation_suggestion_stale'
            with pytest.raises(ConsoleError, match=error):
                future.result(timeout=10)
    assert calls == ['annotation_K08', 'annotation_K04', 'annotation_K04']
    if change != 'rights':
        current, = annotation.overview(console, actor_id=actor, snapshot_id=request['snapshot_id'])['entries']
        assert current['revision'] == 2 and current['ranges'][-1]['role'] == role


def test_task_answers_accept_counts_but_never_quotes_or_free_text(monkeypatch):
    log = []
    monkeypatch.setattr(application.hub, 'record_event', lambda name, **event: log.append((name, event)))
    body = {'accepted': {'strength_label': 1}, 'declined': {'evidence': 2},
            'tasks': {'K07': {'accepted': 1, 'declined': 0}, 'K09': {'accepted': 0, 'declined': 2}}}
    assert application.record_answers(body)['tasks'] == body['tasks']
    assert log[0][1]['tasks'] == body['tasks']
    for tasks in ({'K07': {'accepted': True, 'declined': 1}}, {'K09': {'text': 'private'}},
                  {'quote': {'accepted': 1, 'declined': 0}}, {'K07': 'private'}, None):
        with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
            application.record_answers(dict(body, tasks=tasks))
    assert len(log) == 1


@pytest.mark.parametrize('case', ['correct', 'duplicate_row', 'conflicting_row', 'duplicate_column',
                                  'different_outcome', 'recommendation', 'missing', 'merged'])
def test_finding_grade_follows_one_outcome_and_one_column(case):
    values = [
        ['Uitkomst', 'Bewijskracht', 'Sterktelabel'],
        ['Minder pijn', 'Laag', 'Sterk – voor'],
        ['Sterfte', 'Hoog', 'Zwak – tegen'],
    ]
    if case == 'duplicate_row':
        values.append(values[1])
    if case == 'conflicting_row':
        values[2][0] = values[1][0]
    if case == 'duplicate_column':
        values[0][2] = 'GRADE'
    if case == 'different_outcome':
        values[1][0] = 'Meer pijn'
    if case == 'recommendation':
        values[1][1] = 'Sterk – voor'
    cells, bindings, blocks = [], [], []
    for r, row in enumerate(values):
        for c, text in enumerate(row):
            fid = f'{r}-{c}'
            bindings.append({'item_ref': '#/tables/0', 'table_cell': len(cells), 'fragment_id': fid})
            cells.append({'text': text, 'start_row_offset_idx': r, 'start_col_offset_idx': c, 'row_span': 1, 'col_span': 1,
                              'column_header': r == 0, 'row_header': c == 0 and r > 0})
            blocks.append({'block_id': fid, 'text': text, 'source_fragment_ids': [fid]})
    if case == 'missing':
        blocks.pop(4)
    if case == 'merged':
        cells[4]['row_span'] = 2
    table = {'self_ref': '#/tables/0', 'data': {'table_cells': cells}}
    record = {'bindings': bindings, 'document': {'tables': [table]}}
    answer = fields.table_grade(record, blocks[::-1], [{'quote': 'De behandeling geeft minder pijn.'}])
    if case == 'correct':
        assert answer == ('found', [{'block_id': '1-1', 'start': 0, 'end': 4, 'quote': 'Laag'}])
    else:
        assert answer == ('uncertain', [])


def test_complete_fields_and_wrong_tasks_never_enter_source_search(production_console, tmp_path, monkeypatch):
    paragraphs = ['Controleer het formulier.', 'Dit geldt voor volwassenen.', 'Setting: In de thuiszorg.',
                  'Situatie: Tijdens de ochtendronde.', 'Voorwaarde: toestemming.', 'Uitzondering: spoed.',
                  'Klinische criteria: jeuk in combinatie met pijn.', 'Rationale: Dit maakt de zorg veiliger.',
                  'Overweging: Dit bespaart tijd.', 'Dit blijkt uit het onderzoek.']
    console, actor, view, request, cmd = _prepared(
        production_console, tmp_path, ''.join(f'<p>{text}</p>' for text in paragraphs))
    for task, text in zip(('K01', 'K02', 'K03', 'K04', 'K05', 'K06', 'K08', 'K09', 'K10'), paragraphs[1:]):
        target = application.card_tasks('recommendation')[task]
        row = anchor(view, text, role=target['role'], function=target.get('evidence_function'))
        cmd['selection']['ranges'].append(dict(row, tasks=[task]))
    cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=view['generation'])
    saved = annotation.save(console, actor_id=actor, **cmd)
    request.update(revision=saved['revision'], basis=dict(request['basis'], generation=saved['generation']))
    monkeypatch.setattr(fields, 'read_source', lambda *args: pytest.fail('unnecessary source request'))
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: pytest.fail('unnecessary provider request'))
    for row in cmd['selection']['ranges'][1:]:
        assert application.suggest(console, actor_id=actor, request=dict(request, task=row['tasks'][0]))['status'] == 'empty'
    for invalid in ('K11', 'K12', 'K13', 'K14'):
        with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
            application.suggest(console, actor_id=actor, request=dict(request, task=invalid))


def test_multiple_sentences_of_one_argument_stay_together(monkeypatch):
    calls = _select_all(monkeypatch)
    argument = 'Volgens de werkgroep wegen de kosten mee. Dat geldt alleen bij langdurig gebruik.'
    answer = _search('K09', 'Controleer het formulier.', argument)
    assert answer == ('found', [{'block_id': '1', 'start': 0, 'end': len(argument), 'quote': argument}])
    assert len(calls) == 1


def test_scope_evidence_in_core_needs_no_lookup_but_a_setting_does_not_close_situation(monkeypatch):
    core = {'role': 'core', 'block_id': 'a', 'start': 0, 'end': 23, 'quote': 'Controleer dit in huis.'}
    scope = {'block_id': 'a', 'start': 15, 'end': 22}
    entry = {'status': 'draft', 'ranges': [core], 'field_evidence': {'scope_span': {'span': scope}}}
    request = {'question': 'recommendation', 'annotation_id': 'id', 'revision': 1, 'snapshot_id': 's',
                   'basis': dict.fromkeys(meaning.BASIS, 'value')}
    request['basis']['generation'] = 1
    monkeypatch.setattr(meaning, 'read_card', lambda *args: ({}, entry))
    monkeypatch.setattr(meaning.editor, 'basis', lambda *args, **kwargs: dict(request['basis'], revision=1))
    calls = []

    def source_for_task(console, arguments, query, card, core):
        calls.append(query['task'])
        return [], [], ('empty', [])

    monkeypatch.setattr(fields, 'read_source', source_for_task)

    def send(task):
        return application.suggest(None, actor_id='owner', request=dict(request, task=task))['status']

    assert send('K02') == 'empty' and not calls
    scope.update(block_id='b', start=0, end=10)
    entry['ranges'].append(dict(scope, role='scope', tasks=['K02'], quote='Thuiszorg.'))
    assert send('K02') == 'empty' and not calls
    assert send('K03') == 'empty' and calls == ['K03']
