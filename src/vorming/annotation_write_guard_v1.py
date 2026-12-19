"""Lock and validate the prepared source for an existing annotation write."""

from src.review.decision_successor_v1 import assert_parent_current
from src.vorming.annotation_storage_guards_v1 import require_input_storage
from src.vorming.decision_tree_contract_v1 import MODEL_ROUTE_RETIRED
from src.vorming.human_annotation_contract_v1 import fail
from src.vorming.source_selection_authorization_v1 import authorize


def lock_current_source(console, con, actor_id, snapshot_id, *, document_context=False):
    # Same authorization-before-document lock order as publication/reprocessing.
    console.workflow_review_store._lock_authorizations(con)
    source = con.execute(
        'SELECT snapshot_id,source_id,document_id,source_sha256 AS sha256,source_version AS version,'
        'content_kind,working_revision_id,logical_document_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE',
        (snapshot_id,),
    ).fetchone()
    if source is None:
        fail('unknown_snapshot')
    envelope = console.workflow_document_store.get_envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    console._require_mutable_working_revision(snapshot_id, current=True)
    if envelope['class'] == 'beslisboom' and not (envelope.get('received_source') or {}).get('formation_route'):
        history = console._processing_command_envelope(snapshot_id)
        if any(a.get('error_code') == MODEL_ROUTE_RETIRED for a in history.get('processing_attempts', [])):
            fail(MODEL_ROUTE_RETIRED)
    if envelope.get('successor_guard'):
        assert_parent_current(console, envelope)
    if any(value != envelope.get(key) for key, value in source.items()):
        fail('annotation_representation_stale')
    require_input_storage(con, document_context=document_context)
    return envelope
