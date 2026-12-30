"""Route direct document uploads through receipt before any permitted processing."""
from src.console_error import ConsoleError
from src.ingest.document_registration_v1 import (
    ValidatedUpload, document_receipt, register_source,
)
from src.ingest.source_validation_v1 import (
    ISO_DATE_RE, SOURCE_VERSION_RE, STORE_DIGEST_RE, normalize_ingest_source_date,
    resolve_source, safe_path_token, validate_ingest_source_version,
)
from src.integrity_kernel import sha256_bytes
from src.review.beslisboom_path_v1 import CLOSED_KLASSEN, review_path_for_klasse
from src.review.ingest_review_v1 import resolve_ingest_review


def receive_document(
    console, *, receive_only, boundary, guard, store_source, clock, console_version,
    **command,
):
    """Tree formation requires an explicit annotation command, including on direct upload."""
    console._require_role(command["actor_id"], "researcher")
    store = getattr(console, "workflow_document_store", None)
    if store is None:
        raise ConsoleError("document_inputs_postgres_required")
    upload = _prepare_upload(console, **command)
    start_processing = not receive_only and upload.class_ != "beslisboom"
    receipt, created = register_source(
        console, upload, boundary=boundary, guard=guard, store_source=store_source,
        clock=clock, console_version=console_version, start_processing=start_processing,
    )
    if not start_processing:
        return receipt
    sid = receipt["snapshot_id"]
    if not created:
        # The document header can still say "not started" after a failed task.
        current = console._processing_command_envelope(sid)
        latest = next(reversed(current.get("processing_attempts") or []), {})
        if latest.get("state") == "failed" and latest.get("error_code"):
            return {**receipt, "processing_blocker": latest["error_code"]}
        return receipt
    actor_id = upload.actor_id
    attempt, fresh = console.reserve_source_selection(
        actor_id=actor_id, snapshot_id=sid, command_id="ingest-" + sid,
        expected_revision=store.revision_for_rows([]),
    )
    if fresh:
        try:
            console.execute_source_selection(actor_id=actor_id, snapshot_id=sid, attempt=attempt)
        except ConsoleError as error:
            # Synchronous upload returns the durable receipt on provider failure.
            if not error.code.startswith(("pre_review_llm_", "docling_")):
                raise
            if console.processing_status(sid)["state"] != "failed":
                raise
            return document_receipt({**console._envelope(sid), "processing_blocker": error.code})
    return document_receipt(console._envelope(sid))


def _prepare_upload(
    console, *, actor_id, ingest_kind, title, version, date, live_url, class_, family,
    named_reviewers, filename, data, content_type, url, replaces_snapshot_id,
    review_policy, review_choice, source_status, command_id, revision_reason,
) -> ValidatedUpload:
    if source_status not in {"unknown", "established", "draft"}:
        raise ConsoleError("invalid_source_status")
    if ingest_kind not in {"new", "new_version"}:
        raise ConsoleError("invalid_ingest_kind")
    if class_ not in CLOSED_KLASSEN:
        raise ConsoleError("invalid_class")
    with console._store_write_lock():
        console._reload_store_locked()
        family_hook = console.resolve_family_label(family, required_code="ingest_fields_required")
    if not title.strip():
        raise ConsoleError("ingest_fields_required")
    source_version = safe_path_token(
        validate_ingest_source_version(version),
        pattern=SOURCE_VERSION_RE,
        code="invalid_source_version",
    )
    source_date = safe_path_token(
        normalize_ingest_source_date(date),
        pattern=ISO_DATE_RE,
        code="invalid_source_date",
    )
    reviewers, review_policy, review_configuration = resolve_ingest_review(
        console, actor_id=actor_id, class_=class_, named_reviewers=named_reviewers,
        review_choice=review_choice, review_policy=review_policy,
    )
    review_path = review_path_for_klasse(class_)
    data, filename, kind = resolve_source(
        data=data, filename=filename, content_type=content_type, url=url, live_url=live_url,
        review_path=review_path, has_review_policy=review_policy is not None, fetch_url=console.url_fetcher,
    )
    digest = safe_path_token(sha256_bytes(data), pattern=STORE_DIGEST_RE)
    upload = ValidatedUpload(
        actor_id=actor_id, command_id=command_id, digest=digest, filename=filename,
        kind=kind, data=data, title=title, source_version=source_version, source_date=source_date,
        class_=class_, family_hook=family_hook, reviewers=reviewers, review_policy=review_policy,
        review_configuration=review_configuration, source_status=source_status,
        live_url=live_url or url or "", ingest_kind=ingest_kind, replaces_snapshot_id=replaces_snapshot_id,
        revision_reason=revision_reason,
    )
    return upload
