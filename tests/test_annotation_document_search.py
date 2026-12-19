"""One field, one source version, explicit textual evidence only.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import annotation_document_context_v1 as context
from src.vorming import annotation_document_search_v1 as search
from src.vorming import human_annotation_suggestion_v1 as meaning
from src.vorming import human_annotation_v1 as annotation
from src.vorming import confirmed_document_structure_v1 as structure
from tests.test_human_annotation_postgres import anchor, command
from tests.test_annotation_suggestions import configure, provider
from tests.test_annotation_document_context_build import EXCLUSION


def block(text, heading='Reikwijdte'):
    return {'block_id': 'a', 'text': text, 'section_path': [heading]}


def test_literal_guideline_clauses_and_negation_survive_separate_searches(monkeypatch):
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: pytest.fail('unexpected model call'))
    population = 'Deze richtlijn is bedoeld voor patiënten die door verpleegkundigen worden verzorgd'
    domain = 'ongeacht het zorgdomein waarin ze verblijven.'
    exception = 'Deze richtlijn geldt niet voor neonaten.'
    text = f'Leeswijzer. {population}, {domain} {exception}'
    for role, expected in [('population', population), ('scope', domain), ('exception', exception)]:
        start = text.index(expected)
        assert search.search(role, [block(text, 'Doelpopulatie')]) == ('found', [{
            'role': role, 'quote': expected, 'block_id': 'a', 'start': start, 'end': start + len(expected)}])


@pytest.mark.parametrize('qualification', [
    'patiënten m.u.v. kinderen.',
    'volwassenen met bijv. dementie.',
    'patiënten met o.a. COPD en bijv. astma.',
    'cliënten van ca. 65 jaar en ouder.',
    'patiënten met code xbijv.',
    'patiënten met code xm.u.v.',
])
def test_population_keeps_qualification_after_abbreviations(monkeypatch, qualification):
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model route'))
    prefix = 'Inleiding. '
    population = 'Deze richtlijn geldt voor ' + qualification
    text = prefix + population + ' Deze richtlijn geldt in ziekenhuizen.'
    assert search.search('population', [block(text)]) == ('found', [{
        'block_id': 'a', 'start': len(prefix), 'end': len(prefix + population),
        'quote': population, 'role': 'population'}])


@pytest.mark.parametrize('role,quote', [
    ('population', 'Deze richtlijn geldt voor patiënten met wonden, uitgezonderd kinderen.'),
    ('scope', 'Deze richtlijn geldt in ziekenhuizen, uitgezonderd de intensive care.'),
    ('population', 'Doelpopulatie: volwassenen, uitgezonderd zwangeren.'),
    ('scope', 'Setting: verpleeghuizen, uitgezonderd de dagopvang.'),
    ('population', 'Deze richtlijn geldt voor patiënten, ongeacht de zorgsetting, m.u.v. kinderen.'),
    ('population', 'Deze richtlijn geldt voor volwassenen maar niet voor zwangeren.'),
    ('population', 'Deze richtlijn geldt voor patiënten die thuis zijn, uitgezonderd kinderen.'),
    ('population', 'Deze richtlijn is bedoeld voor patiënten uitgezonderd kinderen.'),
    ('scope', 'Setting: ziekenhuizen die open zijn, uitgezonderd de intensive care.'),
    ('population', 'Deze richtlijn geldt voor patiënten met wonden, maar kinderen zijn hiervan uitgezonderd.'),
    ('scope', 'Deze richtlijn geldt in ziekenhuizen, maar dagopnamen zijn hiervan uitgesloten.'),
    ('population', 'Doelpopulatie: volwassenen; kinderen en jongeren zijn hiervan uitgezonderd.'),
    ('scope', 'Setting: verpleeghuizen, maar ziekenhuizen en de thuiszorg zijn hiervan uitgesloten.'),
    ('population', 'Deze richtlijn geldt voor volwassenen, kinderen en jongeren zijn uitgesloten.'),
])
def test_positive_statement_keeps_its_exclusion(monkeypatch, role, quote):
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model route'))
    prefix = 'Inleiding. '
    assert search.search(role, [block(prefix + quote + ' Lees verder.')]) == ('found', [{
        'block_id': 'a', 'start': len(prefix), 'end': len(prefix + quote), 'quote': quote, 'role': role}])


@pytest.mark.parametrize('role,quote', [
    ('population', 'Deze richtlijn geldt niet voor kinderen.'),
    ('scope', 'Deze richtlijn geldt niet in ziekenhuizen.'),
    ('population', 'Doelpopulatie: kinderen zijn uitgesloten.'),
    ('scope', 'Setting: ziekenhuizen zijn uitgesloten.'),
    ('scope', 'Setting: niet in ziekenhuizen.'),
    ('scope', 'Setting:'),
    ('population', 'Doelpopulatie: niet voor kinderen.'),
    ('population', 'Doelpopulatie: kinderen zijn uitgezonderd.'),
    ('population', 'Doelpopulatie: kinderen zijn hiervan uitgezonderd.'),
    ('scope', 'Setting: ziekenhuizen zijn hiervan uitgezonderd.'),
    ('population', 'Doelpopulatie: kinderen zijn van deze richtlijn uitgezonderd.'),
    ('scope', 'Setting: ziekenhuizen worden hier expliciet uitgezonderd van deze richtlijn.'),
    ('population', 'Doelpopulatie: kinderen uitgezonderd.'),
    ('scope', 'Setting: uitgezonderd zijn ziekenhuizen.'),
    ('population', 'Doelpopulatie: kinderen, jongeren en ouderen zijn hiervan uitgezonderd.'),
    ('scope', 'Setting: verpleeghuizen, ziekenhuizen of de thuiszorg zijn hiervan uitgesloten.'),
    ('population', 'Doelpopulatie: kinderen, jongeren, ouderen zijn hiervan uitgezonderd.'),
    ('scope', 'Setting: ziekenhuizen, verpleeghuizen, de thuiszorg zijn hiervan uitgesloten.'),
    ('scope', 'Setting: verpleeghuizen, ziekenhuizen zijn hiervan uitgezonderd.'),
    ('population', 'Doelpopulatie: volwassenen met wonden, kinderen zijn hiervan uitgezonderd.'),
    ('population', 'Deze richtlijn geldt in ziekenhuizen, uitgezonderd kinderen.'),
    ('scope', 'Deze richtlijn geldt voor volwassenen, uitgezonderd patiënten in ziekenhuizen.'),
])
def test_exclusion_alone_cannot_supply_a_positive_field(monkeypatch, role, quote):
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model route'))
    assert search.search(role, [block(quote)]) == ('not_found', [])


def test_qualified_passage_can_be_assessed_independently_for_exclusion(monkeypatch):
    configure(monkeypatch)
    quote = 'Deze richtlijn geldt voor patiënten met wonden, uitgezonderd kinderen.'

    def select(_url, _headers, payload, _limits):
        assert json.loads(payload['input'][1]['content']) == [
            {'number': 0, 'heading': 'Reikwijdte', 'text': quote}]
        return provider({'status': 'found', 'numbers': [0]})

    monkeypatch.setattr(meaning, 'logged_post_json', select)
    assert search.search('exception', [block(quote)]) == ('found', [{
        'block_id': 'a', 'start': 0, 'end': len(quote), 'quote': quote, 'role': 'exception'}])


def test_guideline_exclusion_with_bij_is_literal_and_needs_no_model(monkeypatch):
    monkeypatch.setattr(meaning, 'load_llm_provider_config', lambda: pytest.fail('unexpected model route'))
    prefix = 'Afbakening. '
    passage = block(prefix + EXCLUSION, 'Afbakening')
    assert search.search('exception', [passage]) == ('found', [{
        'block_id': 'a', 'start': len(prefix), 'end': len(prefix + EXCLUSION),
        'quote': EXCLUSION, 'role': 'exception'}])
    for role in ('population', 'scope'):
        assert search.search(role, [block('Deze richtlijn geldt niet bij patiënten in de thuiszorg.')]) == ('not_found', [])


@pytest.mark.parametrize('text', [
    'Dit advies geldt niet bij acute brandwonden.',
    'De lezers zijn verpleegkundigen die patiënten in het ziekenhuis begeleiden.',
    'Setting: ziekenhuis (studie).',
    'Het onderzoek onder bewoners sloot mensen met hartklachten uit.',
    'Deze aanbeveling geldt niet voor cliënten in de thuiszorg.',
    'In deze richtlijn ontbreekt bewijs voor ouderen.',
    'De richtlijn sluit geen zorgdomein uit.',
    'Laatst bijgewerkt in het najaar.',
])
def test_local_readers_studies_and_silence_never_become_document_fields(monkeypatch, text):
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: pytest.fail('irrelevant passage'))
    for role in ('population', 'scope', 'exception'):
        assert search.search(role, [block(text)]) == ('not_found', [])


@pytest.mark.parametrize('parent,heading,text', [
    ('Onderzoek', 'Afbakening', EXCLUSION),
    ('Aanbeveling 2', 'Afbakening', EXCLUSION),
    ('Studies', 'Doelpopulatie', 'Doelpopulatie: volwassenen van 65 jaar en ouder.'),
    ('Onderzoek', 'Setting', 'Setting: ziekenhuis.'),
    ('Aanbeveling 2', 'Exclusiecriteria', 'Kinderen zijn uitgesloten.'),
    ('Beoogde gebruikers', 'Reikwijdte', 'De thuiszorg en wijkverpleging.'),
])
def test_nested_local_fields_never_supply_guideline_context(monkeypatch, parent, heading, text):
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: pytest.fail('local passage sent'))
    passage = {**block(text), 'section_path': ['Inleiding', parent, heading]}
    for role in search.TASK:
        assert search.search(role, [passage]) == ('not_found', [])


@pytest.mark.parametrize('answer,expected', [
    ({'numbers': [1], 'status': 'found'}, 'uncertain'),
    ({'numbers': [-1], 'status': 'found'}, 'uncertain'),
    ({'numbers': [False], 'status': 'found'}, 'uncertain'),
    ({'numbers': [], 'status': 'not_found'}, 'not_found'),
    ({'numbers': [], 'status': 'uncertain'}, 'uncertain'),
    ({'numbers': [0], 'status': 'found', 'role': 'scope'}, 'invalid'),
    ({'numbers': [0], 'status': 'uncertain'}, 'invalid'),
    ({'numbers': [], 'status': 'found', 'quote': 'Verzonnen tekst.'}, 'invalid'),
])
def test_only_certain_references_to_the_supplied_passages_can_be_returned(monkeypatch, answer, expected):
    configure(monkeypatch)
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: provider(answer))
    passages = [block('Cliënten die thuis revalideren.')]
    if expected == 'invalid':
        with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
            search.search('population', passages)
    else:
        assert search.search('population', passages) == (expected, [])


AMBIGUOUS = {
    'population': 'Hier gaat het om volwassenen met een zorgvraag.',
    'scope': 'We beperken ons tot wijkverpleging.',
    'exception': 'Spoedopnames zijn uitgesloten.',
}


def prepared(production_console, tmp_path, profile='richtlijn'):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='synthetic-key', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reviewer', password='synthetic-key', roles=('reviewer',))['account_id']
    earlier = ''.join(f'<p>Andere passage {n}.</p>' for n in range(98))
    html = (f'<html><body><h1>Inhoud</h1>{earlier}<h1>Reikwijdte</h1>'
            f'<p>{" ".join(AMBIGUOUS.values())}</p></body></html>')
    sid = console.receive_source(actor_id=actor, filename='zoekproef.html', content_type='text/html', data=html.encode(),
        ingest_kind='new', title='Proef richtlijn', version='1', date='2026-11-08', live_url='',
        class_=profile, family='test', named_reviewers=[reviewer])['snapshot_id']
    view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
    request = {'snapshot_id': sid, 'revision': 0, 'basis': {key: view[key] for key in meaning.BASIS}}
    return console, actor, view, request


def test_independent_http_tasks_delayed_population_failed_setting_immediate_exclusion_and_retry(
        production_console, production_app, tmp_path, monkeypatch):
    configure(monkeypatch)
    calls = Counter()
    started, release = Event(), Event()

    def transport(url, headers, payload, limits):
        form = payload['text']['format']
        role = form['name'].removeprefix('document_')
        calls[role] += 1
        assert payload['store'] is False and limits.max_attempts == 1
        assert set(form['schema']['properties']) == {'numbers', 'status'}
        instruction, user = payload['input']
        assert search.TASK[role] in instruction['content']
        assert all(other not in instruction['content'] for key, other in search.TASK.items() if key != role)
        sent, = json.loads(user['content'])
        assert sent['text'] == AMBIGUOUS[role] and set(sent) == {'number', 'heading', 'text'}
        if role == 'population':
            started.set()
            assert release.wait(25)
        if role == 'scope' and calls[role] == 1:
            raise ConsoleError('pre_review_llm_connection_timeout')
        return provider({'numbers': [0, 0], 'status': 'found'})

    monkeypatch.setattr(meaning, 'logged_post_json', transport)
    console, actor, view, request = prepared(production_console, tmp_path)
    sid = request['snapshot_id']
    client = TestClient(production_app(console), base_url='https://testserver')
    client.post('/login', data={'username': 'annotator', 'password': 'synthetic-key'})
    client.get('/annotations', params={'document': sid})
    assert not calls

    def send(role):
        return client.post('/annotations/document-context/search', json={**request, 'role': role})

    def check(response, role):
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['status'] == 'found' and result['revision'] == 0
        anchor, = result['proposals']
        b = next(b for b in view['blocks'] if b['block_id'] == anchor['block_id'])
        assert anchor['role'] == role
        assert b['text'][anchor['start']:anchor['end']] == anchor['quote'] == AMBIGUOUS[role]

    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(send, 'population')
        try:
            assert started.wait(10)
            second = pool.submit(send, 'scope')
            third = pool.submit(send, 'exception')
            check(third.result(timeout=10), 'exception')
            assert second.result(timeout=10).status_code == 503
            assert not first.done()
            check(send('scope'), 'scope')
        finally:
            release.set()
        check(first.result(timeout=10), 'population')
    assert calls == {'population': 1, 'scope': 2, 'exception': 1}
    assert annotation.overview(console, actor_id=actor, snapshot_id=sid) == view
    assert all(f['revision'] == 0 for f in context.read(console, actor_id=actor, snapshot_id=sid)['fields'].values())


@pytest.mark.parametrize('change', ['population', 'scope', 'rights'])
def test_search_rechecks_source_access_and_only_its_own_revision(production_console, tmp_path, monkeypatch, change):
    configure(monkeypatch)
    console, actor, view, request = prepared(production_console, tmp_path)
    target = {**request, 'role': 'population'}
    calls = []

    def transport(*args):
        calls.append(True)
        if change == 'rights':
            console.workflow_identity_store.update_roles(actor, ['publisher'])
        else:
            text = AMBIGUOUS[change]
            b = next(b for b in view['blocks'] if text in b['text'])
            start = b['text'].index(text)
            context.save(console, actor_id=actor, request={**request, 'role': change, 'command_id': str(uuid4()),
                'ranges': [{'block_id': b['block_id'], 'start': start, 'end': start + len(text), 'quote': text}]})
        return provider({'numbers': [0], 'status': 'found'})

    monkeypatch.setattr(meaning, 'logged_post_json', transport)
    with pytest.raises(ConsoleError, match='annotation_suggestion_stale'):
        search.suggest(console, actor_id=actor, request={**target, 'basis': {**target['basis'], 'extraction_hash': 'old'}})
    assert not calls
    if change == 'scope':
        result = search.suggest(console, actor_id=actor, request=target)
        assert result['proposals'][0]['quote'] == AMBIGUOUS['population']
    else:
        expected = 'annotation_suggestion_stale' if change == 'population' else 'researcher_role_required'
        with pytest.raises(ConsoleError, match=expected):
            search.suggest(console, actor_id=actor, request=target)
    assert calls == [True]
    if change != 'rights':
        fields = context.read(console, actor_id=actor, snapshot_id=request['snapshot_id'])['fields']
        assert fields[change]['revision'] == 1 and fields[change]['ranges'][0]['quote'] == AMBIGUOUS[change]
        with pytest.raises(ConsoleError, match='annotation_suggestion_invalid'):
            search.suggest(console, actor_id=actor, request={**target, 'role': change, 'revision': 1})
        assert calls == [True]  # No second call for a confirmed field, even by direct HTTP bypass.


def test_other_profile_keeps_its_editor_without_guideline_read_search_or_write(
        production_console, production_app, tmp_path, monkeypatch):
    monkeypatch.setattr(meaning, 'logged_post_json', lambda *args: pytest.fail('unexpected model call'))
    console, actor, view, request = prepared(production_console, tmp_path, 'handreiking')
    sid = request['snapshot_id']
    structure.confirm(console, actor_id=actor, snapshot_id=sid, extraction_hash=view['extraction_hash'],
                      entries=structure.proposed(view['blocks']))
    client = TestClient(production_app(console), base_url='https://testserver')
    client.post('/login', data={'username': 'annotator', 'password': 'synthetic-key'})
    page = client.get('/annotations', params={'document': sid})
    assert page.status_code == 200 and 'id="annotation-simple-rows"' in page.text
    assert 'id="annotation-document-context"' not in page.text
    path = '/annotations/document-context'
    query = {**request, 'role': 'population'}
    read = client.get(path, params={'document': sid})
    assert read.status_code == 409 and read.json() == {'error': 'annotation_selection_invalid'}
    attempt = client.post(path + '/search', json=query)
    assert attempt.status_code == 422 and attempt.json() == {'error': 'annotation_suggestion_invalid'}
    selected = anchor(view, AMBIGUOUS['population'], end=len(AMBIGUOUS['population']))
    item = {key: selected[key] for key in ('block_id', 'start', 'end', 'quote')}
    write = client.post(path, json={**query, 'ranges': [item], 'command_id': str(uuid4())})
    assert write.status_code == 422 and write.json() == {'error': 'annotation_selection_invalid'}
    with console.workflow_document_store._connect() as con:
        assert not con.execute('SELECT 1 FROM workflow.annotation_document_context WHERE snapshot_id=%s', (sid,)).fetchall()
    assert client.post('/annotations/api', json=command(view, ranges=[selected])).status_code == 200
    stored, = client.get('/annotations/api', params={'document': sid}).json()['entries']
    assert stored['ranges'][0]['quote'] == AMBIGUOUS['population']
