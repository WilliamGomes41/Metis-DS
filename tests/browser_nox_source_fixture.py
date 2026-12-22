"""A guideline with one saved card, with deliberately similar statements."""
from src.vorming import confirmed_document_structure_v1 as structure, human_annotation_v1 as annotation
from src.vorming import human_annotation_suggestion_v1 as meaning
from tests.browser_nox_fixture import app, author, console, documents, reviewer
from tests.test_human_annotation_postgres import anchor, command

blocks = [
    '🧼 Zeep staat in het register. Gebruik geen zeep bij jeuk.',
    'Oedeem komt vaak voor. Oedeem is een ophoping van vocht.',
    'Pijn staat op het formulier. De pijn neemt mogelijk af.',
    'Controleer de huid; controleer de wond.',
    'Alleen bij jeuk. Gebruik geen zeep. Behalve bij allergie.',
    'Dit is een andere alinea.',
]
sid = console.receive_source(actor_id=author, filename='passages.html', content_type='text/html',
    data=('<h1>Passages</h1>'+''.join('<p>'+text+'</p>' for text in blocks)).encode(),
    ingest_kind='new', title='Proefselectie', version='1', date='2026-12-01', live_url='',
    class_='richtlijn', family='test', named_reviewers=[reviewer])['snapshot_id']
scope = dict(actor_id=author, snapshot_id=sid)
view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
structure.confirm(console, **scope, extraction_hash=view['extraction_hash'], entries=structure.proposed(view['blocks']))
saved = command(view, ranges=[anchor(view, blocks[-1])])
annotation.save(console, actor_id=author, **saved)
calls = []


def unexpected(*args, **kwargs):
    calls.append('provider')
    raise AssertionError('No model expected')


meaning.logged_post_json = unexpected
console._decision_tree_proposer = unexpected


@app.get('/browser-source')
def source():
    state = annotation.overview(console, **scope)
    return dict(document=sid, blocks=blocks, tree=documents['beslisboom'], calls=calls,
                generation=state['generation'], entries=state['entries'])


@app.post('/browser-access/{access}')
def access(access: str):
    roles = ('publisher',) if access == 'revoke' else ('researcher', 'reviewer', 'publisher')
    return console.assign_roles(actor_id=author, account_id=author, roles=roles)['roles']
