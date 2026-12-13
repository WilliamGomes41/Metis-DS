"""Document registration, replay and receipt within the existing workflow transaction."""
from __future__ import annotations

import re
import uuid
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.console_error import ConsoleError
from src.g2_source_store import G2SourceStoreError
from src.integrity_kernel import stable_hash
from src.vorming.decision_tree_contract_v1 import ANNOTATION_ROUTE
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED


CAPTURED = "captured_not_published"
PROCESSING_NOT_STARTED = "source_selection_not_started"


@dataclass(frozen=True)
class PendingFormation:
    """Direct ingest still owns the first processing attempt and its final write."""

    envelope: dict[str, Any]
    stored_path: Path
    previous: dict[str, Any] | None


def command_snapshot_id(actor_id: str, command_id: str) -> str:
    identity = stable_hash({"actor_id": actor_id, "command_id": command_id})
    return f"snap-{identity[:16]}-{identity[16:24]}"


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return text or "document"


def _reload_existing(console, snapshot_id):
    console._reload_store_locked()
    return console._envelope(snapshot_id) if snapshot_id in console._envelopes else None


def existing_registration(console, envelope):
    """Recheck under the caller's lock before receipt or reservation."""
    prior = _reload_existing(console, envelope["snapshot_id"])
    if prior is not None:
        command = envelope.get("ingest_command")
        if not command or prior.get("ingest_command") != command:
            raise ConsoleError("ingest_command_conflict")
    return prior


def create_registration(console, envelope, *, document_storage_admission=False):
    """Create only if absent. Recover a racing or unacknowledged identical commit."""
    sid = envelope["snapshot_id"]
    command = envelope.get("ingest_command")
    try:
        console._commit_prepared_store(
            envelopes={sid: envelope}, objects=(sid, []), expected_revision="",
            snapshot_id=sid, document_storage_admission=document_storage_admission,
        )
    except ConsoleError:
        prior = _reload_existing(console, sid)
        if command and prior and prior.get("ingest_command") == command:
            return prior
        raise
    return None


def _register_receipt(console, envelope, *, filename, size, operational_admission, boundary, guard):
    """Receiving bytes alone never authorizes processing."""
    if operational_admission:
        envelope["processing_storage"] = "task-v1"
    envelope["received_source"] = {"filename": filename, "bytes": size}
    if envelope["class"] == "beslisboom":
        envelope["received_source"]["formation_route"] = ANNOTATION_ROUTE
    envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
    envelope["processing_blocker"] = PROCESSING_NOT_STARTED
    with boundary():
        prior = existing_registration(console, envelope)
        if prior is not None:
            return console._durable_receipt(prior)
        console._require_role(envelope["uploader_account_id"], "researcher")
        if guard is not None:
            guard(envelope)
        prior = create_registration(console, envelope, document_storage_admission=operational_admission)
        if prior is not None:
            return console._durable_receipt(prior)
    return console._durable_receipt(console._envelope(envelope["snapshot_id"]))


@dataclass(frozen=True, kw_only=True, repr=False)
class ValidatedUpload:
    """Normalized input shared by command identity and the new document."""

    actor_id: str
    command_id: str | None
    digest: str
    filename: str
    kind: str
    data: bytes
    title: str
    source_version: str
    source_date: str
    class_: str
    family_hook: str
    reviewers: list[str]
    review_policy: dict[str, Any] | None
    review_configuration: dict[str, Any] | None
    source_status: str
    live_url: str
    ingest_kind: str
    replaces_snapshot_id: str | None
    revision_reason: str

    def command(self) -> dict[str, str] | None:
        if self.command_id is None:
            return None
        if not self.command_id.strip() or len(self.command_id) > 128:
            raise ConsoleError("ingest_command_invalid")
        payload_hash = stable_hash({
            "digest": self.digest, "filename": self.filename, "kind": self.kind, "title": self.title.strip(),
            "version": self.source_version, "date": self.source_date, "class": self.class_, "family": self.family_hook,
            "reviewers": self.reviewers, "policy": self.review_policy, "review_configuration": self.review_configuration,
            "source_status": self.source_status, "live_url": self.live_url, "ingest_kind": self.ingest_kind,
            "replaces_snapshot_id": self.replaces_snapshot_id, "revision_reason": self.revision_reason,
        })
        return {"id": self.command_id, "actor_id": self.actor_id, "payload_hash": payload_hash}


def register_source(
    console, upload: ValidatedUpload, *, receive_only, operational_admission,
    boundary, guard, cache_source, clock, console_version,
) -> PendingFormation | dict[str, Any]:
    """Return a receipt on replay or receipt-only upload, else hand off to formation."""
    ingest_command = upload.command()
    if ingest_command is not None:
        snapshot_id = command_snapshot_id(upload.actor_id, ingest_command["id"])
        try:
            prior = console._envelope(snapshot_id)
        except ConsoleError as exc:
            if exc.code != "unknown_snapshot":
                raise
            prior = None
        if prior is not None:
            if prior.get("ingest_command") != ingest_command:
                raise ConsoleError("ingest_command_conflict")
            return console._durable_receipt(prior) if receive_only else console._receipt(prior)

    immutable_locator = None
    if console.immutable_source_store is not None:
        try:
            immutable_locator = console.immutable_source_store.store_verified(
                data=upload.data,
                sha256=upload.digest,
                filename=upload.filename,
            )
        except (G2SourceStoreError, ValueError) as exc:
            raise ConsoleError("immutable_source_storage_failed") from exc
    stored_path = cache_source(console.source_store, upload.digest, upload.filename, upload.data)
    locator = immutable_locator or f"g0-local:sources/private/{upload.digest}/{upload.filename}"
    if ingest_command is None:
        snapshot_id = f"snap-{upload.digest[:16]}-{uuid.uuid4().hex[:8]}"
    document_id = f"console-{_slug(upload.family_hook)}-{_slug(upload.title)}-{_slug(upload.source_version)}-{upload.digest[:8]}"
    source_id = f"src-{upload.digest[:16]}"
    previous = None
    if upload.ingest_kind == "new_version":
        if not upload.replaces_snapshot_id:
            raise ConsoleError("replaces_snapshot_id_required")
        previous = console._envelope(upload.replaces_snapshot_id)
        if upload.review_policy is not None and document_id == previous["document_id"]:
            document_id = f"{document_id}-revision-{snapshot_id[5:]}"

    envelope = {
        "snapshot_id": snapshot_id,
        "source_id": source_id,
        "document_id": document_id,
        "sha256": upload.digest,
        "locator": locator,
        "binary_path": str(stored_path.resolve()),
        "immutable_storage_locator": immutable_locator,
        "state": CAPTURED,
        "publication_eligibility": (
            "eligible_for_transform_and_review"
            if immutable_locator
            else "blocked_pending_immutable_storage"
        ),
        "content_kind": upload.kind,
        "ingest_kind": upload.ingest_kind,
        "title": upload.title.strip(),
        "version": upload.source_version,
        "date": upload.source_date,
        "live_url": upload.live_url,
        "class": upload.class_,
        "family": upload.family_hook,
        "named_reviewers": upload.reviewers,
        "uploader_account_id": upload.actor_id,
        "source_declaration": {"status": upload.source_status, "declared_by": upload.actor_id, "declared_at": clock()},
        "is_live_capture": upload.ingest_kind == "new",
        "replaces_snapshot_id": upload.replaces_snapshot_id,
        "revision_reason": upload.revision_reason,
        "object_diff": None,
        "acquired_at": clock(),
        "console_version": console_version,
    }

    if ingest_command:
        envelope["ingest_command"] = ingest_command
    if upload.review_policy is not None:
        envelope["review_policy"] = deepcopy(upload.review_policy)
    if upload.review_configuration is not None:
        envelope["review_configuration"] = deepcopy(upload.review_configuration)
    elif upload.review_policy is not None:
        # Preserve the origin of a policy supplied without an explicit review choice.
        envelope["configuration_source"] = "legacy_policy_mapping"
    if receive_only:
        return _register_receipt(
            console, envelope, filename=upload.filename, size=len(upload.data),
            operational_admission=operational_admission, boundary=boundary or console._store_write_lock,
            guard=guard,
        )
    return PendingFormation(envelope, stored_path, previous)
