"""Delete a whole unpublished capture. Only clean up source bytes after commit."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.console_error import ConsoleError
from src.ingest.source_validation_v1 import (
    STORE_DIGEST_RE, safe_path_token, safe_path_under, safe_store_filename,
)
from src.review.review_ledger import append_event


UNPUBLISHED_DELETE_EVENT = "unpublished_snapshot_deleted"


def unpublished_delete_permitted(account: dict[str, Any] | None, envelope: dict[str, Any]) -> bool:
    """D-DEL-1: de rol publisher of de uploader van dit document; NOOIT een ander account."""
    if not account or account.get("retirement"):
        return False
    if "publisher" in set(account.get("roles") or []):
        return True
    uploader = str(envelope.get("uploader_account_id") or "")
    return bool(uploader) and str(account.get("account_id") or "") == uploader


def delete_unpublished_snapshot(
    console, *, actor_id: str, token: str, account: dict[str, Any], confirm_title: str,
) -> dict[str, Any]:
    with console._store_write_lock():
        console._reload_store_locked()
        envelope = deepcopy(console._envelope(token))
        if not unpublished_delete_permitted(account, envelope):
            raise ConsoleError("unpublished_delete_not_permitted")
        result = console._delete_unpublished_snapshot_locked(
            actor_id=actor_id,
            token=token,
            account=account,
            confirm_title=confirm_title,
        )
        # Durable implementations commit before returning. Irreversible source
        # cleanup must never participate in the rollback-capable transition.
        try:
            result["freeze_bytes_removed"] = console._maybe_remove_unpublished_freeze_bytes(envelope)
        except OSError:
            # The document is already deleted; a cache cleanup failure must
            # not report a failed domain transition or resurrect the snapshot.
            result["freeze_bytes_removed"] = False
        return result


def delete_locked(
    console,
    *,
    actor_id: str,
    token: str,
    account: dict[str, Any],
    confirm_title: str,
) -> dict[str, Any]:
    envelope = console._envelope(token)
    if console.snapshot_is_published(token):
        raise ConsoleError("published_projection_must_not_be_deleted")
    title = str(envelope["title"])
    if confirm_title != title:
        raise ConsoleError("delete_title_confirmation_required")
    digest = str(envelope["sha256"])
    console._delete_unpublished_snapshot_authority(token)
    console._envelopes.pop(token, None)
    console._bindings.pop(token, None)
    console._save_envelopes()
    console._save_bindings()
    append_event(
        console._ledger_path,
        event_type=UNPUBLISHED_DELETE_EVENT,
        object_id=token,
        object_version=str(envelope.get("version") or ""),
        actor=account["username"],
        details={
            "snapshot_id": token,
            "sha256": digest,
            "title": title,
            "actor_id": actor_id,
            "display_name": account["display_name"],
        },
    )
    return {
        "deleted": True,
        "snapshot_id": token,
        "sha256": digest,
        "title": title,
        "actor": account["username"],
        "freeze_bytes_removed": False,
        "four_eyes_required": False,
        "second_named_reviewer_required": False,
        "capture_is_publication": False,
        "g2": "BLOCKED",
    }


def remove_unshared_bytes(
    console, envelope: dict[str, Any], *, cleanup_remote: Callable[[str], bool],
) -> bool:
    """Remove unshared unpublished source bytes from local cache and immutable storage.

    MUST NOT walk ``/home/data``. MUST NOT rmtree the source store.
    Published snapshots never reach this path.
    """
    digest = safe_path_token(str(envelope["sha256"]), pattern=STORE_DIGEST_RE)
    still_used = any(
        row.get("sha256") == digest and row.get("snapshot_id") != envelope["snapshot_id"]
        for row in console._envelopes.values()
    )
    if still_used:
        return False

    locator = str(envelope.get("immutable_storage_locator") or "").strip()
    remote_removed = cleanup_remote(locator)

    filename = safe_store_filename(Path(str(envelope.get("binary_path") or "")).name)
    stored = safe_path_under(console.source_store, digest, filename)
    local_removed = False
    if stored.is_file():
        stored.unlink()
        local_removed = True
    parent = stored.parent
    try:
        if parent.is_dir() and parent != console.source_store.resolve() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    return local_removed or remote_removed
