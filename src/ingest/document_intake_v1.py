"""Route direct document uploads through receipt before any permitted processing."""
from src.console_error import ConsoleError
from src.ingest.document_registration_v1 import (
    PendingFormation, ValidatedUpload, command_snapshot_id, document_receipt, register_source,
)
from src.ingest.initial_formation_v1 import process_initial_source
from src.ingest.source_validation_v1 import (
    ISO_DATE_RE, SOURCE_VERSION_RE, STORE_DIGEST_RE, normalize_ingest_source_date,
    resolve_source, safe_path_token, validate_ingest_source_version,
)
from src.integrity_kernel import sha256_bytes
from src.review.beslisboom_path_v1 import CLOSED_KLASSEN, review_path_for_klasse
from src.review.ingest_review_v1 import resolve_ingest_review
from src.settings.quality_evidence_v1 import instant as quality_instant


def receive_document(
    console, *, receive_only, boundary, guard, store_source, clock, console_version,
    admission_requested, task_store, prepare_cards, **command,
):
    """Tree formation requires an explicit annotation command, including on direct upload."""
    console._require_role(command["actor_id"], "researcher")
    operational = admission_requested()
    receive_only = receive_only or command["class_"] == "beslisboom"
    if operational and not receive_only:
        return _ingest_operational(console, command, boundary=boundary, guard=guard)

    upload, review_path = _prepare_upload(console, **command)
    registration = register_source(
        console, upload, receive_only=receive_only, operational_admission=operational,
        boundary=boundary, guard=guard, store_source=store_source,
        clock=clock, console_version=console_version,
    )
    if not isinstance(registration, PendingFormation):
        return registration
    return process_initial_source(
        console, registration, data=upload.data, review_path=review_path,
        review_policy=upload.review_policy, clock=quality_instant,
        task_store=task_store, prepare_cards=prepare_cards,
    )


def _ingest_operational(console, command, *, boundary, guard):
    """Replay a prior receipt without reserving or executing another attempt."""
    try:
        store = console.workflow_document_store
    except AttributeError as exc:
        raise ConsoleError("document_inputs_postgres_required") from exc
    if store is None:
        raise ConsoleError("document_inputs_postgres_required")
    actor_id = command["actor_id"]
    existed = False
    if command["command_id"]:
        sid = command_snapshot_id(actor_id, command["command_id"])
        existed = store.document_exists(sid)
    receipt = console.ingest(
        **command, _receive_only=True, _registration_boundary=boundary, _registration_guard=guard,
    )
    if existed:
        return receipt
    sid = receipt["snapshot_id"]
    attempt, fresh = console.reserve_source_selection(
        actor_id=actor_id, snapshot_id=sid, command_id="ingest-" + sid,
        expected_revision=store.revision_for_rows([]),
    )
    if fresh:
        console.execute_source_selection(actor_id=actor_id, snapshot_id=sid, attempt=attempt)
    return document_receipt(console._envelope(sid))


def _prepare_upload(
    console, *, actor_id, ingest_kind, title, version, date, live_url, class_, family,
    named_reviewers, filename, data, content_type, url, replaces_snapshot_id,
    review_policy, review_choice, source_status, command_id, revision_reason,
) -> tuple[ValidatedUpload, str]:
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
    return upload, review_path
