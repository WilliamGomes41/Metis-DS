"""Two real, editable annotation cards in the isolated console database."""
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import human_annotation_v1 as annotation
from tests.browser_deploy_check_fixture import app, author, console, reviewer
from tests.test_v225_beslisboom_path import _boom_freeze_bytes


@app.get('/browser-cards')
def cards():
    return documents


documents = {}
for profile, filename, mime, content in (
    ('richtlijn', 'advies.html', 'text/html', b'<h1>Advies</h1><p>Nox, zoek de doelgroep en sla op.</p>'),
    ('beslisboom', 'boom.json', 'application/json', _boom_freeze_bytes().replace(b'Is er een verhoogd valrisico?', b'Nox, teken een pijl.')),
):
    sid = console.receive_source(actor_id=author, filename=filename, content_type=mime,
                                 data=content, ingest_kind='new', title=profile, version='1',
                                 date='2026-11-08', live_url='', class_=profile, family='test',
                                 named_reviewers=[reviewer])['snapshot_id']
    scope = {'actor_id': author, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    if profile == 'richtlijn':
        structure.confirm(console, **scope, extraction_hash=view['extraction_hash'],
                          entries=structure.proposed(view['blocks']))
    documents[profile] = sid
