"""Local MET-402 browser proof against the real build and persisted versions."""

from fastapi import Request

from tests.browser_annotation_suggestions_fixture import app
from tests.test_human_annotation_review_postgres import execute_build


@app.post('/browser-test/knowledge-build')
async def build_card(request: Request):
    console = app.state.operations_kernel
    sid = (await request.json())['snapshot_id']
    actor = console._envelope(sid)['uploader_account_id']
    execute_build(console, actor, sid)
    result = []
    for obj in console.snapshot_objects(sid):
        metadata = obj.get('metadata', {})
        if not metadata.get('human_annotation'):
            continue
        proof = metadata['human_annotation']
        with console.workflow_document_store._connect() as con:
            row = con.execute(
                'SELECT payload, payload_hash, author_id FROM workflow.annotation_versions '
                'WHERE snapshot_id=%s AND annotation_id=%s AND revision=%s',
                (sid, proof['annotation_id'], proof['revision'])).fetchone()
        assert row['payload_hash'] == proof['payload_hash'] and row['author_id'] == actor
        result.append(dict(text=obj['content']['clean_text'], annotation_id=proof['annotation_id'],
                           revision=proof['revision'], links=row['payload']['document_links'],
                           context=metadata['source_bound_context']['entries']))
    return result
