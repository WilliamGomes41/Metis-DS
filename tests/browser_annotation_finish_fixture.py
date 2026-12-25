"""Fixed visual references alongside the real paginated PostgreSQL document."""
from datetime import date
from pathlib import Path

from src.vorming import annotation_finish_ui as finish
from src.vorming.human_annotation_scripts import annotation_scripts
from src.vorming import human_annotation_v1 as annotation
from tests.browser_guideline_selection_fixture import actor, app, console, scope
from tests.test_annotation_document_context_build import card
from tests.test_human_annotation_build_postgres import open_document_check

scripts, _ = annotation_scripts(Path(finish.__file__).parent)


@app.get('/reference')
def reference(count: int = 16, drafts: int = 0, moved: bool = False, removed: bool = False):
    texts = ['Controleer de huid dagelijks.', 'Houd de huidplooien droog.',
             'Vermijd overmatig gebruik van zeep.']
    blocks = []
    entries = []

    def span(text, role):
        key = str(len(blocks))
        blocks.append(dict(block_id=key, text=text, locations=[dict(page=4)] if key == '0' else []))
        return dict(block_id=key, role=role, quote=text, start=0, end=len(text))

    for i, kind in enumerate(['recommendation']*count + ['definition']*3 + ['factual_finding']*5):
        if removed and i == 7:
            continue
        ranges = [span(texts[i] if i < 3 else f'Controleer de huid op dag {i+1}.', 'core')]
        if i == 0:
            ranges.extend([span('Volwassenen', 'population'), span('Bij aanhoudende jeuk.', 'condition'),
                           span('Een studie vond minder huidletsel bij dagelijkse controle.', 'evidence')])
        entries.append(dict(annotation_id=str(i), revision=1, ranges=ranges,
                            object_type='definition' if moved and i == 7 else kind,
                            status='draft' if i < drafts else 'ready'))
    findings = [dict(annotation_id=str(i), code=code) for i in range(drafts)
                for code in ('annotation_not_ready', 'annotation_fields_required')]
    state = dict(snapshot_id='sample', working_revision_id='v1', title='Richtlijn Smetten',
                 inspection=dict(findings=findings), entries=entries[::-1], blocks=blocks, generation=1,
                 already_built=False, can_finalize=not drafts, objects_revision='test', overview_hash='test', current_build=None)
    authors = {('0', 1): ('William', date(2026, 12, 12)), ('1', 1): ('Jan', date(2026, 12, 13))}
    controls, ready = finish.build_controls(None, state, 'sample', None, True, str, finish=True)
    return finish.render(state, {}, authors, controls, ready,
                         {'annotation_not_ready': 'Nog niet gereed.',
                          'annotation_fields_required': 'Vul de ontbrekende velden aan.'},
                         {}, scripts['finish.js'], False)


def repeated_passage():
    sentence = 'Controleer de huid dagelijks.'
    reviewer = console._envelope(scope['snapshot_id'])['named_reviewers'][0]
    sid = console.receive_source(
        actor_id=actor, filename='herhaling.html', content_type='text/html', ingest_kind='new',
        data=f'<html><body><p>{sentence}</p><p>Advies</p><p>{sentence}</p></body></html>'.encode(),
        title='Richtlijn herhaling', version='1', date='2026-12-17', live_url='', class_='richtlijn',
        family='test', named_reviewers=[reviewer])['snapshot_id']
    view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
    first, last = [b for b in view['blocks'] if b['text'] == sentence]
    view['blocks'].reverse()
    request = card(view, sentence, None, {})
    annotation.save(console, actor_id=actor, **request)
    open_document_check(console, actor, sid)
    return dict(document=sid, first=first['block_id'], last=last['block_id'], text=sentence)


repeated = repeated_passage()


@app.get('/repeated')
def repeated_manifest():
    return repeated
