"""Deterministic source reconstruction before knowledge-object formation.

Extraction may cut one sentence at a line or paragraph boundary.  This module
repairs only a directly adjacent, grammatically evident continuation.  It does
not invent words and it keeps every original fragment id so the semantic
transform can still resolve the exact source locators.
"""
from __future__ import annotations

import re
import hashlib
import json
from contextvars import ContextVar
from functools import wraps
from copy import deepcopy
from typing import Any, Iterable

_RUN_CACHE = ContextVar("source_reconstruction_run_cache", default=None)


def with_reconstruction_cache(function):
    """Reuse identical immutable input within one operation, never across runs."""
    @wraps(function)
    def scoped(*args, **kwargs):
        if _RUN_CACHE.get() is not None:
            return function(*args, **kwargs)
        token = _RUN_CACHE.set({})
        try:
            return function(*args, **kwargs)
        finally:
            _RUN_CACHE.reset(token)
    return scoped

from src.vorming.source_block_identity_v1 import block_source_fragment_ids, source_block_id
from src.object_taxonomy_v1 import (
    extract_object_type,
    has_terminal_sentence_boundary,
    is_continuation_fragment,
    is_kennisplatform_chrome_text,
    is_list_number_only,
    is_raw_timestamp,
    is_strength_stamp,
    normalize_visible_prose,
)


RECONSTRUCTION_VERSION = "source-reconstruction-v1.2.0"
# Persisted label shared by prepared source views and semantic passage evidence.
SEMANTIC_SOURCE_BLOCK_VERSION = "semantic-passage-v1.1.0"
STATUS_UNCHANGED = "unchanged"
STATUS_RECONSTRUCTED = "reconstructed"
STATUS_UNRESOLVED = "unresolved"
RULE_ADJACENT_GRAMMATICAL_CONTINUATION = "adjacent_grammatical_continuation"
_SOURCE_SPANS = "_source_reconstruction_spans"


def _fragment_text(fragment: dict[str, Any]) -> str:
    if "_raw_source_mapping" in fragment:
        return normalize_visible_prose(str(fragment.get("clean_text") or ""))
    if "source_text_view" in fragment:
        return fragment["source_text_view"]["text"]
    return normalize_visible_prose(
        str(fragment.get("clean_text") or fragment.get("raw_text") or "")
    )


def _source_fragment_ids(fragment: dict[str, Any]) -> list[str]:
    ids = list(fragment.get("source_fragment_ids") or [])
    fragment_id = fragment.get("fragment_id")
    if fragment_id and fragment_id not in ids:
        ids.append(str(fragment_id))
    return ids


def _is_boundary(fragment: dict[str, Any]) -> bool:
    text = _fragment_text(fragment)
    if not text:
        return True
    object_type, _proposal = extract_object_type(fragment)
    return bool(
        object_type == "heading"
        or is_strength_stamp(text)
        or is_kennisplatform_chrome_text(text)
        or is_list_number_only(text)
        or is_raw_timestamp(text)
    )


def _same_section(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_path = [normalize_visible_prose(str(x)) for x in left.get("section_path") or []]
    right_path = [normalize_visible_prose(str(x)) for x in right.get("section_path") or []]
    return not left_path or not right_path or left_path == right_path


def _may_join(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_text = _fragment_text(left)
    if not left_text or has_terminal_sentence_boundary(left_text):
        return False
    right_text = _fragment_text(right)
    if not right_text or _is_boundary(left) or _is_boundary(right):
        return False
    if not _same_section(left, right):
        return False
    return is_continuation_fragment(right_text)


def review_source_window(fragments, objects):
    """Select independently closed source blocks required by a read package.

    Never guess a boundary of a reconstructed sentence. If a requested block
    cannot be proved to be one independently closed raw fragment, retain the
    full source and let the existing reconstruction/validation decide.
    Candidate text, identities and source mappings are never changed here.
    """
    from src.vorming.prepared_source_views_v1 import stored_blocks
    if stored_blocks(fragments) is not None:
        return fragments
    block_ids, raw_ids = set(), set()

    def references(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == 'block_id' and isinstance(item, str):
                    block_ids.add(item)
                elif key in {'raw_object_id', 'fragment_id'} and isinstance(item, str):
                    raw_ids.add(item)
                elif key == 'source_fragment_ids' and isinstance(item, list):
                    raw_ids.update(v for v in item if isinstance(v, str))
                references(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                references(item)

    references(objects)
    if not block_ids and not raw_ids:
        return fragments
    selected, found, positions = [], set(), set()
    # Canonical provenance usually identifies every required raw row directly.
    # Avoid normalizing/hashing all other paragraphs just to locate those rows.
    for index, fragment in enumerate(fragments):
        if fragment.get('fragment_id') in raw_ids:
            positions.add(index)
            found.add(source_block_id(fragment, _fragment_text(fragment)))
    if not block_ids <= found:
        for index, fragment in enumerate(fragments):
            if index not in positions and source_block_id(fragment, _fragment_text(fragment)) in block_ids - found:
                positions.add(index)
                found.add(source_block_id(fragment, _fragment_text(fragment)))
    for index in sorted(positions):
        fragment = fragments[index]
        text = _fragment_text(fragment)
        block = source_block_id(fragment, text)
        boundary = _is_boundary(fragment)
        if not boundary and (not has_terminal_sentence_boundary(text)
                or index and not has_terminal_sentence_boundary(_fragment_text(fragments[index-1]))
                and not _is_boundary(fragments[index-1])):
            return fragments
        selected.append(fragment)
        found.add(block)
    if not block_ids <= found or not raw_ids <= {row.get('fragment_id') for row in selected}:
        return fragments
    extraction = getattr(fragments, 'extraction_record', None)
    if extraction is not None:
        from src.vorming.source_extraction_record_v1 import ExtractedFragments
        return ExtractedFragments(selected, deepcopy(extraction))
    return selected


def _merge_text(left: str, right: str) -> str:
    return re.sub(r"\s+", " ", f"{left} {right}").strip()


def _with_status(fragment: dict[str, Any], status: str) -> dict[str, Any]:
    result = deepcopy(fragment)
    source_ids = _source_fragment_ids(result)
    text = _fragment_text(result)
    result["source_fragment_ids"] = source_ids
    result[_SOURCE_SPANS] = [
        {"start": 0, "end": len(text), "source_fragment_ids": source_ids}
    ]
    from src.vorming.source_layout_v1 import text_view
    view = result.get("source_text_view")
    if view is not None and text_view(str(result["raw_text"]), view["exclusions"]) != view:
        raise ValueError("source_layout_view_invalid")
    if view is None and str(result.get("raw_text") or "").strip():
        candidate_view = text_view(str(result["raw_text"]), [])
        if candidate_view["text"] == text:
            view = candidate_view
    result["_raw_source_mapping"] = [
        {**span, "fragment_id": result["fragment_id"], "source_page": result.get("source_page"), "bbox": result.get("bbox")}
        for span in (view or {}).get("mapping", [])
    ]
    result["clean_text"] = text
    result.pop("source_text_view", None)
    result["source_reconstruction"] = {
        "version": RECONSTRUCTION_VERSION,
        "status": status,
        "source_fragment_ids": source_ids,
    }
    return result


def _mark_unresolved_if_open(fragment: dict[str, Any]) -> dict[str, Any]:
    text = _fragment_text(fragment)
    if text and not has_terminal_sentence_boundary(text) and not _is_boundary(fragment):
        fragment["source_reconstruction"]["status"] = STATUS_UNRESOLVED
    return fragment


def _join(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(left)
    merged_text = _merge_text(_fragment_text(left), _fragment_text(right))
    merged["clean_text"] = merged_text
    merged["raw_text"] = merged_text
    source_ids = list(dict.fromkeys(_source_fragment_ids(left) + _source_fragment_ids(right)))
    merged["source_fragment_ids"] = source_ids
    right_offset = len(_fragment_text(left)) + 1
    merged[_SOURCE_SPANS] = list(left.get(_SOURCE_SPANS) or []) + [
        {
            **span,
            "start": int(span["start"]) + right_offset,
            "end": int(span["end"]) + right_offset,
        }
        for span in right.get(_SOURCE_SPANS) or []
    ]
    merged["_raw_source_mapping"] = list(left.get("_raw_source_mapping") or []) + [
        {"kind": "join_separator", "text": " ", "start": right_offset - 1, "end": right_offset,
         "left_fragment_id": _source_fragment_ids(left)[-1],
         "right_fragment_id": _source_fragment_ids(right)[0]}
    ] + [
        {**span, "start": span["start"] + right_offset, "end": span["end"] + right_offset}
        for span in right.get("_raw_source_mapping") or []
    ]
    merged["source_reconstruction"] = {
        "version": RECONSTRUCTION_VERSION,
        "status": STATUS_RECONSTRUCTED,
        "rule": RULE_ADJACENT_GRAMMATICAL_CONTINUATION,
        "source_fragment_ids": source_ids,
    }
    return merged


class _LongContinuation:
    """Accumulate an already joined, long block without copying its prefix.

    The ordinary predicates remain authoritative for short/ambiguous blocks.
    Beyond 512 normalized characters, a non-boundary cannot later become a
    short structural heading, timestamp, chrome label or strength stamp by
    appending a space and another fragment. A number-only boundary cannot be
    created by appending to a non-number boundary. A locator heading would
    already have been a boundary. The one remaining possibility is an exact
    match to the original heading; track that match incrementally.
    """

    def __init__(self, block: dict[str, Any]):
        self.block = block
        text = _fragment_text(block)
        self.parts = [text]
        self.length = len(text)
        self.last_text = text
        self.ids = _source_fragment_ids(block)
        self.seen = set(self.ids)
        self.heading = normalize_visible_prose(str(block.get("heading") or ""))
        self.heading_prefix = bool(self.heading) and self.heading.startswith(text)
        self.heading_boundary = self.heading_prefix and len(self.heading) == self.length

    def may_join(self, current: dict[str, Any]) -> bool:
        text = _fragment_text(current)
        if not text or self.heading_boundary or _is_boundary(current):
            return False
        if has_terminal_sentence_boundary(self.last_text):
            return False
        return _same_section(self.block, current) and is_continuation_fragment(text)

    def append(self, current: dict[str, Any]) -> None:
        text = _fragment_text(current)
        offset = self.length + 1
        piece = " " + text
        if self.heading_prefix:
            self.heading_prefix = self.heading[self.length:self.length + len(piece)] == piece
        self.length += len(piece)
        self.heading_boundary = self.heading_prefix and len(self.heading) == self.length
        self.parts.append(text)
        self.last_text = text

        right_ids = _source_fragment_ids(current)
        self.block[_SOURCE_SPANS].extend(
            {**span, "start": int(span["start"]) + offset, "end": int(span["end"]) + offset}
            for span in current.get(_SOURCE_SPANS) or []
        )
        self.block["_raw_source_mapping"].append(
            {"kind": "join_separator", "text": " ", "start": offset - 1, "end": offset,
             "left_fragment_id": self.ids[-1], "right_fragment_id": right_ids[0]}
        )
        self.block["_raw_source_mapping"].extend(
            {**span, "start": span["start"] + offset, "end": span["end"] + offset}
            for span in current.get("_raw_source_mapping") or []
        )
        for fragment_id in right_ids:
            if fragment_id not in self.seen:
                self.ids.append(fragment_id)
                self.seen.add(fragment_id)

    def finish(self) -> dict[str, Any]:
        text = " ".join(self.parts)
        self.block["clean_text"] = self.block["raw_text"] = text
        self.block["source_fragment_ids"] = self.ids
        self.block["source_reconstruction"] = {
            "version": RECONSTRUCTION_VERSION,
            "status": STATUS_RECONSTRUCTED,
            "rule": RULE_ADJACENT_GRAMMATICAL_CONTINUATION,
            "source_fragment_ids": self.ids,
        }
        return self.block


def reconstruct_source_fragments(
    fragments: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return source blocks reconstructed before semantic splitting.

    A block remains open across multiple adjacent continuation fragments until
    it reaches terminal punctuation.  An open block without a safe continuation
    is marked ``unresolved``; the admission gate can consequently keep the
    resulting incomplete object out of content review.
    """
    from src.vorming.prepared_source_views_v1 import stored_blocks
    retained = stored_blocks(fragments)
    if retained is not None:
        return [source for _public,source in retained]
    fragments = list(fragments)
    cache = _RUN_CACHE.get()
    key = None
    if cache is not None:
        try:
            key = hashlib.sha256(json.dumps(fragments, sort_keys=True, ensure_ascii=False,
                                          separators=(",", ":")).encode()).hexdigest()
        except (TypeError, ValueError):
            pass  # Cache support must not redefine the source input contract.
        if key in cache:
            return deepcopy(cache[key])
    reconstructed: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    long_pending: _LongContinuation | None = None

    for raw_fragment in fragments:
        current = _with_status(raw_fragment, STATUS_UNCHANGED)
        if not _fragment_text(current):
            continue
        if pending is None:
            pending = current
            continue
        if long_pending is not None:
            if long_pending.may_join(current):
                long_pending.append(current)
                continue
            pending = long_pending.finish()
            long_pending = None
        if _may_join(pending, current):
            pending = _join(pending, current)
            if len(pending["clean_text"]) > 512 and not _is_boundary(pending):
                long_pending = _LongContinuation(pending)
            continue
        reconstructed.append(_mark_unresolved_if_open(pending))
        pending = current

    if pending is not None:
        if long_pending is not None:
            pending = long_pending.finish()
        reconstructed.append(_mark_unresolved_if_open(pending))
    if cache is not None and key is not None:
        if len(cache) >= 8:
            cache.pop(next(iter(cache)))
        cache[key] = deepcopy(reconstructed)
    return reconstructed


def reconstruct_source_blocks(
    fragments: Iterable[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Return public source blocks alongside their reconstructed fragments."""
    from src.vorming.prepared_source_views_v1 import stored_blocks

    retained = stored_blocks(fragments)
    if retained is not None:
        return retained
    blocks: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for position, fragment in enumerate(reconstruct_source_fragments(fragments)):
        text = normalize_visible_prose(
            str(fragment.get("clean_text") or fragment.get("raw_text") or "")
        )
        if not text:
            continue
        public = {
            "block_id": source_block_id(fragment, text),
            "position": position,
            "text": text,
            "source_fragment_ids": block_source_fragment_ids(fragment),
            "section_path": [
                str(value)
                for value in fragment.get("section_path") or []
                if str(value).strip()
            ],
            "heading": str(fragment.get("heading") or "").strip() or None,
        }
        blocks.append((public, fragment))
    return blocks


def source_fragment_ids_for_text(
    fragment: dict[str, Any],
    *,
    start: int,
    end: int,
) -> list[str]:
    """Return only original fragments overlapping a semantic text slice."""
    ids: list[str] = []
    for span in fragment.get(_SOURCE_SPANS) or []:
        if int(span["start"]) < end and int(span["end"]) > start:
            for fragment_id in span.get("source_fragment_ids") or []:
                if fragment_id and fragment_id not in ids:
                    ids.append(fragment_id)
    return ids or _source_fragment_ids(fragment)
