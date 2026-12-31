"""Eligibility, reservation and one-time recovery grants for interrupted formation."""
import time
import uuid
from copy import deepcopy

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.vorming import processing_retry_v1 as attempts
from src.vorming.bounded_formation_v1 import VERSION as TASK_VERSION
from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
from src.vorming.human_annotation_recovery_v1 import current_build_stop
from src.vorming.prose_transition_contract_v1 import current
from src.vorming.recoverable_formation_v1 import VERSION, incomplete
from src.vorming.reextraction_v1 import has_review_work
from src.vorming.source_processing_configuration_v1 import active_configuration
from src.vorming.source_selection_authorization_v1 import authorize
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED, assert_resume_configuration


def can_resume_formation(console, snapshot_id, *, envelope=None):
    envelope = console._processing_envelope(snapshot_id) if envelope is None else envelope
    if current(envelope) is not None:
        return False
    if envelope.get("processing_storage") == "task-v1" and any(
            (a.get("diagnostic") or {}).get("validator_input_ref") for a in envelope.get("processing_attempts") or []):
        latest = next(reversed(envelope.get("processing_attempts") or []), {})
        contract = ((latest.get("diagnostic") or {}).get("semantic_identity") or {}).get("components", {}).get("semantic_contract_version", "")
        pending = bool((latest.get("diagnostic") or {}).get("validator_input_ref")
            and (latest.get("state") != "succeeded" or incomplete(envelope))
            and VERSION in contract and TASK_VERSION in contract)
    else:
        contract = ((envelope.get("semantic_replay") or {}).get("identity") or {}).get("components", {}).get("semantic_contract_version", "")
        pending = incomplete(envelope) and VERSION in contract and TASK_VERSION in contract
    # Legacy partial activation may have left unreviewed objects before
    # cutover. Preserve the existing human-work guard for both formats.
    return bool(pending
        and not console.snapshot_is_published(snapshot_id)
        and not console.object_review_bindings(snapshot_id)
        and not has_review_work(console._read_current_objects(snapshot_id)))

def _resume_revision(console, snapshot_id, envelope, duplicate, expected_revision):
    if not duplicate:
        if not console._can_resume_formation(snapshot_id):
            raise ConsoleError("pre_review_retry_existing_work")
        revision = console.objects_revision(snapshot_id)
        if revision != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
        envelope["processing_configuration"] = assert_resume_configuration(console, envelope)
    return expected_revision


def _retry_revision(console, snapshot_id, envelope, command_id):
    if console.snapshot_is_published(snapshot_id):
        raise ConsoleError("published_objects_must_not_be_rewritten")
    objects, revision = console.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
    if not any(a["command_id"] == command_id for a in envelope.get(attempts.KEY, [])):
        if envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED:
            raise ConsoleError("pre_review_reprocess_not_required")
        if objects or console._bindings.get(snapshot_id):
            raise ConsoleError("pre_review_retry_existing_work")
        envelope["processing_configuration"] = active_configuration(console)
    return revision


def _duplicate_result(console, envelope, attempt, kind, revision):
    if kind == "resume" and (attempt["kind"] != kind or attempt["expected_revision"] != revision):
        raise ConsoleError("processing_command_conflict")
    if attempt["state"] in {"succeeded", "incomplete_budget"}:
        return console._receipt(console._envelope(envelope["snapshot_id"]))
    if attempt["state"] == "running":
        raise ConsoleError("processing_attempt_in_progress")
    if kind == "resume":
        raise ConsoleError(attempt.get("error_code") or "processing_dependency_failed")
    error = ConsoleError(attempt["error_code"], attempt.get("validation_code") or attempt["error_code"])
    error.pre_review_diagnostics = {
        "reference": attempt.get("processing_reference"), "reason_code": attempt.get("validation_code"),
    }
    raise error


def recover(console, *, actor_id, snapshot_id, command_id, kind, expected_revision=None):
    """Authorize even a duplicate. Execute fresh work only after the reservation commits."""
    limits = console._processing_limits()
    deadline = time.monotonic() + limits.attempt
    with console._reprocessing_transaction(snapshot_id):
        if kind == "resume":
            # Include the requested command even if it is already in the processing archive.
            original = console._processing_command_envelope(snapshot_id, command_id=command_id)
        elif kind == "retry":
            original = console._processing_command_envelope(snapshot_id)
        else:
            raise ValueError("Unknown recovery command")
        envelope = deepcopy(original)
        authorize(console, actor_id, envelope)
        require_annotation_command(envelope)
        if kind == "resume":
            duplicate = any(a["command_id"] == command_id for a in envelope.get(attempts.KEY, []))
            revision = _resume_revision(console, snapshot_id, envelope, duplicate, expected_revision)
        else:
            revision = _retry_revision(console, snapshot_id, envelope, command_id)
        attempts.require_task_storage(envelope)
        attempt, fresh = attempts.reserve(
            envelope, command_id=command_id, actor_id=actor_id, revision=revision,
            clock=attempts.now(), limits=limits, kind=kind,
        )
        if fresh:
            if kind == "retry" and not envelope.get("processing_configuration"):
                raise ConsoleError("processing_configuration_unavailable")
            attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
        console._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
    if not fresh:
        return _duplicate_result(console, envelope, attempt, kind, revision)
    return console._execute_source_attempt(
        actor_id=actor_id, snapshot_id=snapshot_id, attempt=attempt, deadline=deadline,
    )


def authorize_processing_recovery(console, *, actor_id, snapshot_id, reason, build_attempt_id, connection):
    """One grant per blocked snapshot; consumption belongs to reservation."""
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ConsoleError("processing_recovery_reason_required")
    with console._reprocessing_transaction(snapshot_id):
        account = console._account(actor_id, current=True)
        if account.get("retirement"):
            raise ConsoleError("not_authenticated")
        if "publisher" not in account["roles"]:
            raise ConsoleError("publisher_role_required")
        envelope = deepcopy(console._processing_command_envelope(snapshot_id))
        if actor_id not in envelope.get("named_reviewers", []) and actor_id != envelope.get("uploader_account_id"):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if console.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_objects_must_not_be_rewritten")
        objects, revision = console.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
        if build_attempt_id is not None:
            con = connection()
            if con is None or not current_build_stop(con, snapshot_id, build_attempt_id):
                raise ConsoleError("processing_recovery_not_required")
        elif (not console._can_resume_formation(snapshot_id)
                and (envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED or objects
                     or console._bindings.get(snapshot_id))):
            raise ConsoleError("pre_review_retry_existing_work")
        attempts.expire_running(envelope, attempts.now())
        history = envelope.get(attempts.KEY) or []
        if history and history[-1].get("error_code") in {"pre_review_llm_input_limit_exceeded", "pre_review_llm_output_limit_exceeded"}:
            raise ConsoleError("processing_structural_limit")
        retry_policy = console._processing_limits()
        retry_status = attempts.status(envelope, policy=retry_policy)
        if retry_status["retry_attempts_used"] < retry_policy.max_attempts or any(a["state"] == "running" for a in history):
            raise ConsoleError("processing_recovery_not_required")
        if envelope.get("processing_recovery"):
            raise ConsoleError("processing_recovery_already_authorized")
        grant = {"authorization_id": "pra_" + uuid.uuid4().hex, "actor_id": actor_id,
                 "reason": reason.strip(), "authorized_at": attempts.now().isoformat(),
                 "source_hash": envelope["sha256"], "source_version": envelope["version"],
                 "revision": revision, "consumed_by": None}
        envelope["processing_recovery"] = grant
        console._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
        return deepcopy(grant)
