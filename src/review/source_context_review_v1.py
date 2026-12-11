"""Controleert bij toelating de letterlijke brontrouw en de realisatie van gekoppelde context (actief in de annotatieroute).

Leest daarnaast `confirmed_source_context` uit de vervallen reviewer-route; dat
veld wordt niet meer geschreven. Zie docs/SOURCE_CONTEXT_REVIEW_CONTRACT.md.
"""
from __future__ import annotations

from typing import Any, Iterable

from src.vorming.source_reference_primitives_v1 import LINKS_KEY, ROLE_KEY, links_of, literal_identity, role_of
from src.vorming.source_reference_primitives_v1 import (
    CONTRACT,
)

def context_issues(objects: Iterable[dict[str, Any]]) -> dict[str, list[str]]:
    from src.review.review_card_proof_v1 import literal_link_matches, literal_refs_match
    rows = list(objects)
    by_id = {str(row.get("object_id") or ""): row for row in rows}
    issues: dict[str, list[str]] = {}
    referenced: set[str] = set()
    for target in rows:
        target_id = str(target.get("object_id") or "")
        raw = (target.get("metadata") or {}).get(LINKS_KEY)
        if raw is not None and not isinstance(raw, list):
            issues.setdefault(target_id, []).append("source_context_invalid")
            continue
        for link in raw or []:
            if not isinstance(link, dict):
                issues.setdefault(target_id, []).append("source_context_invalid")
                continue
            source_id = str(link.get("source_object_id") or "")
            source = by_id.get(source_id)
            source_role = role_of(source) if source else {}
            valid = bool(
                source and source_id != target_id
                and link.get("version") == CONTRACT
                and source_role.get("version") == CONTRACT
                and source_role.get("role") in {"label", "context"}
                and source_role.get("command_id") == link.get("command_id")
                and link.get("source_object_version") == source.get("object_version")
                and link.get("source_literal_hash") == literal_identity(source)
                and source_role.get("literal_hash") == literal_identity(source)
                and link.get("target_literal_hash") == literal_identity(target)
                and literal_link_matches(target, link, source)
                and literal_refs_match(target, link, source)
                and link.get("reviewer_id") == source_role.get("reviewer_id")
                and link.get("target_object_id") == target_id
                and link.get("role") == source_role.get("role")
                and link.get("source_sha256") == source_role.get("source_sha256") == (source.get("source") or {}).get("source_checksum")
                and link.get("source_sha256") == (target.get("source") or {}).get("source_checksum")
                and bool(link.get("command_id")) and bool(link.get("reviewer_id"))
                and bool(link.get("reason"))
            )
            if valid:
                referenced.add(source_id)
            else:
                issues.setdefault(target_id, []).append("source_context_stale")
                if source:
                    issues.setdefault(source_id, []).append("source_context_stale")
    for source in rows:
        raw_role = (source.get("metadata") or {}).get(ROLE_KEY)
        if raw_role is not None and not isinstance(raw_role, dict):
            issues.setdefault(str(source.get("object_id") or ""), []).append("source_context_invalid")
            continue
        role = role_of(source)
        if not role:
            continue
        source_id = str(source.get("object_id") or "")
        if (role.get("version") != CONTRACT or role.get("role") not in {"label", "context", "excluded"}
                or role.get("literal_hash") != literal_identity(source)
                or not role.get("reason") or not role.get("reviewer_id") or not role.get("command_id")):
            issues.setdefault(source_id, []).append("source_context_invalid")
        elif role.get("role") in {"label", "context"} and source_id not in referenced:
            issues.setdefault(source_id, []).append("source_context_target_required")
    return {key: sorted(set(value)) for key, value in issues.items()}


def projections(objects: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    rows = list(objects)
    issues = context_issues(rows)
    result = {str(row.get("object_id") or ""): {
        "role": role_of(row), "links": links_of(row),
        "target_object_ids": [], "issues": issues.get(str(row.get("object_id") or ""), []),
    } for row in rows}
    for oid, evidence in result.items():
        for link in evidence["links"]:
            source = result.get(str(link.get("source_object_id") or ""))
            if source is not None and oid not in source["target_object_ids"]:
                source["target_object_ids"].append(oid)
    return result


def projection(obj: dict[str, Any], objects: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return projections(objects)[str(obj.get("object_id") or "")]


def verify_literal_source(obj: dict[str, Any], fragments: list[dict[str, Any]], source_hash: str,
                          *, source_blocks=None) -> bool:
    """Reconstruct from source, never from a model's source_bound/status claim.

    source_blocks may carry the caller's full-source view of these same,
    unchanged fragments; every check below still runs per object.
    """
    from src.review.review_card_proof_v1 import ReviewFactSources
    if isinstance(fragments, ReviewFactSources):
        return bool(source_hash and (obj.get('source') or {}).get('source_checksum') == source_hash
                    and fragments.proof_for(obj)['literal'])
    from src.object_taxonomy_v1 import normalize_visible_prose
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    from src.vorming.source_layout_v1 import mapped_raw_spans
    refs = (obj.get("provenance") or {}).get("source_fragments") or []
    by_id = {f.get("fragment_id"): f for f in fragments}
    if not source_hash or (obj.get("source") or {}).get("source_checksum") != source_hash or not refs:
        return False
    if any(r.get("raw_object_id") not in by_id or
           r.get("raw_content_hash") != by_id[r["raw_object_id"]].get("fragment_hash") for r in refs):
        return False
    if any(by_id[r["raw_object_id"]].get("source_id") is not None and
           by_id[r["raw_object_id"]]["source_id"] != (obj.get("source") or {}).get("source_id") for r in refs):
        return False
    text = str((obj.get("content") or {}).get("clean_text") or "")
    semantic = (obj.get("metadata") or {}).get("semantic_passage")
    if not semantic:
        # Legacy/source-unit correction: retain exact whole-fragment provenance.
        literal = normalize_visible_prose(" ".join(str(by_id[r["raw_object_id"]].get("clean_text") or
            by_id[r["raw_object_id"]].get("raw_text") or "") for r in refs))
        return normalize_visible_prose(text) == literal
    try:
        blocks = (source_blocks if source_blocks is not None
                  else _read_source_blocks(fragments, include_headings=True))
        parts, mapping = [], []
        for span in semantic["spans"]:
            public, fragment = blocks[span["block_id"]]
            lo, hi = span["start"], span["end"]
            if type(lo) is not int or type(hi) is not int or not 0 <= lo < hi <= len(public["text"]):
                return False
            parts.append(public["text"][lo:hi])
            mapping.extend(mapped_raw_spans(fragment, start=lo, end=hi))
        if semantic.get("version") == "semantic-passage-v1.0.0":
            mapping = [row for row in mapping if row.get("kind") != "join_separator"]
        elif semantic.get("version") != "semantic-passage-v1.1.0":
            return False
        return (normalize_visible_prose(" ".join(parts)) == text and
                (semantic.get("source_mapping") == mapping or
                 (semantic.get("version") == "semantic-passage-v1.0.0" and "source_mapping" not in semantic)))
    except (KeyError, TypeError, ValueError):
        return False


def context_realization(candidate: dict[str, Any], *, obj: dict[str, Any] | None = None,
                        objects: Iterable[dict[str, Any]] = (),
                        fragments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Check each identified requirement independently of scan dispositions.

    This proves realization of identified context, never completeness of detection.
    Client-supplied status booleans and linked-text claims are deliberately ignored.
    """
    from src.vorming.context_scan_v1 import required_context
    from src.object_taxonomy_v1 import normalize_visible_prose
    rows = list(objects)
    by_id = {r.get("object_id"): r for r in rows}
    source_hash = str(candidate.get("source_hash") or "")
    text = normalize_visible_prose(str(candidate.get("candidate_text") or ""))
    source = normalize_visible_prose(str(candidate.get("source_text_exact") or ""))
    valid_source = verify_literal_source(obj, fragments, source_hash) if obj is not None and fragments is not None else text in source
    if obj is not None and (obj.get('source') or {}).get('version') is not None:
        valid_source = valid_source and str(obj['source']['version']) == str(candidate.get('document_version'))
    linked = []
    issues = context_issues(rows) if rows else {}
    if obj is not None and not issues.get(str(obj.get("object_id") or "")):
        for link in links_of(obj):
            owner = by_id.get(link.get("source_object_id"))
            if (owner and fragments is not None and verify_literal_source(owner, fragments, source_hash)
                    and valid_source):
                linked.append(link)
    if obj is not None and fragments is not None and valid_source:
        linked.extend(source_bound_relation_context(obj, rows, fragments, source_hash))
    realized, unresolved = [], []
    from src.vorming.source_context_binding_v1 import validated_context
    bound_context = []
    if obj is not None and fragments is not None:
        try:
            bound_context = validated_context(obj, fragments, source_hash)
        except (ValueError, KeyError, TypeError):
            valid_source = False
    for context in bound_context:
        row = {"role": context["role"], "origin": "source_bound_proposal", "text": context["text"], "span": context["span"]}
        if context["unresolved_reason"]:
            unresolved.append({**row, "reason": context["unresolved_reason"]})
        elif valid_source:
            realized.append({**row, "realization": "source_bound_context"})
    explicit_links = [r for r in bound_context if not r["unresolved_reason"] and r["role"] != "support"]
    for requirement in required_context(candidate.get("context_scan") or {}):
        literal = requirement["text"]
        if valid_source and literal in text:
            realized.append({**requirement, "realization": "inline"})
        else:
            explicit = next((entry for entry in explicit_links if literal in normalize_visible_prose(entry["text"])), None)
            binding = next((link for link in linked if literal in normalize_visible_prose(link["text"])), None)
            if valid_source and explicit:
                realized.append({**requirement, "realization": "source_bound_context", "span": explicit["span"]})
            elif valid_source and binding:
                realized.append({**requirement, "realization": "source_context_binding",
                                 "source_object_id": binding["source_object_id"],
                                 "source_object_version": binding["source_object_version"],
                                 "command_id": binding["command_id"]})
            else:
                unresolved.append({**requirement, "reason": "context_necessary_unresolved"})
    return {"version": "source-context-admission-v2", "object_id": candidate.get("candidate_id"),
            "object_version": obj.get("object_version") if obj else candidate.get("document_version"),
            "source_hash": source_hash, "literal_hash": literal_identity(obj) if obj else None,
            "realized": realized, "unresolved": unresolved,
            "source_integrity": "verified" if valid_source else "unverified",
            "detection_completeness": "not_proven"}


def source_bound_relation_context(obj: dict[str, Any], objects: list[dict[str, Any]],
                                  fragments: list[dict[str, Any]], source_hash: str) -> list[dict[str, Any]]:
    """Use existing applies_if/except_if proposal evidence, never bare relations."""
    from src.vorming.knowledge_relation_proposal_v1 import relation_proposal_admission_codes, relation_evidence_map
    from src.knowledge_relations_v1 import proposed_knowledge_relations_of
    from src.vorming.semantic_passage_v1 import _reconstructed_blocks, source_fragment_ids_for_text
    if relation_proposal_admission_codes(obj, objects=objects):
        return []
    by_id = {r.get('object_id'): r for r in objects}
    blocks = {p['block_id']: (p, f) for p, f in _reconstructed_blocks(fragments)}
    evidence = relation_evidence_map(obj)
    result = []
    for relation in proposed_knowledge_relations_of(obj):
        if relation.get('relation_type') not in {'applies_if', 'except_if'}:
            continue
        target = by_id.get(relation.get('target_object_id'))
        record = evidence.get(relation.get('relation_id'))
        if not target or not record or not verify_literal_source(target, fragments, source_hash):
            continue
        try:
            for field, owner in (('source_spans', obj), ('target_spans', target)):
                spans = record[field]
                declared = ((owner.get('metadata') or {}).get('semantic_passage') or {}).get('spans')
                if declared is None or [{k: r[k] for k in ('block_id', 'start', 'end')} for r in spans] != declared:
                    raise ValueError('relation_selection_mismatch')
            for span in record['source_spans'] + record['target_spans'] + record['evidence_spans']:
                p, f = blocks[span['block_id']]
                lo, hi = span['start'], span['end']
                if type(lo) is not int or type(hi) is not int or not 0 <= lo < hi <= len(p['text']):
                    raise ValueError('relation_bounds')
                if span['source_fragment_ids'] != source_fragment_ids_for_text(f, start=lo, end=hi):
                    raise ValueError('relation_source_mismatch')
        except (KeyError, ValueError, TypeError):
            continue
        result.append({'text': target['content']['clean_text'], 'source_object_id': target['object_id'],
                       'source_object_version': target['object_version'], 'command_id': relation['relation_id']})
    return result
