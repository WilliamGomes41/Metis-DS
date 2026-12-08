"""Identity of source blocks shared by formation and stored review views."""
from __future__ import annotations

import hashlib
from typing import Any


def block_source_fragment_ids(fragment: dict[str, Any]) -> list[str]:
    """Ordered source IDs used in stored semantic blocks, including historical records."""
    ids = [str(value) for value in fragment.get("source_fragment_ids") or [] if value]
    fragment_id = str(fragment.get("fragment_id") or "")
    if fragment_id and fragment_id not in ids:
        ids.append(fragment_id)
    return ids


def source_block_id(fragment: dict[str, Any], text: str) -> str:
    """Reproduce the persisted block ID from ordered provenance and exact text."""
    material = "\x1f".join(block_source_fragment_ids(fragment)) + "\x1e" + text
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"semblock-{digest}"
