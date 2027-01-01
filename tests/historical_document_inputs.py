"""Build archived PostgreSQL test rows for the pre-existing recovery contracts."""
import json

from src.vorming.source_extraction_record_v1 import stored_extraction
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.operational_document_inputs_v1 import CAPTURE, _initial_refs, metadata
from src.workflows.processing_archives_v1 import digest, encoded


def stage_history(store, sid):
    envelope = store.get_envelope(sid)
    stored_extraction(envelope)
    with store._connect() as con:
        capture = con.execute(CAPTURE, (sid,)).fetchone()
        assert capture['document_storage_version'] == 0
        if capture['processing_storage_version'] is None and envelope.get('processing_attempts'):
            attempts = envelope['processing_attempts']
            FormationTaskStore.save_attempts(con, sid, attempts)
            assert FormationTaskStore.attempts(con, sid) == attempts
            capture = con.execute(CAPTURE, (sid,)).fetchone()
        con.execute("""INSERT INTO workflow.processing_attempt_inputs
            (attempt_id,snapshot_id,command_id,started_at,record_version,state,kind,progress_made,payload)
            SELECT attempt_id,snapshot_id,command_id,started_at,record_version,payload->>'state',payload->>'kind',
                   payload->'formation_progress_made'='true'::jsonb,workflow.processing_attempt_input_for(payload)
            FROM workflow.processing_attempts WHERE snapshot_id=%s ON CONFLICT(attempt_id) DO NOTHING""", (sid,))

    # Reuse the current producer for extraction, human evidence and trees.
    inputs = dict(envelope, _document_inputs=_initial_refs(envelope))
    replay = inputs.pop('semantic_replay', None)
    runs = inputs.pop('quality_processing_runs', None) or []
    write = store.prepare_producer_inputs(inputs)['_prepared_document_write']
    refs = json.loads(write.next_refs_text)
    revision = encoded(capture)
    tasks = FormationTaskStore(store)
    records = []

    def archive(kind, payload, ordinal=None):
        # Historic keys include the captured revision, even for numbered quality runs.
        suffix = '' if ordinal is None else f'{ordinal}-'
        key = f'operation-{digest(revision)[:16]}-{suffix}{digest(encoded(payload))}'
        prepared = tasks.prepare_processing_archive(envelope, kind=kind, record_key=key,
                                                    observed_revision=revision, payload=payload)
        ref = tasks.retain_processing_archive(prepared)
        tasks.prepare_archive_inputs(ref, envelope=envelope)
        records.append((kind, ordinal or 0, ref))
        return ref

    if replay:
        refs.update(formation_variant='semantic', replay=archive('semantic_replay', replay))
    for ordinal, run in enumerate(runs):
        refs['quality'] = archive('quality_processing_run', run, ordinal)
    if refs['tree']:
        records.append(('tree_formation', 0, refs['tree']))
    notice = {'provider_evidence': {'formation_incomplete':
              (replay.get('provider_evidence') or {}).get('formation_incomplete')}} if replay else {}
    with store._connect() as con:
        con.execute('DELETE FROM workflow.document_processing_records WHERE snapshot_id=%s', (sid,))
        con.execute('DELETE FROM workflow.document_inputs WHERE snapshot_id=%s', (sid,))
        for kind, ordinal, ref in records:
            con.execute("""INSERT INTO workflow.document_processing_records
                (snapshot_id,kind,ordinal,archive_id,reference) VALUES(%s,%s,%s,%s,%s::jsonb)""",
                        (sid, kind, ordinal, ref['archive_id'], encoded(ref)))
        con.execute("""INSERT INTO workflow.document_inputs
            (snapshot_id,metadata,refs,extraction_header,notice,prepared_capture,
             prepared_quality_count,prepared_has_replay,prepared_has_tree)
            VALUES(%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s,%s)""",
                    (sid, encoded(metadata(envelope)), encoded(refs), write.extraction_text,
                     encoded(notice), revision, len(runs), bool(replay), bool(refs['tree'])))
    return revision


def publish_history(store, sid):
    with store._connect() as con:
        # Run the database's preparation guard again, including after a concurrent edit.
        con.execute("SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE", (sid,))
        checked = con.execute("UPDATE workflow.document_inputs SET prepared_capture=prepared_capture "
                              "WHERE snapshot_id=%s", (sid,))
        assert checked.rowcount == 1
        updated = con.execute("""UPDATE workflow.documents SET document_storage_version=1,
            processing_storage_version=1, revision=revision+1, formation_evidence_id=formation_evidence_id
            WHERE snapshot_id=%s AND document_storage_version=0""", (sid,))
        assert updated.rowcount == 1


def seed_compact_history(store, sid):
    stage_history(store, sid)
    publish_history(store, sid)
