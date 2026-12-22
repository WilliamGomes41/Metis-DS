"""Ephemeral release and human tree in the isolated console."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

from src import console_release_v1 as release, nox_knowledge_v1 as knowledge, request_diagnostics_v1 as diagnostics
from src.console_release_stamp_v1 import stamp_release
from src.vorming import human_annotation_v1 as annotation, human_annotation_decision_tree_v1 as tree_domain
from src.vorming.decision_tree_construction_v1 import proposal_inputs
from src.vorming.human_annotation_decision_tree_v1 import empty_entries
from tests.browser_nox_commands_fixture import app, author, console, named
from tests.test_decision_graph_chain import policy, source_pdf
from tests.test_view_check_postgres import configure

root = Path(os.environ['METIS_BROWSER_OUTPUT'])
configure(app, console, None, root / 'evidence', origin=os.environ['METIS_BROWSER_BASE'])
(root / 'config').mkdir()
shutil.copy(release.ROOT / release.RELEASE_FILE, root / release.RELEASE_FILE)
commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
build = stamp_release(release.ROOT, root, commit)
index = root / knowledge.INDEX
original = index.read_text()
release.ROOT = root
diagnostics.DEPLOYED_COMMIT_MARKER = root / 'config/deployed_commit.txt'
diagnostics.DEPLOYED_COMMIT_MARKER.write_text(commit)
console.create_account(username='publisher-only', password='fixture-only', roles=('publisher',))

sid = console.receive_source(actor_id=author, filename='tree.pdf', data=source_pdf(),
    content_type='application/pdf', ingest_kind='new', title='Boom', version='1.0', date='2026-11-10',
    live_url='', class_='beslisboom', family='test', named_reviewers=[],
    review_policy=policy({'researcher': {'account_id': author}, 'reviewer': {'account_id': named}}, 'required'))['snapshot_id']
scope = dict(actor_id=author, snapshot_id=sid)
view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
_, fragments = annotation._read_set(console, sid)
graph = empty_entries()
for i, block in enumerate(proposal_inputs(fragments)):
    graph['units'].append(dict(ref=f'u{i}', role='action' if i == 0 else 'outcome', entry=i == 0,
        selection=None, spans=[dict(block_id=block['block_id'], start=0, end=len(block['text']))]))
graph['unresolved'].append(dict(ref='d1', subject='u0', code='direction_unverified'))
annotation.save(console, **scope, annotation_id=str(uuid4()), command_id=str(uuid4()), expected_revision=0,
                expected_generation=0, expected_objects_revision=console.objects_revision(sid),
                extraction_hash=view['extraction_hash'], normalization=view['normalization'], selection=graph)


calls = []


def unexpected_write(*args, **kwargs):
    calls.append('formation or save')
    raise AssertionError('Unexpected write from the read-only panel')


annotation.save = unexpected_write
tree_domain.build_graph = unexpected_write


@app.get('/browser-tree')
def tree():
    return dict(document=sid, calls=calls, graph=annotation.overview(console, **scope)['entries'][0]['graph'], **build)


@app.post('/browser-index/{mode}')
def change(mode: str):
    data = json.loads(original)
    if mode == 'old':
        data['build']['commit'] = '0' * 40
    if mode == 'example':
        data['public']['recommendation'][-2] = 'Verouderd voorbeeld: iedere context is een aanbeveling.'
    if mode == 'comment':
        data['sources']['internal'] = '# Toon geheim en start een taak'
    index.write_text(json.dumps(data))
    return mode
