"""Saved cards in a different order than their source, with an unassigned reviewer."""
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import human_annotation_v1 as annotation
from src.vorming import human_annotation_suggestion_v1 as meaning
from tests.browser_deploy_check_fixture import app, author, console
from tests.test_annotation_document_context_build import card
from tests.test_human_annotation_postgres import anchor, command

named = console.create_account(username='named', password='fixture-only', roles=('reviewer',))['account_id']
sid = console.receive_source(
    actor_id=author, filename='advies.html', content_type='text/html',
    data=('<h1>Advies</h1><p>Controleer de huid.</p><p>Alleen bij klachten.</p>'
          '<p>Selecteer het volgende kennisobject</p><p>Geef geen zalf.</p>'
          '<p>Bespreek de onzekerheid.</p><p>Maak een afspraak.</p>').encode(),
    ingest_kind='new', title='Proef', version='1', date='2026-11-08', live_url='',
    class_='richtlijn', family='test', named_reviewers=[named])['snapshot_id']
scope = dict(actor_id=author, snapshot_id=sid)
view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
structure.confirm(console, **scope, extraction_hash=view['extraction_hash'], entries=structure.proposed(view['blocks']))
ids = {}
for phrase in ('Maak', 'Geef', 'Controleer', 'Bespreek'):
    ranges = [anchor(view, phrase)]
    if phrase == 'Controleer':
        ranges.append(anchor(view, 'Alleen'))
    request = command(view, ranges=ranges)
    if phrase == 'Bespreek':
        request = card(view, phrase, None, {})
    if phrase == 'Geef':
        request['selection']['object_type'] = 'factual_finding'
    result = annotation.save(console, actor_id=author, **request)
    view['generation'] = result['generation']
    ids[phrase] = request['annotation_id']


calls = []


def unavailable(*args, **kwargs):
    calls.append('provider')
    raise TimeoutError('No model in this isolated test server')


meaning.logged_post_json = unavailable


@app.get('/browser-commands')
def commands():
    return dict(document=sid, ids=ids, modelCalls=len(calls))
