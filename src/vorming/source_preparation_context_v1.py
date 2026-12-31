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
                            attempt=None, deadline=None, expected_envelope=None) -> FormationContext:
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
    if attempt is not None:
        # Legacy synchronous ingest reserves an absent object's revision before
        # registration, then fences the actual empty-set revision for activation.
        # Only that caller supplies its separate registration baseline.
        initial_registration = (expected_envelope is not None
                                and attempt.get('kind') == 'ingest'
                                and attempt['expected_revision'] == '')
        if (attempt['actor_id'] != actor_id or attempt['source_hash'] != source.sha256
                or attempt.get('source_version', source.version) != source.version
                or (attempt['expected_revision'] != expected_revision and not initial_registration)
                or deadline is None):
            raise _error('processing_command_conflict')
    diagnostic = (attempt or {}).get('diagnostic') or {}
    reference = diagnostic.get('validator_input_ref')
    resume = bool(attempt and (attempt.get('kind') == 'resume'
                               or (leased(attempt) and 'validator_input_ref' in diagnostic)))
    if resume:
        if 'validator_input_ref' in diagnostic:
            if not isinstance(reference, dict) or not all(reference.get(key) for key in
                    ('artifact_id', 'context_id', 'validator_input_hash')):
                raise _error('source_preparation_checkpoint_required')
        elif not envelope.get('semantic_replay'):
            raise _error('source_preparation_checkpoint_required')
    checkpoint_writer = console._diagnostic_writer(source.snapshot_id, attempt['attempt_id'] if attempt else None)
    if hasattr(checkpoint_writer,'claim_token') and checkpoint_writer.claim_token != (attempt.get('dispatch') or {}).get('token'):
        raise _error('processing_command_conflict')
    if resume:
        if reference != getattr(checkpoint_writer, 'input_reference', None):
            raise _error('processing_command_conflict')
        if reference:
            checkpoint_writer.validate_resume_input()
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
    staged_extraction = getattr(checkpoint_writer, 'staged_extraction', None)
    if staged_extraction is not None:
        context['retained_fragments'] = stored_extraction({**envelope, KEY:staged_extraction}, required_contract=contract)
    if not fresh_extraction and staged_extraction is None:
        retained = stored_extraction(envelope, required_contract=contract)
        if retained is None and source.content_kind == 'pdf':
            from src.vorming.docling_contract_v1 import stored_fragments
            retained = stored_fragments(envelope)
        if retained is not None:
            context['retained_fragments'] = retained
            # Verified committed extraction needs no second full reconstruction
            # of the extraction checkpoint. Explicit reextract stays below.
            if KEY in envelope:
                context['extraction_reuse_summary']={k:envelope[KEY][k] for k in ('record_hash','fragments_hash')}
                if hasattr(checkpoint_writer,'source_from_extraction'):
                    views=checkpoint_writer.source_from_extraction(envelope[KEY])
                    if views is not None:
                        context['retained_fragments']=views
                return context

    def retain(fragments):
        if source.content_kind == "boom":
            fragments = prose_export_fragments(fragments)
        record = extraction_record(envelope, fragments, contract)
        summary = {key: record[key] for key in ('record_hash', 'fragments_hash')}
        if hasattr(checkpoint_writer, 'stage_extraction') and checkpoint_writer.stage_extraction(record):
            return
        if envelope.get(KEY) == record:
            if context['diagnostic_checkpoint']:
                context['diagnostic_checkpoint']('extraction_reused', {'extraction_checkpoint': summary})
            return
        if attempt is not None or expected_revision is not None:
            from src.vorming.processing_retry_v1 import assert_active, now
            from src.vorming.source_selection_authorization_v1 import authorize
            from src.vorming.source_processing_configuration_v1 import configuration
            import time
            with console._reprocessing_transaction(source.snapshot_id):
                console._assert_source_work_unchanged(expected_envelope or envelope, expected_revision,
                                                      'published_objects_must_not_be_rewritten')
                current = deepcopy(console._envelope(source.snapshot_id))
                active = assert_active(current, attempt['attempt_id'], now()) if attempt else None
                authorize(console, actor_id, current)
                if active is not None and (active['actor_id'] != actor_id or active['source_hash'] != source.sha256
                        or active['expected_revision'] != attempt['expected_revision']
                        or (leased(active)
                            and (active.get('dispatch') or {}).get('token') != (attempt.get('dispatch') or {}).get('token'))):
                    raise _error('processing_command_conflict')
                # #628 F3: a deploy between reserve and execute MOET give processing_configuration_changed.
                if active is not None and active.get('processing_configuration') and active['processing_configuration'] != configuration(console):
                    raise _error('processing_configuration_changed')
                if deadline is not None and time.monotonic() >= deadline:
                    raise _error('processing_attempt_expired')
                current[KEY] = record
                if active is not None:
                    from src.vorming.attempt_diagnostics_v1 import checkpoint
                    checkpoint(active, 'extraction_checkpoint', {'extraction_checkpoint': summary})
                console._commit_prepared_store(envelopes={source.snapshot_id: current}, snapshot_id=source.snapshot_id)
        # Update only the producing prepared value after a successful checkpoint.
        # Activation compares this value with the same existing durable envelope.
        envelope[KEY] = deepcopy(record)
        if expected_envelope is not None:
            expected_envelope[KEY] = deepcopy(record)
    context['extraction_checkpoint'] = retain
    return context
