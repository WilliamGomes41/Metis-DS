"""A prepared source with editable headings and long chapters over PostgreSQL."""
from html import escape

from src.vorming import human_annotation_v1 as annotation
from tests.browser_postgres_support import browser_application

app = browser_application('annotation-contents')
console = app.state.operations_kernel
author = console.create_account(username='annotator', password='fixture-only',
                                roles=('researcher', 'reviewer'))['account_id']


def prepared_document(title, headings):
    sections = []
    for index, (level, heading) in enumerate(headings, 1):
        sections.append(f'<h{level}>{escape(heading)}</h{level}>')
        for paragraph in range(1, 8):
            sections.append(
                f'<p>Hoofdstuk {index}, passage {paragraph}. De zorgverlener bespreekt de signalen met de patiënt. '
                'Daarna beoordeelt de zorgverlener welke ondersteuning bij de situatie past.</p>'
            )
    snapshot = console.receive_source(
        actor_id=author, filename='hoofdstukken.html', content_type='text/html',
        data=('<html><body>' + ''.join(sections) + '</body></html>').encode(),
        ingest_kind='new', title=title, version='1.0', date='2026-12-05', live_url='',
        class_='richtlijn', family=title, named_reviewers=[],
        review_choice={'contract': 'review-configuration-v2', 'option': 'uploader_sole',
                       'four_eyes_required': False, 'reviewers': [], 'readers': []},
    )['snapshot_id']
    annotation.prepare(console, actor_id=author, snapshot_id=snapshot,
                       expected_revision=console.objects_revision(snapshot))
    return snapshot


snapshot = prepared_document('Nummering per niveau', [
    (1, 'Inleiding'), (2, 'Achtergrond'), (2, 'Uitgangspunten'), (1, 'Werkwijze'),
    (1, '10 jaar ervaring'), (1, 'Toepassing'), (1, 'Evaluatie'),
])
numbered = prepared_document('Bronnummering', [
    (1, 'Samenvatting'), (1, '1 Inleiding'), (1, '2 Uitgangsvragen'), (1, 'Bijlage A'),
])


@app.get('/browser-manifest')
def manifest():
    return {'snapshot': snapshot, 'numbered': numbered, 'username': 'annotator', 'password': 'fixture-only'}
