"""Browser fixture with one card in the retired pre-042 storage format; never a product route.

Migration 042 refuses new rows with `required_links`, so the old head is written the way an
old backup would carry it: one appended version and head move inside the test database, with
the input guard bypassed for that single insert only (#1257).
"""
from copy import deepcopy
import json

from fastapi import Request

from src.integrity_kernel import stable_hash
from tests.browser_annotation_suggestions_fixture import app

console = app.state.operations_kernel


@app.post('/browser-test/old-format')
async def old_format(request: Request):
    body = await request.json()
    sid, annotation_id = body['snapshot_id'], body['annotation_id']
    with console.workflow_document_store._connect() as con:
        head = con.execute(
            'SELECT h.revision, v.status, v.author_id, v.payload FROM workflow.annotation_heads h '
            'JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision) '
            'WHERE h.snapshot_id=%s AND h.annotation_id=%s', (sid, annotation_id)).fetchone()
        payload = deepcopy(head['payload'])
        payload['required_links'] = []
        revision = head['revision'] + 1
        con.execute("SET LOCAL session_replication_role = replica")
        con.execute('INSERT INTO workflow.annotation_versions(snapshot_id,annotation_id,revision,status,author_id,payload,payload_hash) '
                    'VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)',
                    (sid, annotation_id, revision, head['status'], head['author_id'],
                     json.dumps(payload), stable_hash(payload)))
        con.execute('UPDATE workflow.annotation_heads SET revision=%s WHERE snapshot_id=%s AND annotation_id=%s',
                    (revision, sid, annotation_id))
    return {'revision': revision}
