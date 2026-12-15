"""Reserve and activate the first processing attempt for a direct upload."""
import time
import uuid
from copy import deepcopy

from src.console_error import ConsoleError
from src.ingest.document_registration_v1 import PendingFormation, create_registration, existing_registration
from src.review.revision_workflow import diff_objects
from src.settings.quality_evidence_v1 import record_processing
from src.vorming.attempt_diagnostics_v1 import merge_diagnostics
from src.vorming import processing_retry_v1 as retry
from src.vorming.semantic_replay_v1 import SEMANTIC_REPLAY_SPEC_KEY
from src.vorming.source_objects_v1 import prepare_source_objects
from src.vorming.source_preparation_context_v1 import build_formation_context
from src.vorming.source_processing_configuration_v1 import active_configuration
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED

PROCESSING_IN_PROGRESS = "pre_review_llm_processing_in_progress"


def process_initial_source(console, registration: PendingFormation, *, data, review_path,
                           review_policy, clock, task_store, prepare_cards):
    """Reserve bounded work under lock, then prepare outside the write transaction."""
    envelope = registration.envelope
    stored_path, previous = registration.stored_path, registration.previous
    snapshot_id = envelope["snapshot_id"]
    actor_id = envelope["uploader_account_id"]
    kind, class_ = envelope["content_kind"], envelope["class"]
    attempt = expected_envelope = None
    attempt_id = None
    attempt_deadline = None
    initial_eligibility = envelope["publication_eligibility"]
    expected_revision = None
    if console._bounded_semantic_preparation(kind, class_):
        limits = console._processing_limits()
        attempt_deadline = time.monotonic() + limits.attempt
        with console._store_write_lock():
            prior = existing_registration(console, envelope)
            if prior is not None:
                return console._receipt(prior)
            expected_revision = console.workflow_document_store.revision_for_rows([])
            envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
            envelope["processing_blocker"] = PROCESSING_IN_PROGRESS
            envelope["processing_configuration"] = active_configuration(console)
            attempt, _ = retry.reserve(envelope, command_id=uuid.uuid4().hex, actor_id=actor_id,
                revision=expected_revision, clock=retry.now(), limits=limits, kind="ingest")
            attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
            attempt_id = attempt["attempt_id"]
            prior = create_registration(console, envelope)
            if prior is not None:
                return console._receipt(prior)
            expected_revision = console.objects_revision(snapshot_id)
        expected_envelope = deepcopy(console._envelope(snapshot_id))
    with console._source_attempt_failure(snapshot_id, attempt_id):
        processing_started = clock()
        try:
            fragments, spec = console._fragments_and_spec(
                kind,
                stored_path,
                data=data,
                document_id=envelope["document_id"],
                source_id=envelope["source_id"],
                title=envelope["title"],
                family=envelope["family"],
                class_=class_,
                formation_context=build_formation_context(console, envelope=envelope,
                    actor_id=actor_id, expected_revision=expected_revision,
                    attempt=attempt, deadline=attempt_deadline,
                    expected_envelope=expected_envelope),
            )
        except ConsoleError as exc:
            if not exc.code.startswith(("pre_review_llm_", "docling_")):
                raise
            if attempt_id:
                console._record_processing_failure(snapshot_id, attempt_id, exc)
                return console._receipt(console._envelope(snapshot_id))
            blocked_envelope = deepcopy(envelope)
            blocked_envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
            blocked_envelope["processing_blocker"] = exc.code
            record_processing(blocked_envelope, [], fragments=[], replay=None,
                              started_at=processing_started, outcome="blocked", reason=exc.code)
            console._commit_prepared_store(
                envelopes={snapshot_id: blocked_envelope},
                snapshot_id=snapshot_id,
            )
            return console._receipt(blocked_envelope)

        replay_record = spec.pop(SEMANTIC_REPLAY_SPEC_KEY, None)
        if isinstance(replay_record, dict):
            envelope["semantic_replay"] = deepcopy(replay_record)

        objects = prepare_source_objects(
            envelope, spec, fragments, tree=review_path == "boom", review_policy=review_policy,
        )
        if previous:
            envelope["object_diff"] = diff_objects(
                console.snapshot_objects(previous["snapshot_id"]),
                objects,
            )
        record_processing(envelope, objects, fragments=fragments, replay=replay_record,
                          started_at=processing_started)
        if attempt_id:
            envelope["quality_processing_runs"][-1]["attempt_id"] = attempt_id
            envelope["publication_eligibility"] = initial_eligibility
            envelope.pop("processing_blocker", None)
            envelope = task_store(console.workflow_document_store).activation_envelope(envelope, attempt_id)
        cards = prepare_cards(console.workflow_document_store, envelope, objects, fragments)
        return _activate(
            console, envelope, objects, cards, replay_record,
            attempt_id=attempt_id, deadline=attempt_deadline,
            expected_envelope=expected_envelope, expected_revision=expected_revision,
        )


def _assert_current(console, snapshot_id, attempt_id, deadline):
    retry.assert_active(console._envelope(snapshot_id), attempt_id, retry.now())
    if time.monotonic() >= deadline:
        raise ConsoleError("processing_attempt_expired")


def _activate(console, envelope, objects, cards, replay_record, *,
              attempt_id, deadline, expected_envelope, expected_revision):
    snapshot_id = envelope["snapshot_id"]
    actor_id = envelope["uploader_account_id"]
    ingest_command = envelope.get("ingest_command")
    try:
        transaction = console._reprocessing_transaction(snapshot_id) if attempt_id else console._store_write_lock()
        with transaction:
            if attempt_id:
                _assert_current(console, snapshot_id, attempt_id, deadline)
                console._assert_source_work_unchanged(expected_envelope, expected_revision, "published_objects_must_not_be_rewritten")
                console._require_role(actor_id, "researcher")
                console._verified_source_bytes(expected_envelope)
                _assert_current(console, snapshot_id, attempt_id, deadline)
                merge_diagnostics(envelope, console._envelope(snapshot_id))
                retry.finish(envelope, attempt_id, state="succeeded", budget_aware=True)
                retry.attach_transport(next(a for a in envelope["processing_attempts"] if a["attempt_id"] == attempt_id),
                                 (replay_record or {}).get("provider_evidence", {}).get("transport", {}))
            console._commit_prepared_store(
                objects=(snapshot_id, objects), envelopes={snapshot_id: envelope},
                expected_revision=expected_revision if attempt_id else "" if ingest_command else None,
                review_card_preparation=cards,
                formation_activation_ref=(next(reversed(envelope.get('processing_attempts') or []), {}).get('diagnostic') or {}).get('formation_evidence_ref'),
            )
    except ConsoleError:
        if not ingest_command or attempt_id:
            raise
        try:
            prior = console._envelope(snapshot_id)
        except ConsoleError as exc:
            if exc.code != "unknown_snapshot":
                raise
            prior = None
        if prior and prior.get("ingest_command") == ingest_command:
            return console._receipt(prior)
        raise
    return console._receipt(envelope)
