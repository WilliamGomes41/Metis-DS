"""Read the pinned configuration and storage safeguards for annotation input."""

from src.console_error import ConsoleError
from src.vorming.human_annotation_contract_v1 import SOURCE_PREPARATION_MODE as MODE
from src.vorming.human_annotation_records_v1 import source_identity
from src.vorming import source_processing_configuration_v1 as processing_configuration


def configuration(console, envelope):
    from src.vorming.docling_pdf_v1 import enabled
    config = {'mode': MODE, 'docling': envelope['content_kind'] == 'pdf' and enabled(),
            'extractor_contract': processing_configuration.extractor_contract(envelope['content_kind']),
            'source_identity': source_identity(envelope),
            'working_revision_id': envelope['working_revision_id'],
            'logical_document_id': envelope['logical_document_id'], 'class': envelope['class']}
    if envelope['class'] == 'beslisboom':
        from src.vorming.human_annotation_decision_tree_v1 import ROUTE
        config.update(route=ROUTE, extractor_contract='decision-tree-annotation-source-v1')
    return config


def require_storage(con):
    ready = con.execute("SELECT EXISTS(SELECT 1 FROM pg_trigger "
        "WHERE tgrelid='workflow.processing_attempts'::regclass "
        "AND tgname='guard_annotation_source_attempt' AND tgenabled IN ('O','A') "
        "AND tgfoid=to_regprocedure('workflow.guard_annotation_source_attempt()')) AS ready").fetchone()['ready']
    if not ready:
        raise ConsoleError('annotation_source_storage_not_ready')


def validate_configuration(console, document, active):
    envelope = console.workflow_document_store.get_envelope(document['snapshot_id'])
    if active.get('producer_contract') != MODE or active.get('processing_configuration') != configuration(console, envelope):
        raise ConsoleError('processing_configuration_changed')
