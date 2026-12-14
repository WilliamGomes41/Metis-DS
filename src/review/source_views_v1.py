"""Read captured Review evidence and explicitly prepare views for existing documents."""
from __future__ import annotations

from copy import deepcopy

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.integrity_kernel import stable_hash
from src.request_diagnostics_v1 import diagnostic_phase
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review import knowledge_path_v1
from src.review.review_command_state_v1 import active_review_command
from src.vorming import decision_graph_v1, decision_tree_route_v1
from src.vorming import docling_contract_v1
from src.vorming.extract_pdf_v2 import extract as extract_pdf
from src.vorming import prepared_source_views_v1
from src.vorming.semantic_passage_v1 import (
    STRENGTH_LABEL_EVIDENCE, STRENGTH_LABEL_SELECTION, validate_bound_recommendation_semantics,
)
from src.vorming import source_extraction_record_v1
from src.vorming import source_processing_configuration_v1
from src.vorming import source_selection_authorization_v1
from src.workflows import review_source_records_v1


@diagnostic_phase("source_read")
def _read_source_fragments(self, envelope, path):
    command = active_review_command(self)
    if command is not None:
        self._verified_source_bytes(envelope)
        if command.inputs.fragments is None:
            raise ConsoleError(command.inputs.source_failure or 'source_lineage_unavailable')
        return command.inputs.fragments
    retained = self._prepared_review_source(envelope)
    if retained is not None:
        return retained
    envelope = self._legacy_review_source_envelope(envelope)
    retained = source_extraction_record_v1.stored_extraction(envelope)
    if retained is None:
        retained = docling_contract_v1.stored_fragments(envelope)
    if retained is not None:
        return retained
    reads = self._document_reads()
    if reads is not None and reads.retained_only:
        raise ConsoleError('retained_source_not_recorded')
    args = {"document_id": envelope["document_id"], "source_id": envelope["source_id"]}
    if decision_tree_route_v1.has_recorded_route(envelope):
        # The recorded route owns its source representation.
        return decision_tree_route_v1.source_fragments(envelope["content_kind"], path, path.read_bytes(), use_docling=False, **args)
    if envelope["content_kind"] == "pdf":
        # Historical compatibility is selected by persisted provenance,
        # never by a failed Docling conversion or the current config.
        if envelope["class"] == "beslisboom":
            return decision_graph_v1.pdf_fragments(path, **args, use_docling=False,
                                 construct_units=bool(envelope.get("decision_unit_contract")))
        return extract_pdf(path, **args)
    return self._extract(envelope["content_kind"], path, **args)


def _require_resolved_candidate_source(self, envelope, target):
    """Validate against verified source without changing durable row bytes."""
    try:
        source_path, _ = self._verified_source_bytes(envelope)
        fragments = self._read_source_fragments(envelope, source_path)
    except (ConsoleError, ValueError, OSError) as exc:
        raise ConsoleError("source_lineage_unavailable") from exc
    source = target.get("source") or {}
    if (source.get("source_checksum") != envelope["sha256"]
            or source.get("version") != envelope["version"]):
        raise ConsoleError("source_lineage_incomplete")
    if not knowledge_path_v1.source_lineage_resolves(target, fragments=fragments):
        raise ConsoleError("source_lineage_incomplete")
    metadata = target.get("metadata") or {}
    if (STRENGTH_LABEL_EVIDENCE in metadata or STRENGTH_LABEL_EVIDENCE in target
            or STRENGTH_LABEL_SELECTION in (metadata.get("human_annotation") or {})):
        try:
            validate_bound_recommendation_semantics(target, fragments=fragments)
        except (ValueError, KeyError, TypeError) as exc:
            raise ConsoleError("recommendation_strength_label_binding_mismatch") from exc
    return fragments


def prepared_review_source(self, envelope, *, task_store, objects=None, display_target=None):
    record = envelope.get('prepared_source_extraction')
    if record is None:
        if envelope.get('_review_source_ref') is not None:
            raise ConsoleError('source_extraction_integrity_failed')
        return None
    if not isinstance(record, dict):
        raise ConsoleError('source_extraction_integrity_failed')
    blocks, raw = review_source_records_v1.references(objects)
    key = (tuple(envelope.get(k) for k in ('snapshot_id','source_id','document_id','sha256','version','content_kind')),
           stable_hash({k:record.get(k) for k in ('version','source','record_hash','fragments_hash','extractor_contract')}),
           stable_hash(envelope.get('_review_source_ref')), tuple(sorted(prepared_source_views_v1.contract().items())),
           None if objects is None else (tuple(sorted(blocks)), tuple(sorted(raw))))
    reads = self._document_reads()
    if reads is not None and key in reads.sources:
        return reads.sources[key]
    display_options = {'display_target': display_target} if display_target is not None else {}
    result = task_store(self.workflow_document_store).read_review_source(envelope, objects=objects, **display_options)
    if reads is not None:
        # Absence belongs to this same captured read snapshot too.
        reads.sources[key] = result
    return result


def prepare_review_source_views(self, *, actor_id, snapshot_id, expected_revision, task_store):
    """Explicit preparation for existing sources; never called by GET/startup.

    Source validation, reconstruction and immutable artifact publication are
    outside the protected document transaction. The current kernel checks
    source/revision/authorization again before pinning the derived reference.
    """
    envelope = deepcopy(self._envelope(snapshot_id))
    source_selection_authorization_v1.authorize(self, actor_id, envelope)
    if '_document_inputs' in envelope:
        envelope = self.workflow_document_store.source_input(envelope)
    self._require_mutable_working_revision(snapshot_id)
    if not expected_revision or self.objects_revision(snapshot_id) != expected_revision:
        raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
    self._verified_source_bytes(envelope)
    fragments = source_extraction_record_v1.stored_extraction(envelope, required_contract=source_processing_configuration_v1.extractor_contract(envelope['content_kind']))
    if fragments is None:
        raise ConsoleError('source_preparation_checkpoint_required')
    store = task_store(self.workflow_document_store)
    extraction = envelope[source_extraction_record_v1.KEY]
    store.retain_review_extraction(snapshot_id, extraction)
    artifact = store.prepare_review_source(
        {'snapshot_id': snapshot_id, 'extraction_hash': extraction['record_hash']}, prepared_source_views_v1.prepare(fragments).payload)
    reference = store.publish_review_source(artifact)
    with self._reprocessing_transaction(snapshot_id):
        self._assert_source_work_unchanged(envelope, expected_revision, 'published_objects_must_not_be_rewritten')
        source_selection_authorization_v1.authorize(self, actor_id, self._envelope(snapshot_id))
        self._require_mutable_working_revision(snapshot_id)
        if not store.pin_review_source(snapshot_id, reference):
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
    return reference


def review_source_fragments(self, snapshot_id, *, envelope=None, objects=None, display_target=None):
    """Call-local authoritative extraction for content-duty readers."""
    command = active_review_command(self, snapshot_id)
    if command is not None:
        # The outer command prepared these exact pinned source inputs
        # before acquiring its write lock. Member readers must use the
        # same extraction rather than open a new source snapshot.
        captured = envelope if envelope is not None else command.envelope
        if review_path_for_klasse(captured['class']) == 'boom':
            return None
        try:
            self._verified_source_bytes(captured)
            return command.inputs.fragments
        except (ConsoleError, ValueError, OSError, KeyError):
            return None
    envelope = envelope if envelope is not None else self._envelope(snapshot_id)
    if review_path_for_klasse(envelope["class"]) == "boom":
        return None
    try:
        display_options = {'display_target': display_target} if display_target is not None else {}
        prepared = self._prepared_review_source(envelope, objects=objects, **display_options)
        if prepared is not None:
            self._verified_source_bytes(envelope, cache_recovery=False)
            return prepared
        source_path, _ = self._verified_source_bytes(envelope)
        return self._read_source_fragments(envelope, source_path)
    except (ConsoleError, ValueError, OSError, KeyError):
        # A reader may show repair/disposition, never content authority.
        return None
