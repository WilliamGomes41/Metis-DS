"""Review eligibility for question candidates, independent of console inheritance."""
from __future__ import annotations

from typing import Any

from src.documents import document_selection_v1
from src.vorming.passage_register_v1 import passage_register_of


def select_for_question(self, *, family: str, asked_class: str) -> list[dict[str, Any]]:
    """Do not expose pending, revise or rejected objects to question selection."""
    selected = document_selection_v1.select_for_question(self, family=family, asked_class=asked_class)
    out: list[dict[str, Any]] = []
    for item in selected:
        obj = next(
            (
                row
                for row in self.snapshot_objects(str(item.get("snapshot_id") or ""))
                if row.get("object_id") == item.get("object_id")
            ),
            None,
        )
        if obj is None:
            continue
        if (obj.get("governance") or {}).get("validation_status") != "approved":
            continue
        if passage_register_of(obj).get("status") in {
            "excluded_with_reason",
            "not_yet_assessed",
        }:
            continue
        out.append(item)
    return out
