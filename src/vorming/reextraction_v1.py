"""Reprocess a frozen, unpublished source without replacing human review work."""
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.ingest.document_registration_v1 import CAPTURED
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.decision_successor_v1 import assert_parent_current
from src.review.revision_workflow import current_revisions, diff_objects, lineage_evidence, reprocessed_history
from src.settings.quality_evidence_v1 import record_processing
from src.vorming import processing_retry_v1 as retry
from src.vorming.attempt_diagnostics_v1 import merge_diagnostics
from src.vorming.bounded_formation_v1 import formation_progress, pending_source_extent
from src.vorming.decision_tree_route_v1 import has_recorded_route
from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
from src.vorming.processing_trace_v1 import observe
from src.vorming.recoverable_formation_v1 import preserve_unchanged
from src.vorming.semantic_replay_v1 import SEMANTIC_REPLAY_SPEC_KEY
from src.vorming.source_objects_v1 import prepare_source_objects
from src.vorming.source_preparation_context_v1 import build_formation_context
from src.vorming.source_processing_configuration_v1 import active_configuration, configuration
from src.vorming.source_reference_primitives_v1 import ROLE_KEY, LINKS_KEY
from src.vorming.source_selection_authorization_v1 import authorize
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED


@dataclass(frozen=True, kw_only=True)
class _SourceRevision:
    """Inputs to recheck under the write lock after the provider has returned."""

    actor_id: str
    snapshot_id: str
    envelope: dict
    expected_revision: str
    attempt_id: str | None
    attempt: dict | None
    claim_token: str | None
    deadline: float | None


def has_review_work(rows):
    """Machine retirement of a same-source candidate alone does not block a rerun."""
    for row in rows:
        status = (row.get("governance") or {}).get("validation_status")
        if status not in {None, "needs_review"}:
            if status != "superseded" or (lineage_evidence(row) or {}).get("reason") != "same-source candidate retirement":
                return True
        metadata = row.get("metadata") or {}
        if ROLE_KEY in metadata or LINKS_KEY in metadata or (metadata.get("passage_register") or {}).get("source") == "review":
            return True
    return False


def _reserve_reextraction(console, actor_id, snapshot_id, envelope, expected_revision):
    limits = console._processing_limits()
    deadline = time.monotonic() + limits.attempt
    with console._reprocessing_transaction(snapshot_id):
        authorize(console, actor_id, console._envelope(snapshot_id))
        console._assert_source_work_unchanged(envelope, expected_revision, "published_objects_must_not_be_rewritten")
        reserved = deepcopy(console._processing_command_envelope(snapshot_id))
        retry.require_task_storage(reserved)
        active = active_configuration(console)
        # #630 reconcile: retry.reserve() reads the active configuration; the envelope keeps its own.
        had, previous = "processing_configuration" in reserved, reserved.get("processing_configuration")
        reserved["processing_configuration"] = active
        try:
            attempt, _ = retry.reserve(reserved, command_id=uuid.uuid4().hex, actor_id=actor_id,
                                 revision=expected_revision, clock=retry.now(), limits=limits, kind="reextract")
        finally:
            if had:
                reserved["processing_configuration"] = previous
            else:
                reserved.pop("processing_configuration", None)
        attempt["processing_configuration"] = active  # RESV-1: attempt only; envelope unchanged
        console._commit_prepared_store(envelopes={snapshot_id: reserved}, snapshot_id=snapshot_id)
    return console._execute_source_attempt(actor_id=actor_id, snapshot_id=snapshot_id, attempt=attempt, deadline=deadline)


def _completion_evidence(original, prepared):
    """Keep only the progress and stop evidence needed after archiving producer inputs."""
    replay = prepared.get("semantic_replay") or {}
    before = (original.get("semantic_replay") or {}).get("provider_evidence") or {}
    after = replay.get("provider_evidence") or {}
    old = before.get("formation_progress") or formation_progress(before)
    new = after.get("formation_progress") or formation_progress(after)
    old_extent = pending_source_extent(before)
    new_extent = pending_source_extent(after)
    progress = (
        new.get("terminal_task_count", 0) > old.get("terminal_task_count", 0)
        or new.get("pending_task_count", 0) < old.get("pending_task_count", 0)
        or new_extent["unknown_pending_count"] < old_extent["unknown_pending_count"]
        or (new_extent["unknown_pending_count"] == old_extent["unknown_pending_count"]
            and new_extent["pending_source_char_count"] < old_extent["pending_source_char_count"])
    )
    components = (replay.get("identity") or {}).get("components") or {}
    calls = [after, *(after.get("supplementary_calls") or [])]
    return progress, {"semantic_replay": {
        "identity": {"components": {"semantic_contract_version": components.get("semantic_contract_version")}},
        "provider_evidence": {
            "formation_incomplete": after.get("formation_incomplete"),
            "supplementary_calls": [{"error_code": c["error_code"]} for c in calls if c.get("error_code")],
        },
    }}


def _active_attempt(envelope, attempt_id, claim_token):
    attempt = retry.assert_active(envelope, attempt_id, retry.now())
    dispatch = attempt.get("dispatch") or {}
    if dispatch.get("token") != claim_token or (
            dispatch and (dispatch.get("state") != "claimed" or not claim_token)):
        raise ConsoleError("processing_command_conflict")
    return attempt


def reextract_unpublished(console, *, actor_id, snapshot_id, attempt_id, deadline, claim_token,
                          clock, task_store, prepare_cards):
    with console._reprocessing_transaction(snapshot_id):
        envelope = deepcopy(console._processing_command_envelope(snapshot_id, attempt_id=attempt_id))
        account = authorize(console, actor_id, envelope)
        require_annotation_command(envelope)
    if '_document_inputs' in envelope:
        # Check ownership before loading source data. The execution read refreshes
        # the attempt, so its claim is checked again before processing.
        if attempt_id is not None:
            _active_attempt(envelope, attempt_id, claim_token)
        envelope = console.workflow_document_store.processing_execution_input(envelope)
    if attempt_id is None and envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
        return console.retry_pre_review(actor_id=actor_id, snapshot_id=snapshot_id, command_id=uuid.uuid4().hex)
    if (envelope["class"] == "beslisboom" and not has_recorded_route(envelope)
            and (envelope.get("decision_unit_contract") or "decision_graph" in envelope
                 or console.snapshot_objects(snapshot_id))):
        # Formed under the retired route: re-forming needs an explicit successor revision.
        raise ConsoleError("decision_tree_legacy_route_retired")
    _, expected_revision = console.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
    attempt = None
    if attempt_id is not None:
        attempt = _active_attempt(envelope, attempt_id, claim_token)
        if attempt["actor_id"] != actor_id or attempt["source_hash"] != envelope["sha256"]:
            raise ConsoleError("processing_command_conflict")
        if attempt["expected_revision"] != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=expected_revision)
        if (attempt.get("kind", "retry") == "retry" and (envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED
                or console.snapshot_objects(snapshot_id) or console._bindings.get(snapshot_id))):
            raise ConsoleError("pre_review_retry_existing_work")
    if console._bindings.get(snapshot_id) or has_review_work(console.snapshot_objects(snapshot_id)):
        raise ConsoleError("pre_review_retry_existing_work")
    processing_started = clock()
    if console.snapshot_is_published(snapshot_id):
        raise ConsoleError("published_objects_must_not_be_rewritten")
    if attempt_id is None and console._bounded_semantic_preparation(envelope["content_kind"], envelope["class"]):
        return _reserve_reextraction(console, actor_id, snapshot_id, envelope, expected_revision)

    source = _SourceRevision(
        actor_id=actor_id, snapshot_id=snapshot_id, envelope=envelope, expected_revision=expected_revision,
        attempt_id=attempt_id, attempt=attempt, claim_token=claim_token, deadline=deadline,
    )
    freeze_path, freeze_bytes = console._verified_source_bytes(envelope)
    fragments, spec = console._fragments_and_spec(
        envelope["content_kind"],
        freeze_path,
        data=freeze_bytes,
        document_id=envelope["document_id"],
        source_id=envelope["source_id"],
        title=envelope["title"],
        family=envelope["family"],
        class_=envelope["class"],
        formation_context=build_formation_context(console, envelope=envelope,
            actor_id=actor_id, expected_revision=expected_revision,
            attempt=attempt, deadline=deadline),
    )
    replay_record = spec.pop(SEMANTIC_REPLAY_SPEC_KEY, None)
    objects = prepare_source_objects(
        envelope, spec, fragments, tree=envelope["class"] == "beslisboom",
        review_policy=envelope.get("review_policy") or None,
    )
    prepared_envelope = deepcopy(envelope)
    if '_document_inputs' in envelope:
        # Source-only legacy input is a read projection. Committed runs
        # already belong to the archive; this producer emits only its run.
        prepared_envelope.pop('quality_processing_runs',None)
    if attempt_id is not None and attempt.get("kind") == "resume":
        objects = preserve_unchanged(objects, console.snapshot_objects(snapshot_id))
    if review_path_for_klasse(envelope["class"]) != "boom":
        objects = reprocessed_history(console._load_objects(snapshot_id, remember=False), objects,
                                      snapshot_id=snapshot_id, actor=account["username"])
    if isinstance(replay_record, dict):
        prepared_envelope["semantic_replay"] = deepcopy(replay_record)
    prepared_envelope["state"] = CAPTURED
    prepared_envelope["publication_eligibility"] = (
        "eligible_for_transform_and_review"
        if prepared_envelope.get("immutable_storage_locator")
        else "blocked_pending_immutable_storage"
    )
    prepared_envelope.pop("processing_blocker", None)
    record_processing(prepared_envelope, current_revisions(objects, snapshot_id=snapshot_id), fragments=fragments, replay=replay_record,
                      started_at=processing_started)
    if attempt_id is not None:
        prepared_envelope["quality_processing_runs"][-1]["attempt_id"] = attempt_id
    if attempt_id is not None and attempt.get("kind", "retry") == "retry":
        if not any((obj.get("metadata") or {}).get("admission", {}).get("gate_result") == "allowed"
                   for obj in objects if obj.get("object_type") not in {"document", "heading"}):
            raise ConsoleError("pre_review_no_reviewable_candidates")
    replaces_snapshot_id = str(prepared_envelope.get("replaces_snapshot_id") or "")
    if replaces_snapshot_id:
        prepared_envelope["object_diff"] = diff_objects(
            console.snapshot_objects(replaces_snapshot_id),
            objects,
        )
    if attempt_id is not None:
        prepared_envelope = task_store(console.workflow_document_store).activation_envelope(prepared_envelope, attempt_id)
    review_card_preparation = prepare_cards(console.workflow_document_store, prepared_envelope, objects, fragments)
    # Full source/replay/quality preparation is finished before the outer
    # document transaction. The commit receives only refs and observations.
    progress_made, stop_input = _completion_evidence(envelope, prepared_envelope)
    if '_document_inputs' in prepared_envelope:
        prepared_envelope = console.workflow_document_store.prepare_producer_inputs(prepared_envelope)
    return _activate(
        console, source, prepared_envelope, objects, review_card_preparation,
        replay_record=replay_record, progress_made=progress_made, stop_input=stop_input,
    )


def _activate(console, source: _SourceRevision, prepared_envelope, objects, review_card_preparation,
              *, replay_record, progress_made, stop_input):
    snapshot_id, actor_id = source.snapshot_id, source.actor_id
    envelope, expected_revision = source.envelope, source.expected_revision
    attempt_id, attempt, deadline = source.attempt_id, source.attempt, source.deadline
    with console._reprocessing_transaction(snapshot_id):
        console._reload_store_locked()
        if attempt_id is not None:
            current = console._processing_command_envelope(snapshot_id, attempt_id=attempt_id)
            active = _active_attempt(current, attempt_id, source.claim_token)
            if active["actor_id"] != actor_id or active["source_hash"] != envelope["sha256"] or active.get("source_version", envelope["version"]) != envelope["version"]:
                raise ConsoleError("processing_command_conflict")
            if deadline is not None and time.monotonic() >= deadline:
                raise ConsoleError("processing_attempt_expired")
        console._assert_source_work_unchanged(envelope, expected_revision, "published_objects_must_not_be_rewritten")
        if envelope.get("successor_guard"):
            assert_parent_current(console, envelope)
        console._verified_source_bytes(envelope)
        if attempt and attempt.get("command_id") == "ingest-" + snapshot_id:
            console._require_role(actor_id, "researcher")
        authorize(console, actor_id, console._envelope(snapshot_id))
        if attempt_id is not None:
            if attempt.get("processing_configuration") and attempt["processing_configuration"] != configuration(console):
                raise ConsoleError("processing_configuration_changed")
            current = console._processing_command_envelope(snapshot_id, attempt_id=attempt_id)
            _active_attempt(current, attempt_id, source.claim_token)
            if deadline is not None and time.monotonic() >= deadline:
                raise ConsoleError("processing_attempt_expired")
            merge_diagnostics(prepared_envelope, current)
            retry.finish(prepared_envelope, attempt_id, state="succeeded", budget_aware=True, formation_input=stop_input)
            stored = next(a for a in prepared_envelope["processing_attempts"] if a["attempt_id"] == attempt_id)
            if stored.get("kind") == "resume":
                stored["formation_progress_made"] = progress_made
            transport = (replay_record or {}).get("provider_evidence", {}).get("transport", {})
            if (replay_record or {}).get("semantic_execution") == "replay":
                stored["replayed_call_id"] = transport.get("call_id")
            else:
                retry.attach_transport(stored, transport)
        console._commit_prepared_store(
            objects=(snapshot_id, objects),
            envelopes={snapshot_id: prepared_envelope},
            bindings={snapshot_id: []},
            expected_revision=expected_revision,
            review_card_preparation=review_card_preparation,
            formation_activation_ref=(next(reversed(prepared_envelope.get('processing_attempts') or []), {}).get('diagnostic') or {}).get('formation_evidence_ref'),
        )
    if attempt_id is not None:
        observe('processing_finished', snapshot_id, stored)
    if '_document_inputs' in prepared_envelope:
        return console._receipt(console._envelope(snapshot_id))
    return console._receipt(prepared_envelope)
