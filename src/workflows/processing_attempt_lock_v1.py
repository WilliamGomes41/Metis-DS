"""Lock a native attempt, updating the same row when a command changes it."""

from contextlib import contextmanager
from copy import deepcopy

from src.console_error import ConsoleError
from src.workflows.formation_task_store_v1 import FormationTaskStore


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
            document = store.lock_task_document(con, sid)
            if not document:
                raise ConsoleError('processing_storage_compatible_writer_required')
            row = store.lock_attempt(con, sid, attempt_id)
            active = row['payload']
            before = deepcopy(active)
            yield con, document, row, active
            if active != before:
                store.save_locked_attempt(con, sid, attempt_id, active)
