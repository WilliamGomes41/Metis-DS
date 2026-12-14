"""Resolve family labels, group document cards and move a single document."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.documents.topic_identity_v1 import normalize_topic_label, topic_identity_key
from src.object_taxonomy_v1 import CLASS_ORDER


def resolve_family_label(self, value: str | None, *, required_code: str = "family_required") -> str:
    """Reuse the first stored spelling for an equivalent Onderwerp.

    The existing envelope family field remains the authority. Comparison
    is Unicode-normalized, whitespace-collapsed and case-insensitive so
    researcher input such as Delier, delier and DELIER does not create
    separate branches. A genuinely new subject keeps the cleaned spelling.
    """
    label = normalize_topic_label(value)
    if not label:
        raise ConsoleError(required_code)
    identity = topic_identity_key(label)
    matches = [
        row
        for row in self.list_document_cards()
        if topic_identity_key(str(row.get("family") or "")) == identity
    ]
    if not matches:
        return label
    first = min(
        matches,
        key=lambda row: (
            str(row.get("acquired_at") or "9999"),
            str(row.get("snapshot_id") or ""),
        ),
    )
    return normalize_topic_label(str(first.get("family") or label)) or label


def family_tree(self) -> dict[str, Any]:
    families: dict[str, dict[str, Any]] = {}
    for envelope in self.list_document_cards():
        family = envelope["family"]
        bucket = families.setdefault(family, {"family": family, "children": []})
        bucket["children"].append(
            {
                "snapshot_id": envelope["snapshot_id"],
                "class": envelope["class"],
                "title": envelope["title"],
                "version": envelope["version"],
                "family": family,
                "status": envelope["state"],
                "publication_eligibility": envelope.get("publication_eligibility", ""),
                "processing_blocker": envelope.get("processing_blocker"),
                "sha256": envelope["sha256"],
                "parent": family,
                "is_live_capture": envelope["is_live_capture"],
                "uploader_account_id": envelope["uploader_account_id"],
            }
        )
    for bucket in families.values():
        bucket["children"].sort(key=lambda child: (CLASS_ORDER.get(child["class"], 0) * -1, child["title"]))
    return {"axis": "family × class", "stable": True, "families": families}


def move_family(self, *, actor_id: str, snapshot_id: str, new_family: str) -> dict[str, Any]:
    account = self._account(actor_id)
    if "researcher" not in account["roles"] and "publisher" not in account["roles"]:
        raise ConsoleError("curator_role_required")
    with self._store_write_lock():
        self._reload_store_locked()
        family = self.resolve_family_label(new_family)
        envelope = deepcopy(self._envelope(snapshot_id))
        envelope["family"] = family
        self._commit_prepared_store(
            envelopes={snapshot_id: envelope},
            snapshot_id=snapshot_id,
        )
    return self._receipt(envelope)
