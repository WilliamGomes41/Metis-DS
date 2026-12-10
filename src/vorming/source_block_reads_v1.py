"""Read and reuse reconstructed block indexes during one calculation."""

import math
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from typing import Any, Iterable

from src.request_diagnostics_v1 import diagnostic_count, diagnostic_phase
from src.vorming.source_reconstruction_v1 import reconstruct_source_blocks as _reconstructed_blocks
from src.vorming.source_view_carriers_v1 import FrozenList, stored_index


_source_reconstruction: ContextVar[dict | None] = ContextVar("source_reconstruction", default=None)


@contextmanager
def source_reconstruction_scope(*, reuse_existing=False):
    """Reuse identical source representations only during one read calculation.

    This stores derived blocks, never validation results. One input snapshot
    owns at most two views: candidate-only and full source including headings.
    Every check still runs. Changed input selects a new entry. Independent
    scopes restore their caller on exit; explicit reuse shares its calculation.
    """
    if reuse_existing and _source_reconstruction.get() is not None:
        yield
        return
    token = _source_reconstruction.set({})
    try:
        yield
    finally:
        _source_reconstruction.reset(token)


class _SourceNumber:
    """Keep bool/int/float distinct in native container equality (True == 1)."""

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        if type(other) is not type(self.value) or other != self.value:
            return False
        # Canonical JSON distinguishes -0.0 and 0.0 although Python does not.
        return (not isinstance(other, float) or other != 0
                or math.copysign(1, other) == math.copysign(1, self.value))

    def __hash__(self):
        return hash(self.value)


def _source_input_snapshot(value):
    """Independent comparison-only copy; never used to reconstruct source."""
    if isinstance(value, (bool, int, float)):
        return _SourceNumber(value)
    if isinstance(value, dict):
        return {_source_input_snapshot(k): _source_input_snapshot(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_source_input_snapshot(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_source_input_snapshot(v) for v in value)
    return deepcopy(value)


@diagnostic_phase("source_reconstruction")
def _read_source_blocks(fragments, *, include_headings=False):
    retained = stored_index(fragments,include_headings=include_headings)
    if retained is not None:
        return retained
    def reconstruct():
        if include_headings:
            return {public["block_id"]: (public, source)
                    for public, source in _reconstructed_blocks(fragments)}
        return _selection_blocks(fragments)

    scope = _source_reconstruction.get()
    if scope is None:
        diagnostic_count("source_reconstruction_unscoped")
        return reconstruct()
    # Most validators read the same source for every candidate. Compare with
    # the retained copy before serializing the entire document again. Equality
    # (not object identity) still detects in-place edits to nested fragments.
    # Counters are request-local evidence only; they never select a branch.
    # A FrozenList cannot change in place, so the same object needs only its
    # first comparison. The scope holds that object, so its id stays unique.
    frozen = isinstance(fragments, FrozenList)
    held = scope.get(("frozen_input", id(fragments))) if frozen else None
    if held is not None:
        entry = held[1]
    else:
        entry = scope.get("last_source")
        if entry is not None:
            diagnostic_count("source_input_compared")
        if entry is None or fragments != entry["fragments"]:
            from src.integrity_kernel import stable_hash
            diagnostic_count("source_input_hashed")
            key = stable_hash(fragments)
            entry = scope.get(key)
            if entry is not None:
                diagnostic_count("source_input_compared")
            if entry is None or fragments != entry["fragments"]:
                entry = {"fragments": _source_input_snapshot(fragments), "blocks": {}}
                scope[key] = entry
        if frozen:
            scope[("frozen_input", id(fragments))] = (fragments, entry)
    scope["last_source"] = entry
    if include_headings not in entry["blocks"]:
        diagnostic_count("source_reconstruction_built")
        entry["blocks"][include_headings] = reconstruct()
    else:
        diagnostic_count("source_reconstruction_reused")
    return entry["blocks"][include_headings]


def _selection_blocks(fragments):
    retained = stored_index(fragments)
    if retained is not None:
        return retained
    from src.object_taxonomy_v1 import extract_object_type
    return {
        public["block_id"]: (public, source)
        for public, source in _reconstructed_blocks(
            row for row in fragments if extract_object_type(row)[0] != "heading"
        )
    }


def semantic_source_blocks(fragments: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expose reconstructed source blocks that a semantic proposer may reference."""

    return [public for public, _source in _reconstructed_blocks(fragments)]
