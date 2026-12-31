"""Read the recorded evidence for a snapshot after the caller has checked access."""
from __future__ import annotations

import json
import logging

from src.operations_console_v1 import OperationsConsole
from src.publication import publication_refusal_store_v1 as refusal_store
from src.vorming.processing_evidence_export_v1 import processing_evidence_zip
from src.workflows.formation_task_store_v1 import FormationTaskStore


def _refusal_records(state, snapshot_id, issues=None):
    """Refusal store records for the evidence export.

    Corrupt records and an unreadable store MOETEN be reported (issues list + one
    `publication_refusal_export_issue` warning each); they are NOOIT silently dropped.
    An unreadable store returns None (manifest: unreadable).
    """
    issues = [] if issues is None else issues
    logger = logging.getLogger('metis.evidence_export')

    def report(code):
        issues.append(code)
        logger.warning(json.dumps({'event': 'publication_refusal_export_issue', 'snapshot_id': str(snapshot_id),
                                    'issue': code}, sort_keys=True))
    try:
        pg = refusal_store.postgres_store(state)
        if pg is None:
            raise refusal_store.RefusalStoreUnavailable('refusal_postgres_store_required')
        return pg.records_for(snapshot_id)  # PostgreSQL table, bounded per document
    except Exception as error:  # reported with the type only (no message: it can carry secrets)
        report(f'store_unreadable:{type(error).__name__}')
        return None


def processing_evidence_inputs(state: OperationsConsole, snapshot_id: str):
    """Use the same stored history and snapshot-bound readers for MCP and ZIP."""
    envelope = state._processing_history_envelope(snapshot_id)
    tasks = FormationTaskStore(state.workflow_document_store)
    return dict(
        envelope=envelope,
        input_resolver=lambda ref: tasks.resolve_input(ref, expected_snapshot_id=snapshot_id),
        diagnostic_reader=tasks.diagnostic,
        source_reader=state._prepared_review_source if envelope.get("human_formation_ref") else None,
    )


def read_processing_evidence(state: OperationsConsole, snapshot_id: str) -> bytes:
    inputs = processing_evidence_inputs(state, snapshot_id)
    objects, revision = state.snapshot_objects_and_revision(snapshot_id)
    refusal_issues: list[str] = []
    return processing_evidence_zip(
        snapshot_id=snapshot_id, revision=revision, objects=objects,
        bindings=state.object_review_bindings(snapshot_id, objects=objects),
        refusals=_refusal_records(state, snapshot_id, issues=refusal_issues),
        refusal_issues=refusal_issues, **inputs,
    )
