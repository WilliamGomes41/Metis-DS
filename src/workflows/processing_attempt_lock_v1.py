"""Lock a native attempt, updating the same row when a command changes it."""

from contextlib import contextmanager
from copy import deepcopy

from src.console_error import ConsoleError
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.workflow_documents_postgres_v1 import _json_text


@contextmanager
def locked(console, sid, attempt_id):
    from src.workflows.workflow_transaction_v1 import workflow_transaction_active
    if workflow_transaction_active():
        raise ConsoleError("formation_checkpoint_requires_independent_transaction")
    store = FormationTaskStore(console.workflow_document_store)
    with store.documents._connect() as con:
        with con.transaction():
            con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
            con.execute("SET LOCAL lock_timeout='5s'")
            document = con.execute('SELECT snapshot_id,source_sha256 AS sha256,source_version AS version,'
                'object_generation,processing_storage_version FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE', (sid,)).fetchone()
            if not document or document['processing_storage_version'] != 1:
                raise ConsoleError('processing_storage_compatible_writer_required')
            row = con.execute('SELECT payload,object_generation FROM workflow.processing_attempts '
                'WHERE snapshot_id=%s AND attempt_id=%s FOR UPDATE', (sid, attempt_id)).fetchone()
            if not row:
                raise ConsoleError('processing_attempt_not_active')
            active = row['payload']
            before = deepcopy(active)
            yield con, document, row, active
            if active != before:
                con.execute('UPDATE workflow.processing_attempts SET payload=%s::jsonb,record_version=record_version+1 WHERE attempt_id=%s',
                    (_json_text(active), attempt_id))
                store.checkpoint_summary(con, sid, active)
