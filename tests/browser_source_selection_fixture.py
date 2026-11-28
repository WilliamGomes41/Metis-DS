"""Synthetic cloud boundary over the actual PG production browser application."""
from threading import Event

from fastapi.responses import JSONResponse
from tests.browser_postgres_support import browser_application
from tests.test_availability_repair import accounts
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_azure_source_processing import ImmutableBlobFixture

app = browser_application('source-browser', processing_binder=bind_fixture_selections,
                          immutable_source_store=ImmutableBlobFixture())
console = app.state.operations_kernel
author, reviewer = accounts(console)
from tests.test_v225_beslisboom_path import _boom_freeze_bytes
tree = console.receive_source(actor_id=author, class_='beslisboom', filename='boom.json',
    content_type='application/json', data=_boom_freeze_bytes(), title='Beslisboom voor voortgang', version='1',
    family='voortgang', date='2026-10-09', live_url='', ingest_kind='new', named_reviewers=[],
    review_policy={'contract': 'explicit-review-v1', 'revision': 1, 'primary': reviewer, 'assignments': []})['snapshot_id']
release = Event()
from src.vorming import human_annotation_v1 as annotations
prepare = annotations.source_record


def held_preparation(*args, **kwargs):
    if not release.wait(timeout=45):
        raise TimeoutError('Browser did not release tree preparation')
    return prepare(*args, **kwargs)


# The tree's background work is preparing its source for annotation.
annotations.source_record = held_preparation


@app.get('/browser-tree-state')
def tree_state():
    attempts = console._processing_history_envelope(tree).get('processing_attempts') or []
    return JSONResponse({'state': attempts[-1]['state'] if attempts else None})


@app.post('/browser-annotate-tree')
def annotate_tree():
    """The annotator's work in the annotation card; the browser proof covers the pages around it."""
    from tests.decision_tree_test_support import form_by_annotation
    form_by_annotation(console, author, tree)


@app.post('/browser-release-tree')
def release_tree():
    release.set()


@app.get('/browser-manifest')
def manifest():
    return JSONResponse({'reviewer': reviewer, 'tree': tree})
