"""Typed kernel handoff and verified derived extraction in the workflow envelope.

Source bytes remain immutable-store truth. This record neither approves objects
nor replaces the existing attempt/revision/activation authority.
"""
from src.console_error import ConsoleError
from src.vorming.processing_document_budget_v1 import leased

from dataclasses import asdict
from copy import deepcopy
from typing import Callable, NotRequired, TypedDict

from src.integrity_kernel import stable_hash
from src.vorming.source_extraction_record_v1 import (
    KEY,
    VERSION,
    SourceIdentity,
    extraction_record,
    stored_extraction,
)

def prose_export_fragments(fragments):
    """Graph node roles are not candidate types in a prose document."""
    return [{k: v for k, v in row.items() if k != "boom_kind"} for row in fragments]


def _error(code):
    return ConsoleError(code)


class FormationContext(TypedDict):
    snapshot_id: str
    source_sha256: str
    semantic_replay: dict | None
    resume_formation: bool
    model_call_limits: dict | None
    attempt_deadline: float | None
    diagnostic_checkpoint: Callable | None
    processing_reference: str | None
    page_accountings: NotRequired[list]
    retained_fragments: NotRequired[list]
    extraction_checkpoint: NotRequired[Callable[[list], None]]
    extraction_reuse_summary: NotRequired[dict[str,str]]


from src.vorming import source_processing_configuration_v1 as processing_configuration
from src.vorming.source_processing_configuration_v1 import extractor_contract


def build_formation_context(console, *, envelope, actor_id, expected_revision,
                            attempt=None, deadline=None) -> FormationContext:
    """One handoff for initial processing, retry and resume; no optional identity."""
    source = SourceIdentity.from_envelope(envelope)
    if attempt is not None:
        # C2 (#639): ONE pinned-configuration check, before every early return and before extraction.
        # An unpinned attempt MOET be refused; there is NOOIT an exemption.
        pinned = attempt.get('processing_configuration')
        if not pinned:
            raise _error('processing_configuration_unpinned')
        from src.vorming.source_processing_configuration_v1 import active_configuration
        if pinned != active_configuration(console):
            raise _error('processing_configuration_changed')
        if (attempt['actor_id'] != actor_id or attempt['source_hash'] != source.sha256
                or attempt.get('source_version', source.version) != source.version
                or attempt['expected_revision'] != expected_revision
                or deadline is None):
            raise _error('processing_command_conflict')
    diagnostic = (attempt or {}).get('diagnostic') or {}
    reference = diagnostic.get('validator_input_ref')
    resume = bool(attempt and (attempt.get('kind') == 'resume'
                               or (leased(attempt) and 'validator_input_ref' in diagnostic)))
    checkpoint_writer = console._diagnostic_writer(source.snapshot_id, attempt['attempt_id'] if attempt else None)
    if attempt is not None and checkpoint_writer is None:
        raise _error('processing_storage_compatible_writer_required')
    if checkpoint_writer is not None and checkpoint_writer.claim_token != (attempt.get('dispatch') or {}).get('token'):
        raise _error('processing_command_conflict')
    staged_extraction = getattr(checkpoint_writer, 'staged_extraction', None)
    if resume:
        if reference != getattr(checkpoint_writer, 'input_reference', None):
            raise _error('processing_command_conflict')
        if 'validator_input_ref' in diagnostic:
            if not isinstance(reference, dict) or not all(reference.get(key) for key in
                    ('artifact_id', 'context_id', 'validator_input_hash')):
                raise _error('source_preparation_checkpoint_required')
            checkpoint_writer.validate_resume_input()
        elif staged_extraction is None and not envelope.get('semantic_replay'):
            raise _error('source_preparation_checkpoint_required')
    context: FormationContext = {
        'snapshot_id': source.snapshot_id, 'source_sha256': source.sha256,
        'semantic_replay': deepcopy(envelope.get('semantic_replay')),
        'resume_formation': resume,
        'model_call_limits': {key: attempt['limits'][key] for key in ('connect', 'idle', 'total', 'attempt', 'max_attempts')}
                            if attempt and attempt.get('limits') else None,
        'attempt_deadline': deadline,
        'diagnostic_checkpoint': checkpoint_writer,
        'processing_reference': attempt.get('processing_reference') if attempt else None,
        # Recorded accountings for unresolved pages; extraction re-checks each binding.
        'page_accountings': deepcopy(envelope.get('source_page_accountings') or []),
    }
    # Dedicated decision-tree construction retains its existing extraction path.
    if source.content_kind not in {'html', 'pdf', 'boom'} or envelope['class'] == 'beslisboom':
        return context
    contract = processing_configuration.extractor_contract(source.content_kind)
    fresh_extraction = not attempt or attempt.get('kind') == 'reextract'
    if resume and reference:
        retained,retained_identity,summary=checkpoint_writer.retained_source(contract)
        if retained_identity!=asdict(source):
            raise _error('source_extraction_identity_mismatch')
        context['retained_fragments']=retained
        context['extraction_reuse_summary']=summary
        return context
    if not fresh_extraction:
        prepared = envelope if staged_extraction is None else {**envelope, KEY: staged_extraction}
        retained = stored_extraction(prepared, required_contract=contract)
        if retained is None and source.content_kind == 'pdf':
            from src.vorming.docling_contract_v1 import stored_fragments
            retained = stored_fragments(envelope)
        if retained is not None:
            context['retained_fragments'] = retained
            if KEY in prepared:
                record = prepared[KEY]
                context['extraction_reuse_summary'] = {k: record[k] for k in ('record_hash', 'fragments_hash')}
                views = checkpoint_writer.source_from_extraction(record)
                if views is not None:
                    context['retained_fragments'] = views
                return context

    def retain(fragments):
        if source.content_kind == "boom":
            fragments = prose_export_fragments(fragments)
        record = extraction_record(envelope, fragments, contract)
        if checkpoint_writer is not None:
            if not checkpoint_writer.stage_extraction(record):
                raise _error('formation_extraction_required')
            return
        # Only synchronous work without a processing attempt writes the document.
        if envelope.get(KEY) == record:
            return
        if expected_revision is not None:
            from src.vorming.source_selection_authorization_v1 import authorize
            import time
            with console._reprocessing_transaction(source.snapshot_id):
                console._assert_source_work_unchanged(envelope, expected_revision,
                                                      'published_objects_must_not_be_rewritten')
                current = deepcopy(console._envelope(source.snapshot_id))
                authorize(console, actor_id, current)
                if deadline is not None and time.monotonic() >= deadline:
                    raise _error('processing_attempt_expired')
                current[KEY] = record
                console._commit_prepared_store(envelopes={source.snapshot_id: current}, snapshot_id=source.snapshot_id)
        # Update only the producing prepared value after a successful checkpoint.
        # Activation compares this value with the same existing durable envelope.
        envelope[KEY] = deepcopy(record)
    context['extraction_checkpoint'] = retain
    return context
