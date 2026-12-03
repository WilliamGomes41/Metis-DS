"""A paginated source and bounded reader over PostgreSQL with synthetic model output."""
import json
import os

import fitz

from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import human_annotation_suggestion_v1 as suggestions
from src.vorming import human_annotation_v1 as annotations
from tests.browser_postgres_support import browser_application
from tests.test_annotation_suggestions import provider


def source_pdf():
    with fitz.open() as pdf:
        for number in range(1, 7):
            page = pdf.new_page(width=700, height=920)
            title = {1: 'Inleiding', 2: 'Inhoudsopgave', 4: 'Samenvatting', 5: 'Werkwijze'}.get(number)
            if title:
                page.insert_text((32, 36), title, fontsize=18)
            if number in (2, 3):
                lines = [f'Onderdeel {number}-{i:02} ................................ 5' for i in range(30)]
            elif number == 1:
                lines = ['De proefbron bevat zes pagina’s met verschillende onderdelen.']
            else:
                lines = [f'Leesregel {number}-{i:02} heeft een eigen bronpositie in dit testdocument.'
                         for i in range(12)]
            for index, line in enumerate(lines):
                page.insert_text((32, 68 + index * 26), line, fontsize=11)
            if number == 1:
                page.insert_text((32, 114), 'Leeswijzer', fontsize=18)
                page.insert_text((32, 146), 'Deze sectie is kort.', fontsize=11)
        return pdf.tobytes()


def controlled_transport(_url, _headers, payload, _limits):
    source = json.loads(payload['input'][1]['content'])
    first = next(block for block in source['blocks'] if block['text'].startswith('De proefbron'))
    return provider({'ranges': [{'block_id': first['block_id'], 'quote': first['text'], 'role': 'core'}]})


os.environ.update(METIS_PDF_EXTRACTOR='legacy-comparison', METIS_LLM_API_KEY='synthetic-browser-test-key',
                  METIS_LLM_MODEL='synthetic-browser-model')
suggestions.logged_post_json = controlled_transport
app = browser_application('annotation-reading')
console = app.state.operations_kernel
actor = console.create_account(username='reader', password='fixture-only',
                               roles=('researcher', 'reviewer'))['account_id']
snapshot = console.receive_source(
    actor_id=actor, filename='leesproef.pdf', data=source_pdf(), content_type='application/pdf',
    ingest_kind='new', title='Leesproef over zes pagina’s', version='1.0', date='2026-12-02',
    live_url='', class_='richtlijn', family='test', named_reviewers=[],
    review_choice={'contract': 'review-configuration-v2', 'option': 'uploader_sole',
                   'four_eyes_required': False, 'reviewers': [], 'readers': []},
)['snapshot_id']
source = {'actor_id': actor, 'snapshot_id': snapshot}
view = annotations.prepare(console, **source, expected_revision=console.objects_revision(snapshot))
structure.confirm(console, **source, extraction_hash=view['extraction_hash'], entries=structure.proposed(view['blocks']))


@app.get('/browser-manifest')
def manifest():
    return {'snapshot': snapshot, 'username': 'reader', 'password': 'fixture-only',
            'early_anchor': next(block['block_id'] for block in view['blocks'] if block['text'] == 'Leeswijzer'),
            'blocks': [block['block_id'] for block in view['blocks']]}
