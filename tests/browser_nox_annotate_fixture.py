"""Isolated ordinary cards, including one real versioned cross-card link."""
from uuid import uuid4

from src.vorming import annotation_field_search_v1 as fields
from src.vorming import confirmed_document_structure_v1 as structure, human_annotation_v1 as annotation
from src.vorming.annotation_definition_v1 import propose
from tests.browser_nox_source_fixture import app, author, console, documents, reviewer
from tests.test_annotation_document_context_build import card, span
from tests.test_annotation_sharing_postgres import action, history
from tests.test_human_annotation_postgres import anchor, command

texts = ['Controleer de huid.', 'Noteer de uitslag.', 'Informeer de patiënt.', 'Alleen bij roodheid.',
         'Behalve bij jeuk.', 'Controleer de wond. Vraag naar pijn.', 'Bij volwassenen.', 'Bij kinderen.',
         'Oedeem is een ophoping van vocht.']


@app.post('/edit-start/{kind}')
def start(kind: str):
    data = '<h1>Huidzorg ' + uuid4().hex + '</h1>' + ''.join('<p>'+t+'</p>' for t in texts)
    sid = console.receive_source(actor_id=author, filename='kaart.html', content_type='text/html',
        data=data.encode(), ingest_kind='new', title='Huidzorg', version='1', date='2026-12-01',
        live_url='', class_='richtlijn', family='test', named_reviewers=[reviewer])['snapshot_id']
    scope = dict(actor_id=author, snapshot_id=sid)
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    structure.confirm(console, **scope, extraction_hash=view['extraction_hash'], entries=structure.proposed(view['blocks']))
    ids = []
    for index in range({'shared': 3, 'empty': 0}.get(kind, 1)):
        ranges = [anchor(view, texts[8 if kind == 'definition' else index])]
        if index == 0 and kind in ('shared', 'linked'):
            ranges.append(dict(anchor(view, texts[3], role='condition'), tasks=['K04']))
        request = command(view, ranges=ranges)
        if kind == 'shared':
            request = card(view, texts[index], None, {})
            if index == 0:
                request['selection']['ranges'] = ranges
                request['selection']['field_evidence']['condition_span'] = {
                    'span': span(ranges[1]), 'quote': texts[3], 'missing_reason': None}
        if kind in ('definition', 'factual_finding'):
            request['selection']['object_type'] = kind
        if kind == 'definition':
            evidence = propose([{**ranges[0], 'text': texts[8]}])['field_evidence']
            for field in evidence.values():
                if position := field.get('span'):
                    field['quote'] = texts[8][position['start']:position['end']]
            request['selection']['field_evidence'] = evidence
        result = annotation.save(console, actor_id=author, **request)
        view['generation'] = result['generation']
        ids.append(result['annotation_id'])
    if kind == 'shared':
        annotation.share(console, actor_id=author, request=action(console, scope, targets=(0, 1, 2)))
    return dict(sid=sid, ids=ids, texts=texts, tree=documents['beslisboom'])


@app.get('/edit-state/{sid}')
def state(sid: str):
    view = annotation.overview(console, actor_id=author, snapshot_id=sid)
    with console.workflow_document_store._connect() as con:
        receipts = con.execute('SELECT actor_id,command_id FROM workflow.annotation_commands WHERE snapshot_id=%s ORDER BY command_id',
                               (sid,)).fetchall()
    return dict(entries=view['entries'], generation=view['generation'], versions=len(history(console, sid)),
                receipts=receipts, author=author)


def fixed_search(task, core, local, related, **kwargs):
    # Deterministic candidates only. The real endpoint checks scope, card and literal source.
    choices = (6, 7) if task == 'K01' else (7,) if task == 'K05' else (6,)
    rows = []
    for i in choices:
        block = next(b for b in [*local, *related] if b['text'] == texts[i])
        rows.append(dict(block_id=block['block_id'], start=0, end=len(texts[i]), quote=texts[i]))
    return 'found', rows


fields.search = fixed_search
