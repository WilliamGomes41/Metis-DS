"""Deterministic source-bound contract for semantic passage proposals.

The provider may select exact source spans and closed proposal enums only.
Candidate prose and recommendation evidence prose are reconstructed by Metis
from immutable source blocks.
"""
from __future__ import annotations

import hashlib
from contextvars import ContextVar
from functools import wraps
from typing import Any, Iterable

from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES, DEFAULT_OBJECT_TYPE, normalize_visible_prose
from src.knowledge_relations_v1 import (
    PROPOSED_FIELD as PROPOSED_RELATIONS_FIELD,
    build_knowledge_relation,
    canonicalize_knowledge_relation_set,
)
from src.vorming.knowledge_relation_proposal_v1 import (
    PROPOSABLE_RELATION_TYPES,
    RELATION_EVIDENCE_VERSION,
)
from src.vorming.recommendation_semantics_v1 import (
    PROPOSED_FIELD,
    RECOMMENDATION_SEMANTICS_VERSION,
    confirmed_recommendation_semantics_of,
    source_label_direction,
    source_literal_strength,
    source_strength_cues,
    adjacent_source_strength_span,
    is_source_strength_label,
    preceding_source_strength_span,
    source_verbal_strength_cues,
    verbal_cue_direction,
    validate_recommendation_semantics,
)
from src.vorming.source_reconstruction_v1 import reconstruct_source_fragments, source_fragment_ids_for_text
from src.vorming.source_layout_v1 import mapped_raw_spans


LEGACY_SEMANTIC_PASSAGE_VERSION = "semantic-passage-v1.0.0"
SEMANTIC_PASSAGE_VERSION = "semantic-passage-v1.1.0"
RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION = "recommendation-semantics-evidence-v2"
SUPPORTED_RECOMMENDATION_SEMANTICS_EVIDENCE_VERSIONS = (
    "recommendation-semantics-evidence-v1", RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION,
)
STRENGTH_BINDING_VERSION = "recommendation-strength-binding-v6"
V3_STRENGTH_VOCABULARY_VERSION = "v3-verbal-strength-and-lead-in-label-v1"
SELECTION_ORIGIN_PROPOSAL = "proposal_selected"
SELECTION_ORIGIN_HUMAN = 'human_annotation'
CANDIDATE_SELECTION_ORIGINS = frozenset({SELECTION_ORIGIN_PROPOSAL,SELECTION_ORIGIN_HUMAN})
SELECTION_ORIGIN_COVERAGE = "coverage_remainder"
ALLOWED_PROPOSED_TYPES = frozenset(
    (set(CLOSED_OBJECT_TYPES) - {"heading"}) | {DEFAULT_OBJECT_TYPE}
)

_TOP_LEVEL_KEYS = frozenset({"objects", "relations", "abstain_reason"})
_OBJECT_KEYS = frozenset({"spans", "proposed_object_type", "recommendation_semantics"})
_RELATION_KEYS = frozenset(
    {"source_spans", "relation_type", "target_spans", "evidence_spans"}
)
_SPAN_KEYS = frozenset({"block_id", "start", "end"})
_RECOMMENDATION_KEYS = frozenset(
    {
        "direction",
        "direction_evidence",
        "strength",
        "strength_status",
        "strength_evidence",
    }
)


_FINDING = ContextVar("semantic_validation_finding", default=None)


def _finding_scope(function):
    @wraps(function)
    def validate(*args, **kwargs):
        token = _FINDING.set({})
        try:
            return function(*args, **kwargs)
        finally:
            _FINDING.reset(token)
    return validate


class SemanticPassageError(ValueError):
    """Fail-closed proposal validation error with one stable reason code."""

    def __init__(self, code: str) -> None:
        self.code = code
        self.finding = dict(_FINDING.get() or {})
        self.finding["reason_code"] = code
        super().__init__(code)


def _fail(code: str, **details) -> None:
    if _FINDING.get() is not None:
        _FINDING.get().update(details)
    raise SemanticPassageError(code)


def _require_only_keys(row: dict[str, Any], allowed: frozenset[str], code: str) -> None:
    if set(row) - allowed:
        _fail(code)


def _source_fragment_ids(fragment: dict[str, Any]) -> list[str]:
    ids = [str(value) for value in fragment.get("source_fragment_ids") or [] if value]
    fragment_id = str(fragment.get("fragment_id") or "")
    if fragment_id and fragment_id not in ids:
        ids.append(fragment_id)
    return ids


def _block_id(fragment: dict[str, Any], text: str) -> str:
    material = "\x1f".join(_source_fragment_ids(fragment)) + "\x1e" + text
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"semblock-{digest}"


from src.vorming.prepared_source_views_v1 import preserve_fragments, stored_blocks


def _reconstructed_blocks(
    fragments: Iterable[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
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
            "block_id": _block_id(fragment, text),
            "position": position,
            "text": text,
            "source_fragment_ids": _source_fragment_ids(fragment),
            "section_path": [
                str(value)
                for value in fragment.get("section_path") or []
                if str(value).strip()
            ],
            "heading": str(fragment.get("heading") or "").strip() or None,
        }
        blocks.append((public, fragment))
    return blocks


def semantic_source_blocks(fragments: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expose reconstructed source blocks that a semantic proposer may reference."""

    return [public for public, _source in _reconstructed_blocks(fragments)]


def _coverage_remainders(
    reconstructed: list[tuple[dict[str, Any], dict[str, Any]]],
    *,
    document_id: str,
    selected_ranges_by_block: dict[str, list[tuple[int, int]]],
    assessments: list[dict[str, Any]] | None = None,
    context_spans: list[dict[str, Any]] | None = None,
    source_version: str = "source-accountability-v1",
    retain_unselected: bool = True,
) -> list[tuple[tuple[int, int], dict[str, Any]]]:
    out: list[tuple[tuple[int, int], dict[str, Any]]] = []
    for public, source in reconstructed:
        block_id = str(public["block_id"])
        text = str(public["text"])
        ranges = sorted(selected_ranges_by_block.get(block_id, []))

        from src.vorming.source_accountability_v1 import uncovered_ranges
        gaps = uncovered_ranges(len(text), ranges)

        # Split at the boundaries of explicitly assessed or selected source material.
        classified = [r for r in (assessments or []) if r["span"]["block_id"] == block_id]
        boundaries = [r["span"] for r in classified] + [s for s in (context_spans or []) if s["block_id"] == block_id]
        if not retain_unselected and not boundaries:
            continue
        split_gaps = []
        for lo, hi in gaps:
            cuts = sorted({lo, hi, *(v for s in boundaries for v in
                (s["start"], s["end"]) if lo < v < hi)})
            split_gaps.extend(zip(cuts, cuts[1:]))
        for start, end in split_gaps:
            if not retain_unselected and not any(s["start"] <= start and end <= s["end"] for s in boundaries):
                continue
            remainder_text = normalize_visible_prose(text[start:end])
            if not remainder_text:
                continue
            fragment_ids = source_fragment_ids_for_text(source, start=start, end=end)
            identity_material = f"{block_id}:{start}:{end}:coverage"
            identity = hashlib.sha256(identity_material.encode("utf-8")).hexdigest()[:16]
            unit = {
                "object_id": f"{document_id}-semcov-{identity}",
                "object_type": DEFAULT_OBJECT_TYPE,
                "text": remainder_text,
                "clean_text": remainder_text,
                "source_fragment_ids": fragment_ids,
                "section_path": list(public["section_path"]),
                "heading": public["heading"],
                "review_track": "technical",
                "relations": [],
                "confirmed_relations": [],
                "semantic_passage": {
                    "version": SEMANTIC_PASSAGE_VERSION,
                    "source_bound": True,
                    "selection_origin": SELECTION_ORIGIN_COVERAGE,
                    "spans": [
                        {
                            "block_id": block_id,
                            "start": start,
                            "end": end,
                        }
                    ],
                    "source_mapping": mapped_raw_spans(source, start=start, end=end),
                },
            }
            from src.vorming.source_accountability_v1 import KEY, record
            assessment = next((r for r in classified if
                r["span"]["start"] <= start and end <= r["span"]["end"]), None)
            unit[KEY] = record(text=remainder_text, spans=unit["semantic_passage"]["spans"],
                               assessment=assessment, version=source_version)
            out.append(((int(public["position"]), start), unit))
    return out


def _paths_related(left: list[str], right: list[str]) -> bool:
    if left == right:
        return True
    if not left or not right:
        return False
    short, long = (left, right) if len(left) <= len(right) else (right, left)
    return long[: len(short)] == short


def _resolve_evidence_ref(
    raw_ref: Any,
    *,
    evidence_by_id: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    candidate_section_path: list[str],
    code_prefix: str,
) -> tuple[str, dict[str, Any]]:
    if _FINDING.get() is not None:
        _FINDING.get().update(field=code_prefix, evidence_ref=raw_ref)
    if not isinstance(raw_ref, dict):
        _fail(f"{code_prefix}_missing")
    _require_only_keys(raw_ref, _SPAN_KEYS, f"{code_prefix}_contains_untrusted_fields")
    block_id = str(raw_ref.get("block_id") or "")
    if block_id not in evidence_by_id:
        _fail(f"{code_prefix}_unknown_block")
    start = raw_ref.get("start")
    end = raw_ref.get("end")
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, int)
        or not isinstance(end, int)
    ):
        _fail(f"{code_prefix}_bounds_invalid")
    public, source = evidence_by_id[block_id]
    text = str(public["text"])
    if start < 0 or end <= start or end > len(text):
        _fail(f"{code_prefix}_bounds_invalid")
    if not _paths_related(candidate_section_path, list(public["section_path"])):
        _fail(f"{code_prefix}_cross_section")
    evidence_text = normalize_visible_prose(text[start:end])
    if not evidence_text:
        _fail(f"{code_prefix}_empty")
    return evidence_text, {
        "block_id": block_id,
        "start": start,
        "end": end,
        "source_fragment_ids": source_fragment_ids_for_text(
            source,
            start=start,
            end=end,
        ),
    }


def _direction_ref_within_candidate(
    evidence: dict[str, Any],
    selected: list[dict[str, Any]],
) -> bool:
    for row in selected:
        if row["block_id"] != evidence["block_id"]:
            continue
        if evidence["start"] >= row["start"] and evidence["end"] <= row["end"]:
            return True
    return False


def _source_heading(public, source):
    # Explicit extractor structure only; a short body can look like a heading.
    return source.get("object_type") == "heading" or public.get("heading") == public["text"]


def _applicable_strength_ranges(selected, evidence_by_id, *, candidate_selection=None, lead_in=False):
    """Source-owned ranges, not model proximity or a matching section alone.

    Candidate text and whitespace-adjacent trailing stamps belong to the
    selection. Genuine source headings may cover several recommendations;
    their structural path and intervening headings bound that group.
    """
    ranges = [{**row, "reason": "selected_text"} for row in selected]
    if lead_in:
        # B5-c: a v3 core may bind a label directly before it in the same
        # object and sentence (only colon/spaces between). Never a list intro.
        first = selected[0]
        span = preceding_source_strength_span(evidence_by_id[first["block_id"]][0]["text"], first["start"])
        if span and any(row["block_id"] == first["block_id"] and row["start"] <= span[0]
                        for row in candidate_selection or ()):
            ranges.append({"block_id": first["block_id"], "start": span[0], "end": span[1],
                           "text": evidence_by_id[first["block_id"]][0]["text"][span[0]:span[1]],
                           "reason": "preceding_strength_label"})
    for row in selected:
        public, _ = evidence_by_id[row["block_id"]]
        end = row["end"]
        while (span := adjacent_source_strength_span(public["text"], end)):
            ranges.append({"block_id": row["block_id"], "start": span[0], "end": span[1],
                           "text": public["text"][span[0]:span[1]],
                           "reason": "adjacent_strength_label"})
            end = span[1]
    # Historical producers also expose a stamp as its own source fragment.
    # It must be the next complete block after the complete selection, with
    # no intervening prose or section boundary. Never borrow a preceding stamp.
    candidate_selection = candidate_selection or selected
    last = candidate_selection[-1]
    owner = evidence_by_id[last["block_id"]][0]
    # Core-local inline stamps may extend the last selected span. They cannot
    # move the standalone-label boundary before another selected block.
    end = max(last["end"], end) if last["block_id"] == selected[-1]["block_id"] else last["end"]
    if all(char.isspace() or char in ".!?:;," for char in owner["text"][end:]):
        by_position = {public["position"]: (public, source) for public, source in evidence_by_id.values()}
        position = owner["position"] + 1
        while position in by_position:
            following, source = by_position[position]
            if (following["section_path"] != owner["section_path"]
                    or _source_heading(following, source)
                    or not is_source_strength_label(following["text"])):
                break
            ranges.append({"block_id": following["block_id"], "start": 0,
                           "end": len(following["text"]), "text": following["text"],
                           "reason": "adjacent_strength_label"})
            position += 1
    first = evidence_by_id[candidate_selection[0]["block_id"]][0]
    owner = evidence_by_id[candidate_selection[-1]["block_id"]][0]
    headings = [public for public, source in evidence_by_id.values()
                if _source_heading(public, source)]
    path = first["section_path"]
    for heading in headings:
        scope = heading["section_path"]
        if (not scope or path[:len(scope)] != scope
                or heading["position"] >= first["position"]):
            continue
        # Bound the whole selection, not just its first span. A repeated path
        # cannot reopen a scope closed by a same-level or parent heading.
        scope_end = min((other["position"] for other in headings
                         if heading["position"] < other["position"]
                         and len(other["section_path"]) <= len(scope)), default=None)
        if scope_end is not None and owner["position"] >= scope_end:
            continue
        ranges.append({"block_id": heading["block_id"], "start": 0,
                       "end": len(heading["text"]), "text": heading["text"],
                       "reason": "shared_heading", "scope": {
                           "start_position": heading["position"], "end_position": scope_end}})
    return ranges


def _recommendation_semantics_from_proposal(
    raw_semantics: Any,
    *,
    proposed_type: str,
    selected: list[dict[str, Any]],
    evidence_by_id: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    core_span: dict | None = None,
    core_contract_v3: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if raw_semantics is None:
        return None, None
    if proposed_type != "recommendation":
        _fail("recommendation_semantics_on_non_recommendation")
    if not isinstance(raw_semantics, dict):
        _fail("recommendation_semantics_invalid")
    _require_only_keys(
        raw_semantics,
        _RECOMMENDATION_KEYS,
        "recommendation_semantics_contains_untrusted_fields",
    )

    direction = str(raw_semantics.get("direction") or "").strip()
    if direction not in {"for", "against"}:
        _fail("recommendation_direction_invalid")

    candidate_section_path = list(selected[0]["section_path"])
    direction_text, direction_evidence = _resolve_evidence_ref(
        raw_semantics.get("direction_evidence"),
        evidence_by_id=evidence_by_id,
        candidate_section_path=candidate_section_path,
        code_prefix="recommendation_direction_evidence",
    )
    if not _direction_ref_within_candidate(direction_evidence, selected):
        _fail("recommendation_direction_evidence_outside_candidate")
    literal_direction = source_label_direction(direction_text)
    if literal_direction is not None and literal_direction != direction:
        _fail("recommendation_direction_literal_mismatch", field="direction", proposed_value=direction, observed_value=literal_direction, evidence_ref=raw_semantics.get("direction_evidence"), reconstructed_text=direction_text)

    status = str(raw_semantics.get("strength_status") or "").strip()
    if status not in {"explicit", "not_stated", "unmapped"}:
        _fail("recommendation_strength_status_invalid")
    strength = raw_semantics.get("strength")
    strength_evidence: dict[str, Any] | None = None
    strength_text: str | None = None
    strength_selection = selected
    verbal = []
    if core_span is not None:
        core = _source_bound_relation_span(core_span, evidence_by_id=evidence_by_id,
                                          code_prefix="recommendation_strength_evidence")
        if not any(row["block_id"] == core["block_id"]
                   and row["start"] <= core["start"] < core["end"] <= row["end"]
                   for row in selected):
            _fail("recommendation_strength_evidence_outside_candidate")
        core["text"] = evidence_by_id[core["block_id"]][0]["text"][core["start"]:core["end"]]
        strength_selection = [core]
        if core_contract_v3:
            # B5-c: verbal strength counts only inside the core itself.
            verbal = [(core["block_id"], match) for match in source_verbal_strength_cues(
                evidence_by_id[core["block_id"]][0]["text"], core["start"], core["end"])]
    applicable = _applicable_strength_ranges(strength_selection, evidence_by_id, candidate_selection=selected,
                                             lead_in=core_contract_v3 and core_span is not None)
    cues = [match.group() for row in applicable for match in source_strength_cues(row["text"])]
    strengths = {source_literal_strength(cue) for cue in cues} | ({"strong"} if verbal else set())
    directions = ({source_label_direction(cue) for cue in cues} - {None}) | {verbal_cue_direction(m) for _, m in verbal}
    cues += [match.group() for _, match in verbal]
    if verbal and direction not in directions:
        _fail("recommendation_direction_literal_mismatch", field="direction", proposed_value=direction,
              observed_value=sorted(directions)[0], evidence_ref=raw_semantics.get("direction_evidence"))

    def verbal_in(evidence):
        return [m for block_id, m in verbal if block_id == evidence["block_id"]
                and evidence["start"] <= m.start() and m.end() <= evidence["end"]]
    assessment = {
        "outcome": "conflicting" if len(strengths) > 1 or len(directions) > 1
                   else "matching" if cues else "absent",
        "ranges": [{key: row[key] for key in ("block_id", "start", "end", "reason", "scope")
                    if key in row} for row in applicable],
    }
    if _FINDING.get() is not None:
        _FINDING.get()["strength_applicability"] = assessment

    if status == "explicit":
        if strength not in {"strong", "weak"}:
            _fail("recommendation_strength_invalid")
        strength_text, strength_evidence = _resolve_evidence_ref(
            raw_semantics.get("strength_evidence"),
            evidence_by_id=evidence_by_id,
            candidate_section_path=candidate_section_path,
            code_prefix="recommendation_strength_evidence",
        )
        literal = source_literal_strength(strength_text)
        if literal is None and verbal_in(strength_evidence):
            literal = "strong"
        if literal != strength:
            _fail("recommendation_strength_literal_mismatch", field="strength", proposed_value=strength, observed_value=literal, evidence_ref=raw_semantics.get("strength_evidence"), reconstructed_text=strength_text)
        label_direction = source_label_direction(strength_text)
        if label_direction is not None and label_direction != direction:
            _fail("recommendation_direction_literal_mismatch", field="direction", proposed_value=direction, observed_value=label_direction, evidence_ref=raw_semantics.get("strength_evidence"), reconstructed_text=strength_text)
    elif status == "not_stated":
        if strength is not None or raw_semantics.get("strength_evidence") is not None:
            _fail("recommendation_strength_not_stated_invalid")
        if cues:
            _fail("recommendation_strength_not_stated_conflict")
    else:
        if strength is not None:
            _fail("recommendation_strength_unmapped_invalid")
        strength_text, strength_evidence = _resolve_evidence_ref(
            raw_semantics.get("strength_evidence"),
            evidence_by_id=evidence_by_id,
            candidate_section_path=candidate_section_path,
            code_prefix="recommendation_strength_evidence",
        )
        if source_literal_strength(strength_text) is not None or verbal_in(strength_evidence):
            _fail("recommendation_strength_unmapped_literal_conflict")

    if strength_evidence is not None:
        bound_range = next((row for row in applicable
                            if row["block_id"] == strength_evidence["block_id"]
                            and row["start"] <= strength_evidence["start"]
                            and strength_evidence["end"] <= row["end"]), None)
        assessment["reference_applicable"] = bound_range is not None
        if bound_range is None:
            _fail("recommendation_strength_evidence_not_applicable")
        assessment["binding_reason"] = bound_range["reason"]
        if status == "explicit" and (strengths - {strength} or directions - {direction}):
            assessment["outcome"] = "conflicting"
            _fail("recommendation_strength_evidence_conflict")

    semantics = {
        "version": RECOMMENDATION_SEMANTICS_VERSION,
        "direction": direction,
        "strength": strength,
        "strength_status": status,
        "direction_evidence_span": direction_text,
        "strength_evidence_span": strength_text,
        "source_label": strength_text,
        "normalization_scheme": "source_literal_v1",
    }
    if validate_recommendation_semantics(semantics, confirmed=False):
        _fail("recommendation_semantics_invalid")

    evidence = {
        "version": RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION,
        "direction": direction_evidence,
        "strength": strength_evidence,
    }
    return semantics, evidence


STRENGTH_LABEL_EVIDENCE = "recommendation_strength_label_evidence"
STRENGTH_LABEL_SELECTION = "recommendation_strength_label"


def bind_annotation_strength_label(selected, blocks, manual=None, *, fragments):
    """Bind an explicit strength cue using the existing applicability owner."""
    if not selected:
        return None
    from src.vorming.docling_contract_v1 import CONTRACT as DOCLING_CONTRACT

    def resolve(span, prefix):
        return _resolve_evidence_ref(
            {key: span[key] for key in _SPAN_KEYS}, evidence_by_id=blocks,
            candidate_section_path=list(selected[0]["section_path"]), code_prefix=prefix)

    cues = {}
    docling_bindings = None
    for row in _applicable_strength_ranges(selected, blocks):
        # Only the statement itself or a label directly after it is evidence for
        # this recommendation. A shared heading can cover several statements.
        if row["reason"] not in {"selected_text", "adjacent_strength_label"}:
            continue
        matches = list(source_strength_cues(row["text"]))
        if not matches:
            continue
        public, source = blocks[row["block_id"]]
        if str(source.get("parser_version") or "").startswith(DOCLING_CONTRACT + "/"):
            if docling_bindings is None:
                record = getattr(fragments, "extraction_record", None) or {}
                docling_bindings = {binding["fragment_id"]: binding for binding in record.get("bindings", [])}
            if any(fragment_id not in docling_bindings
                   or docling_bindings[fragment_id].get("table_cell") is not None
                   for fragment_id in public["source_fragment_ids"]):
                continue
        for match in matches:
            if row["reason"] == "selected_text":
                if (row["text"][match.end():].strip(" \t.!?:;,")
                        and (row["text"][:match.start()].strip()
                             or not row["text"][match.end():].lstrip().startswith(":"))):
                    continue
            elif not is_source_strength_label(row["text"]):
                continue
            anchor = (row["block_id"], row["start"] + match.start(), row["start"] + match.end())
            cues[anchor] = match.group()
    strengths = {source_literal_strength(cue) for cue in cues.values()}
    directions = {source_label_direction(cue) for cue in cues.values()} - {None}
    if len(strengths) > 1 or len(directions) > 1:
        if manual is not None:
            _fail("recommendation_strength_evidence_conflict")
        return None
    if manual is not None:
        text, proof = resolve(manual, "recommendation_strength_label")
        matching = [cue for (block_id, start, end), cue in cues.items()
                    if block_id == proof["block_id"] and proof["start"] <= start < end <= proof["end"]]
        if not matching or not is_source_strength_label(text):
            _fail("recommendation_strength_label_not_applicable")
    elif cues:
        block_id, start, end = next(iter(cues))
        text, proof = resolve(dict(block_id=block_id, start=start, end=end), "recommendation_strength_label")
    else:
        return None
    # The direction anchor stays inside the statement. The label proves strength
    # and can constrain the direction when the source states it explicitly.
    _, direction_anchor = resolve(selected[0], "recommendation_direction_evidence")
    return {"version": "annotation-strength-label-v1", "selection": "manual" if manual is not None else "automatic",
            "direction_anchor": direction_anchor, "label": proof, "text": text}


def annotation_strength_label(payload, *, fragments):
    """Reconstruct the annotation's exact statement and its separate label."""
    if payload.get("object_type") != "recommendation":
        return None
    from src.vorming.knowledge_materialisation_v1 import _read_source_blocks
    blocks = _read_source_blocks(preserve_fragments(fragments), include_headings=True)
    selected = []
    for span in payload["ranges"]:
        if span["role"] != "core":
            continue
        public, _ = blocks[span["block_id"]]
        selected.append({**span, "text": public["text"][span["start"]:span["end"]],
                         "section_path": public["section_path"]})
    return bind_annotation_strength_label(selected, blocks, payload.get(STRENGTH_LABEL_SELECTION), fragments=fragments)


@_finding_scope
def validate_bound_recommendation_semantics(obj, *, fragments):
    """Recheck new evidence at materialisation/Admission; leave old records alone."""
    # Formation specs keep evidence at the top level even with ancillary metadata;
    # canonical revisions keep it inside metadata.
    canonical = isinstance(obj.get("content"), dict)
    if canonical and ({"recommendation_semantics_evidence", STRENGTH_LABEL_EVIDENCE} & obj.keys()):
        _fail("recommendation_semantics_binding_mismatch")
    metadata = (obj.get("metadata") or {}) if canonical else obj
    evidence = metadata.get("recommendation_semantics_evidence") or {}
    from src.vorming.knowledge_materialisation_v1 import _read_source_blocks
    strength_label = metadata.get(STRENGTH_LABEL_EVIDENCE)
    human = (metadata.get("human_annotation") if canonical else (obj.get("metadata") or {}).get("human_annotation")) or {}
    proposal = obj.get(PROPOSED_FIELD)
    if obj.get("proposed_object_type") != "recommendation":
        if strength_label is not None:
            _fail("recommendation_strength_label_binding_mismatch")
        return
    if strength_label is None and not human.get(STRENGTH_LABEL_SELECTION) and proposal is None:
        return
    if proposal is not None:
        if (not isinstance(evidence, dict)
                or evidence.get("version") not in SUPPORTED_RECOMMENDATION_SEMANTICS_EVIDENCE_VERSIONS):
            _fail("recommendation_semantics_evidence_version_invalid")
        if evidence["version"] != RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION and strength_label is None:
            return
    semantics = obj.get(PROPOSED_FIELD)
    blocks = _read_source_blocks(preserve_fragments(fragments), include_headings=True)
    spans = (metadata.get("semantic_passage") or {}).get("spans") or []
    selected = []
    for span in spans:
        public, _ = blocks[span["block_id"]]
        selected.append({**span, "text": public["text"][span["start"]:span["end"]],
                         "section_path": public["section_path"]})
    if not selected:
        _fail("recommendation_semantics_invalid")
    if strength_label is not None or human.get(STRENGTH_LABEL_SELECTION):
        if not human:
            _fail("recommendation_strength_label_binding_mismatch")
        verified = bind_annotation_strength_label(selected, blocks, human.get(STRENGTH_LABEL_SELECTION), fragments=fragments)
        if verified != strength_label or verified is None:
            _fail("recommendation_strength_label_binding_mismatch")
    if proposal is None or evidence["version"] != RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION:
        return
    if not isinstance(semantics, dict):
        _fail("recommendation_semantics_invalid")
    def wire(ref):
        return {key: ref[key] for key in _SPAN_KEYS} if isinstance(ref, dict) else None
    rebuilt, binding = _recommendation_semantics_from_proposal(
        {"direction": semantics.get("direction"), "direction_evidence": wire(evidence.get("direction")),
         "strength": semantics.get("strength"), "strength_status": semantics.get("strength_status"),
         "strength_evidence": wire(evidence.get("strength"))},
        proposed_type=obj.get("proposed_object_type"), selected=selected, evidence_by_id=blocks,
        core_span=(((metadata.get("source_bound_fields") or {}).get("evidence") or {})
                   .get("recommendation_evidence_span") or {}).get("span"),
        core_contract_v3=(metadata.get("source_bound_fields") or {}).get("version") == "source-bound-fields-v3")
    if rebuilt != semantics or binding != evidence:
        _fail("recommendation_semantics_binding_mismatch")


def confirmed_strength_reference(obj):
    """Return the existing source reference for an explicit, confirmed label."""
    if obj.get("confirmed_object_type") != "recommendation" or obj.get("proposed_object_type") != "recommendation":
        return None
    semantics = confirmed_recommendation_semantics_of(obj)
    text = semantics.get("strength_evidence_span")
    if (semantics.get("strength_status") != "explicit" or not isinstance(text, str)
            or semantics.get("source_label") != text or not is_source_strength_label(text)
            or validate_recommendation_semantics(semantics, confirmed=True)):
        return None
    direction = source_label_direction(text)
    if (source_literal_strength(text) != semantics.get("strength")
            or direction is not None and direction != semantics.get("direction")):
        return None
    metadata = obj.get("metadata") or {}
    annotation = metadata.get(STRENGTH_LABEL_EVIDENCE)
    if isinstance(annotation, dict) and annotation.get("text") == text:
        return annotation.get("label")
    proof = metadata.get("recommendation_semantics_evidence")
    proposed = obj.get(PROPOSED_FIELD)
    if (isinstance(proof, dict) and proof.get("version") == RECOMMENDATION_SEMANTICS_EVIDENCE_VERSION
            and isinstance(proposed, dict) and proposed.get("strength_evidence_span") == text):
        return proof.get("strength")
    return None


def standalone_strength_anchor(spans, source_blocks):
    """Identify one exact cue, allowing surrounding source whitespace."""
    if len(spans) != 1:
        return None
    span = spans[0]
    block_id, start, end = span["block_id"], span["start"], span["end"]
    block = source_blocks.get(block_id)
    if block is None or not 0 <= start < end <= len(block[0]["text"]):
        return None
    text = block[0]["text"][start:end]
    cue = text.strip()
    matches = list(source_strength_cues(cue))
    if len(matches) != 1 or matches[0].span() != (0, len(cue)):
        return None
    start += len(text) - len(text.lstrip())
    return [block_id, start, start + len(cue)]


def validated_confirmed_strength_anchor(obj, *, fragments, source_blocks):
    reference = confirmed_strength_reference(obj)
    if not isinstance(reference, dict):
        return None
    if getattr(fragments, "name", "full") != "full" or not getattr(getattr(fragments, "root", None), "complete", True):
        return None
    try:
        # Applicability and conflicts are rechecked against the retained source,
        # including following labels and headings outside the selection.
        validate_bound_recommendation_semantics(obj, fragments=fragments)
        return standalone_strength_anchor([reference], source_blocks)
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        # A retained extractor record can fail its integrity check on access.
        return None


def _span_signature(spans: list[dict[str, Any]]) -> tuple[tuple[str, int, int], ...]:
    return tuple(
        sorted(
            (
                str(span.get("block_id") or ""),
                int(span.get("start") or 0),
                int(span.get("end") or 0),
            )
            for span in spans
        )
    )


def _source_bound_relation_span(
    raw_ref: Any,
    *,
    evidence_by_id: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    code_prefix: str,
) -> dict[str, Any]:
    if not isinstance(raw_ref, dict):
        _fail(f"{code_prefix}_missing")
    _require_only_keys(raw_ref, _SPAN_KEYS, f"{code_prefix}_contains_untrusted_fields")
    block_id = str(raw_ref.get("block_id") or "")
    if block_id not in evidence_by_id:
        _fail(f"{code_prefix}_unknown_block")
    start = raw_ref.get("start")
    end = raw_ref.get("end")
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, int)
        or not isinstance(end, int)
    ):
        _fail(f"{code_prefix}_bounds_invalid")
    public, source = evidence_by_id[block_id]
    text = str(public["text"])
    if start < 0 or end <= start or end > len(text):
        _fail(f"{code_prefix}_bounds_invalid")
    if not normalize_visible_prose(text[start:end]):
        _fail(f"{code_prefix}_empty")
    return {
        "block_id": block_id,
        "start": start,
        "end": end,
        "source_fragment_ids": source_fragment_ids_for_text(
            source,
            start=start,
            end=end,
        ),
    }


def _relation_spans(
    raw_spans: Any,
    *,
    evidence_by_id: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    code_prefix: str,
) -> list[dict[str, Any]]:
    if not isinstance(raw_spans, list) or not raw_spans:
        _fail(f"{code_prefix}_required")
    rows = [
        _source_bound_relation_span(
            row,
            evidence_by_id=evidence_by_id,
            code_prefix=code_prefix,
        )
        for row in raw_spans
    ]
    keys = [(row["block_id"], row["start"], row["end"]) for row in rows]
    if len(keys) != len(set(keys)):
        _fail(f"{code_prefix}_duplicate")
    return rows


def attach_relation_proposals(
    units: list[dict[str, Any]],
    *,
    raw_relations: Any,
    evidence_fragments: Iterable[dict[str, Any]],
    object_version: str,
) -> None:
    evidence_by_id = {
        public["block_id"]: (public, source)
        for public, source in _reconstructed_blocks(preserve_fragments(evidence_fragments))
    }
    if raw_relations is None:
        raw_relations = []
    if not isinstance(raw_relations, list):
        _fail("knowledge_relations_invalid")

    by_signature: dict[tuple[tuple[str, int, int], ...], dict[str, Any]] = {}
    for unit in units:
        semantic = unit.get("semantic_passage")
        if (
            not isinstance(semantic, dict)
            or semantic.get("selection_origin") != SELECTION_ORIGIN_PROPOSAL
        ):
            continue
        spans = semantic.get("spans")
        if not isinstance(spans, list) or not spans:
            continue
        signature = _span_signature(spans)
        if signature in by_signature:
            _fail("relation_target_ambiguous")
        by_signature[signature] = unit

    proposed_by_source: dict[str, list[dict[str, Any]]] = {}
    evidence_by_source: dict[str, list[dict[str, Any]]] = {}

    for raw in raw_relations:
        if not isinstance(raw, dict):
            _fail("knowledge_relation_invalid")
        _require_only_keys(raw, _RELATION_KEYS, "knowledge_relation_contains_untrusted_fields")

        relation_type = str(raw.get("relation_type") or "").strip()
        if relation_type not in PROPOSABLE_RELATION_TYPES:
            _fail("relation_type_invalid")

        source_spans = _relation_spans(
            raw.get("source_spans"),
            evidence_by_id=evidence_by_id,
            code_prefix="relation_source_evidence",
        )
        target_spans = _relation_spans(
            raw.get("target_spans"),
            evidence_by_id=evidence_by_id,
            code_prefix="relation_target_evidence",
        )
        evidence_spans = _relation_spans(
            raw.get("evidence_spans"),
            evidence_by_id=evidence_by_id,
            code_prefix="relation_evidence",
        )

        source = by_signature.get(_span_signature(source_spans))
        target = by_signature.get(_span_signature(target_spans))
        if source is None:
            _fail("relation_source_missing")
        if target is None:
            _fail("relation_target_missing")

        relation = build_knowledge_relation(
            source_object_id=str(source["object_id"]),
            source_object_version=object_version,
            relation_type=relation_type,
            target_object_id=str(target["object_id"]),
            target_object_version=object_version,
        )
        proposed_by_source.setdefault(str(source["object_id"]), []).append(relation)
        evidence_by_source.setdefault(str(source["object_id"]), []).append(
            {
                "relation_id": relation["relation_id"],
                "relation_type": relation_type,
                "target_object_id": relation["target_object_id"],
                "target_object_version": relation["target_object_version"],
                "source_spans": source_spans,
                "target_spans": target_spans,
                "evidence_spans": evidence_spans,
            }
        )

    for unit in units:
        object_id = str(unit.get("object_id") or "")
        relations = proposed_by_source.get(object_id)
        if not relations:
            continue
        canonical = canonicalize_knowledge_relation_set(
            relations,
            source_object_id=object_id,
            source_object_version=object_version,
        )
        unit[PROPOSED_RELATIONS_FIELD] = canonical
        # D4.2 compatibility mirror only; this remains unconfirmed and is not
        # serving authority. D4.4 removes the serving dependency on this field.
        unit["relations"] = [
            {
                "relation_type": row["relation_type"],
                "target_object_id": row["target_object_id"],
                "target_object_version": row["target_object_version"],
                "confirmed": False,
            }
            for row in canonical
        ]
        unit["knowledge_relation_evidence"] = {
            "version": RELATION_EVIDENCE_VERSION,
            "relations": evidence_by_source[object_id],
        }


def semantic_coverage_units(
    fragments: Iterable[dict[str, Any]],
    *,
    document_id: str,
    source_version: str = "source-accountability-v1",
) -> list[dict[str, Any]]:
    """Preserve source-only content when no candidate-selectable block exists."""

    reconstructed = _reconstructed_blocks(preserve_fragments(fragments))
    rows = _coverage_remainders(
        reconstructed,
        document_id=document_id,
        selected_ranges_by_block={},
        source_version=source_version,
    )
    rows.sort(key=lambda pair: pair[0])
    return [unit for _position, unit in rows]


@_finding_scope
def _project_semantic_selection(
    fragments: Iterable[dict[str, Any]],
    *,
    document_id: str,
    proposal: dict[str, Any],
    evidence_fragments: Iterable[dict[str, Any]] | None = None,
    allowed_candidate_block_ids: set[str] | None = None,
    field_contract_v2: bool = False,
    field_contract_v3: bool = False,
    include_coverage: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate a proposal. Return selection decisions and, optionally, coverage."""

    fragments_list = preserve_fragments(fragments)
    evidence_list = preserve_fragments(evidence_fragments) if evidence_fragments is not None else fragments_list

    if not isinstance(proposal, dict):
        _fail("semantic_proposal_invalid")
    _require_only_keys(proposal, _TOP_LEVEL_KEYS | ({"source_assessments"} if (field_contract_v2 or field_contract_v3) else set()), "semantic_proposal_contains_untrusted_fields")

    raw_objects = proposal.get("objects", [])
    raw_relations = proposal.get("relations", [])
    abstain_reason = str(proposal.get("abstain_reason") or "").strip()
    if isinstance(raw_objects, list) and (len(raw_objects) > 4096 or not isinstance(raw_relations, list) or len(raw_relations) > 8192):
        _fail("semantic_proposal_limit_exceeded")
    if not isinstance(raw_objects, list):
        _fail("semantic_objects_invalid")
    if abstain_reason:
        if raw_objects:
            _fail("semantic_abstain_with_objects")
    if not raw_objects and not abstain_reason and not proposal.get("source_assessments"):
        _fail("semantic_empty_proposal")

    reconstructed = _reconstructed_blocks(fragments_list)
    by_id = {public["block_id"]: (public, source) for public, source in reconstructed}
    evidence_reconstructed = _reconstructed_blocks(evidence_list)
    evidence_by_id = {
        public["block_id"]: (public, source)
        for public, source in evidence_reconstructed
    }
    block_order = {
        str(public["block_id"]): index
        for index, (public, _source) in enumerate(reconstructed)
    }
    units_with_position: list[tuple[tuple[int, int], dict[str, Any]]] = []
    selected_ranges_by_block: dict[str, list[tuple[int, int]]] = {}

    for candidate_index, raw_object in enumerate(raw_objects):
        _FINDING.set({"candidate_index": candidate_index, "proposed_object": raw_object})
        if not isinstance(raw_object, dict):
            _fail("semantic_object_invalid")
        _require_only_keys(raw_object, _OBJECT_KEYS | ({"field_evidence", "context_evidence"} if (field_contract_v2 or field_contract_v3) else set()), "semantic_object_contains_untrusted_fields")

        proposed_type = str(
            raw_object.get("proposed_object_type") or DEFAULT_OBJECT_TYPE
        ).strip()
        if proposed_type not in ALLOWED_PROPOSED_TYPES:
            _fail("semantic_object_type_invalid")

        raw_spans = raw_object.get("spans")
        if not isinstance(raw_spans, list) or not raw_spans:
            _fail("semantic_object_spans_required")

        selected: list[dict[str, Any]] = []
        seen_ranges: set[tuple[str, int, int]] = set()
        for raw_span in raw_spans:
            _FINDING.get().update(source_span=raw_span)
            if not isinstance(raw_span, dict):
                _fail("semantic_span_invalid")
            _require_only_keys(raw_span, _SPAN_KEYS, "semantic_span_contains_untrusted_fields")

            block_id = str(raw_span.get("block_id") or "")
            if block_id not in by_id:
                _fail("semantic_span_unknown_block")
            if (
                allowed_candidate_block_ids is not None
                and block_id not in allowed_candidate_block_ids
            ):
                _fail("semantic_span_not_candidate_selectable", candidate_selectable=False)

            start = raw_span.get("start")
            end = raw_span.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, int)
                or not isinstance(end, int)
            ):
                _fail("semantic_span_bounds_invalid")

            public, source = by_id[block_id]
            text = str(public["text"])
            if start < 0 or end <= start or end > len(text):
                _fail("semantic_span_bounds_invalid")

            range_key = (block_id, start, end)
            if range_key in seen_ranges:
                _fail("semantic_span_duplicate")
            seen_ranges.add(range_key)
            selected_ranges_by_block.setdefault(block_id, []).append((start, end))

            selected_text = text[start:end]
            if not selected_text.strip():
                _fail("semantic_span_empty")
            selected.append(
                {
                    "block_id": block_id,
                    "position": int(public["position"]),
                    "start": start,
                    "end": end,
                    "text": selected_text,
                    "section_path": list(public["section_path"]),
                    "heading": public["heading"],
                    "source_fragment_ids": source_fragment_ids_for_text(
                        source,
                        start=start,
                        end=end,
                    ),
                }
            )

        selected.sort(key=lambda row: (row["position"], row["start"], row["end"]))
        section_paths = {tuple(row["section_path"]) for row in selected}
        if len(section_paths) != 1:
            _fail("semantic_cross_section_merge")

        previous_end_by_block: dict[str, int] = {}
        for row in selected:
            previous_end = previous_end_by_block.get(row["block_id"])
            if previous_end is not None and row["start"] < previous_end:
                _fail("semantic_span_overlap")
            previous_end_by_block[row["block_id"]] = row["end"]

        for previous, current in zip(selected, selected[1:]):
            if previous["block_id"] == current["block_id"]:
                block_text = str(by_id[previous["block_id"]][0]["text"])
                if block_text[previous["end"]:current["start"]].strip():
                    _fail("semantic_span_hidden_gap")
                continue
            if block_order[current["block_id"]] != block_order[previous["block_id"]] + 1:
                _fail("semantic_span_hidden_gap")
            previous_text = str(by_id[previous["block_id"]][0]["text"])
            if previous["end"] != len(previous_text) or current["start"] != 0:
                _fail("semantic_span_hidden_gap")

        candidate_text = normalize_visible_prose(" ".join(row["text"] for row in selected))
        if not candidate_text:
            _fail("semantic_candidate_empty")

        fragment_ids: list[str] = []
        for row in selected:
            for fragment_id in row["source_fragment_ids"]:
                if fragment_id not in fragment_ids:
                    fragment_ids.append(fragment_id)

        first = selected[0]
        decision: dict[str, Any] = {
            "decision_kind": "semantic_selection",
            "selection_origin": SELECTION_ORIGIN_PROPOSAL,
            "proposed_object_type": proposed_type,
            "spans": [
                {"block_id": row["block_id"], "start": row["start"], "end": row["end"]}
                for row in selected
            ],
            "source_fragment_ids": fragment_ids,
            "section_path": list(first["section_path"]),
            "heading": first["heading"],
            "context": [],
            "relations": [],
            "source_text": candidate_text,
            "source_order": [int(first["position"]), int(first["start"])],
            "emit_proposed_type": bool(
                field_contract_v2 or field_contract_v3 or proposed_type != DEFAULT_OBJECT_TYPE
            ),
            "source_mapping": [
                mapped
                for row in selected
                for mapped in mapped_raw_spans(
                    by_id[row["block_id"]][1], start=row["start"], end=row["end"]
                )
            ],
        }
        if field_contract_v2 or field_contract_v3:
            from src.vorming.source_bound_fields_v2 import KEY, CONTEXT_KEY, bind_fields, bind_context
            try:
                context = bind_context(raw_object.get("context_evidence", []), fragments=evidence_list)
                decision["context"] = context
                decision[CONTEXT_KEY] = context
                if field_contract_v3:
                    from src.vorming.source_bound_fields_v3 import bind_fields as bind_v3
                    decision[KEY] = bind_v3(raw_object.get("field_evidence"), selected=selected,
                        candidate_text=candidate_text, proposed_type=proposed_type, context=context)
                else:
                    decision[KEY] = bind_fields(raw_object.get("field_evidence"), selected=selected,
                        candidate_text=candidate_text, proposed_type=proposed_type)
            except ValueError as exc:
                _fail(str(exc), **getattr(exc, "finding", {}))
        semantics, semantics_evidence = _recommendation_semantics_from_proposal(
            raw_object.get("recommendation_semantics"),
            proposed_type=proposed_type,
            selected=selected,
            evidence_by_id=evidence_by_id,
            core_span=(((decision.get("source_bound_fields") or {}).get("evidence") or {})
                       .get("recommendation_evidence_span") or {}).get("span"),
            core_contract_v3=(decision.get("source_bound_fields") or {}).get("version") == "source-bound-fields-v3",
        )

        if semantics is not None:
            decision[PROPOSED_FIELD] = semantics
            decision["recommendation_semantics_evidence"] = semantics_evidence
        units_with_position.append(((first["position"], first["start"]), decision))

    from src.vorming.source_accountability_v1 import validate_assessments
    try:
        assessments = validate_assessments(proposal.get("source_assessments", []),
                                          [p for p, _ in reconstructed], raw_objects)
    except ValueError as exc:
        _fail(str(exc))
    if include_coverage:
        units_with_position.extend(
            _coverage_remainders(
                reconstructed,
                document_id=document_id,
                selected_ranges_by_block=selected_ranges_by_block,
                assessments=assessments,
                context_spans=[entry["span"] for _, decision in units_with_position
                    for entry in decision.get("context", [])
                    if isinstance(entry, dict) and entry.get("span") and not entry.get("unresolved_reason")] if field_contract_v3 else None,
                source_version="source-accountability-v2" if field_contract_v3 else "source-accountability-v1",
            )
        )
    units_with_position.sort(key=lambda pair: pair[0])
    decisions = [row for _position, row in units_with_position if row.get("decision_kind") == "semantic_selection"]
    coverage = [row for _position, row in units_with_position if row.get("decision_kind") != "semantic_selection"]
    raw_relations = proposal.get("relations") if isinstance(proposal.get("relations"), list) else []
    for decision in decisions:
        signature = tuple((span["block_id"], span["start"], span["end"]) for span in decision["spans"])
        decision["relations"] = [
            raw for raw in raw_relations
            if isinstance(raw, dict) and (
                _raw_relation_signature(raw.get("source_spans")) == signature
                or _raw_relation_signature(raw.get("target_spans")) == signature
            )
        ]
    return decisions, coverage


def _raw_relation_signature(spans: Any) -> tuple:
    if not isinstance(spans, list):
        return ()
    rows = []
    for span in spans:
        if not isinstance(span, dict):
            return ()
        rows.append((str(span.get("block_id") or ""), span.get("start"), span.get("end")))
    return tuple(rows)


@_finding_scope
def semantic_units_from_proposal(
    fragments: Iterable[dict[str, Any]],
    *,
    document_id: str,
    proposal: dict[str, Any],
    evidence_fragments: Iterable[dict[str, Any]] | None = None,
    allowed_candidate_block_ids: set[str] | None = None,
    field_contract_v2: bool = False,
    field_contract_v3: bool = False,
    include_coverage: bool = True,
) -> list[dict[str, Any]]:
    """Validate a proposal and return SemanticSelectionDecisions only.

    This function does not create a KnowledgeCandidate. include_coverage is
    ignored: coverage records are source accountability and are returned only
    by source_coverage_records.
    """

    decisions, _coverage = _project_semantic_selection(
        fragments,
        document_id=document_id,
        proposal=proposal,
        evidence_fragments=evidence_fragments,
        allowed_candidate_block_ids=allowed_candidate_block_ids,
        field_contract_v2=field_contract_v2,
        field_contract_v3=field_contract_v3,
        include_coverage=False,
    )
    return decisions


def source_coverage_records(
    fragments: Iterable[dict[str, Any]],
    *,
    document_id: str,
    proposal: dict[str, Any],
    evidence_fragments: Iterable[dict[str, Any]] | None = None,
    allowed_candidate_block_ids: set[str] | None = None,
    field_contract_v2: bool = False,
    field_contract_v3: bool = False,
) -> list[dict[str, Any]]:
    """Source-accountability rows for text the selection did not take.

    These are not KnowledgeCandidates.
    """

    _decisions, coverage = _project_semantic_selection(
        fragments,
        document_id=document_id,
        proposal=proposal,
        evidence_fragments=evidence_fragments,
        allowed_candidate_block_ids=allowed_candidate_block_ids,
        field_contract_v2=field_contract_v2,
        field_contract_v3=field_contract_v3,
        include_coverage=True,
    )
    return coverage
