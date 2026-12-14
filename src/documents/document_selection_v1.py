"""Select document identities and exact family/class candidates before Review."""
from __future__ import annotations

from typing import Any

from src.console_error import ConsoleError
from src.review.beslisboom_path_v1 import CLOSED_KLASSEN


def live_snapshot(self, *, family: str, class_: str) -> dict[str, Any] | None:
    envelopes = self.list_document_cards()
    live = [
        envelope
        for envelope in envelopes
        if envelope["family"] == family and envelope["class"] == class_ and envelope.get("is_live_capture")
    ]
    if not live:
        return None
    live.sort(key=lambda row: row["acquired_at"])
    return self._receipt(self._envelope(live[-1]["snapshot_id"]))


def select_for_question(self, *, family: str, asked_class: str) -> list[dict[str, Any]]:
    envelopes = self.list_document_cards()
    if asked_class not in CLOSED_KLASSEN:
        raise ConsoleError("invalid_class")
    matching = [
        envelope
        for envelope in envelopes
        if envelope["family"] == family and envelope["class"] == asked_class
    ]
    # Never fill a heavier asked class with a lighter sibling.
    out: list[dict[str, Any]] = []
    for envelope in matching:
        for obj in self.snapshot_objects(envelope["snapshot_id"]):
            out.append(
                {
                    "snapshot_id": envelope["snapshot_id"],
                    "object_id": obj["object_id"],
                    "class": envelope["class"],
                    "family": envelope["family"],
                    "sha256": envelope["sha256"],
                }
            )
    return out


def resolve_document(self, *, title: str, version: str, family: str) -> dict[str, Any]:
    """Map researcher-visible document identity onto the kernel snapshot."""
    envelopes = self.list_document_cards()
    wanted = (title.strip(), version.strip(), family.strip())
    matches = [
        row
        for row in envelopes
        if (row["title"], row["version"], row["family"]) == wanted
    ]
    if not matches:
        raise ConsoleError("unknown_document")
    if len(matches) > 1:
        raise ConsoleError("document_not_unique")
    return self._receipt(self._envelope(matches[0]["snapshot_id"]))
