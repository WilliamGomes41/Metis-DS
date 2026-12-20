#!/usr/bin/env python3
"""Build deterministic retrieval projections from *published* V&VN knowledge objects.

This module is deliberately downstream of the canonical publication registry.
It does not approve, publish, embed, or mutate canonical knowledge objects.

Input format is the JSONL envelope produced by the canonical PostgreSQL publication export:
    {"knowledge_object": {...}, "publication": {...}}

Safety properties:
- only explicit publication envelopes are accepted;
- the canonical object itself must still be clinically approved;
- unresolved uncertainty is rejected;
- retrieval records preserve object/version/content hashes and release metadata;
- clinically relevant parent/condition context is copied into the derived view;
- chunk readiness follows meaning boundaries and reviewed relations, never a
  minimum word or token count;
- projection hashes are deterministic and can be regenerated at any time.
"""
from __future__ import annotations

import argparse
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

from src.jsonl_input import read_optional_jsonl, read_required_jsonl as read_jsonl
from src.integrity_kernel import stable_hash as canonical_hash
from src.object_taxonomy_v1 import published_object_type
from src.knowledge_relations_v1 import (
    CONFIRMED_FIELD as CONFIRMED_KNOWLEDGE_RELATIONS_FIELD,
    PROPOSED_FIELD as PROPOSED_KNOWLEDGE_RELATIONS_FIELD,
    confirmed_semantic_relations_for_serving,
    knowledge_relation_errors,
)
from src.vorming.human_annotation_fields_v1 import finding_entries
from src.vorming.recommendation_semantics_v1 import (
    CONFIRMED_FIELD as CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD,
    SOURCE_DIRECTIONAL_LABEL_RE,
    confirmed_recommendation_semantics_of,
    recommendation_semantics_errors,
)
from src.serving_relations_v1 import HISTORICAL_NON_SERVING_TYPES
from src.review.source_context_review_v1 import links_of, literal_identity, role_of, CONTRACT

_TRAILING_DIRECTIONAL_STAMP = re.compile(
    SOURCE_DIRECTIONAL_LABEL_RE.pattern + r"[\s.!?;,:]*$", SOURCE_DIRECTIONAL_LABEL_RE.flags,
)

SEARCHABLE_TYPES = {
    "definition",
    "explanation",
    "condition",
    "recommendation",
    "exception",
}

NON_SEARCHABLE_TYPES = {
    "document",
    "section",
    "supersession",
    "heading",
    "unclassified",
    "score_rule",
    "decision",
    "action",
    "out_of_scope",
    "table",
    "background",
    "patient_information",
}

CONTEXT_LABELS = {
    "applies_if": "Voorwaarde",
    "except_if": "Uitzondering",
    "defines": "Definitie",
    "explains": "Toelichting",
    "supported_by": "Onderbouwing",
    "supersedes": "Vervangt",
    "parent": "Bovenliggende context",
    "child": "Onderdeel",
}


def write_jsonl(rows: Iterable[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def publication_errors(envelope: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    obj = envelope.get("knowledge_object")
    pub = envelope.get("publication")
    if not isinstance(obj, dict):
        return ["knowledge_object_missing"]
    if not isinstance(pub, dict):
        return ["publication_envelope_missing"]
    for field in ("release_id", "release_version", "published_at"):
        if not pub.get(field):
            errors.append(f"publication_{field}_missing")
    from src.review.knowledge_object_state_v1 import has_recorded_approval
    if not has_recorded_approval(obj):
        errors.append("object_not_clinically_approved")
    if (obj.get("uncertainty") or {}).get("has_uncertainty"):
        errors.append("unresolved_uncertainty")
    if not (obj.get("provenance") or {}).get("content_hash"):
        errors.append("content_hash_missing")
    if not obj.get("object_version"):
        errors.append("object_version_missing")
    from src.vorming.decision_graph_v1 import CONTRACT as GRAPH_CONTRACT
    graph_object = (obj.get("metadata") or {}).get("decision_graph_contract") == GRAPH_CONTRACT
    if obj.get("object_type") not in SEARCHABLE_TYPES | NON_SEARCHABLE_TYPES and not graph_object:
        errors.append("unknown_object_type")
    if (
        CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD in obj
        or "proposed_recommendation_semantics" in obj
    ):
        errors.extend(
            f"recommendation_semantics:{error}"
            for error in recommendation_semantics_errors(obj)
        )
    if (
        CONFIRMED_KNOWLEDGE_RELATIONS_FIELD in obj
        or PROPOSED_KNOWLEDGE_RELATIONS_FIELD in obj
    ):
        errors.extend(
            f"knowledge_relations:{error}"
            for error in knowledge_relation_errors(obj)
        )
    return errors


def _logic_text(logic: dict[str, Any] | None) -> list[str]:
    if not logic:
        return []
    parts: list[str] = []
    for p in logic.get("predicates") or []:
        source_text = p.get("source_text")
        if source_text:
            parts.append(f"Voorwaarde: {source_text}")
        else:
            bits = [str(p.get("field") or "").strip(), str(p.get("operator") or "").strip()]
            if p.get("threshold") is not None:
                bits.append(str(p["threshold"]))
            if p.get("unit"):
                bits.append(str(p["unit"]))
            compact = " ".join(x for x in bits if x)
            if compact:
                parts.append(f"Voorwaarde: {compact}")
    if logic.get("score_points") is not None:
        parts.append(f"Score: {logic['score_points']} punt(en)")
    rt = logic.get("result_threshold")
    if rt:
        parts.append(
            "Uitkomstdrempel: "
            + " ".join(
                str(x) for x in (rt.get("operator"), rt.get("threshold"), rt.get("unit")) if x is not None
            )
        )
    if logic.get("result_action"):
        parts.append(f"Actie: {logic['result_action']}")
    return parts


def _context_summary(obj: dict[str, Any]) -> str:
    return (obj.get("content") or {}).get("clean_text", "").strip()


def _source_locator(obj: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (
            frag.get("source_locator")
            for frag in (obj.get("provenance") or {}).get("source_fragments") or []
            if (frag.get("source_locator") or {}).get("locator_value")
        ),
        None,
    )


def _finding_payload(obj):
    """Project literal evidence only. Keep workflow identifiers and card task IDs internal."""
    entries = finding_entries(obj)
    if entries is None:
        return None
    functions = {"K10": "scientific_evidence", "K12": "evidence_certainty", "K13": "expert_opinion"}
    evidence = []
    for entry in entries:
        if entry["annotation_role"] != "evidence":
            continue
        locators = []
        for ref in entry["source_refs"]:
            locator = ref.get("source_locator") or {}
            if locator.get("locator_value"):
                locators.append({key: locator[key] for key in ("locator_type", "locator_value")})
        evidence.append({
            "functions": [functions[task] for task in entry["tasks"]],
            "text": entry["text"],
            "source_locators": locators,
        })
    return {"claim": obj["content"]["clean_text"], "evidence": evidence}


def _context_roles(
    obj: dict[str, Any],
    semantic_relations: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """Return structural parent + D4.4 confirmed semantic context only."""

    roles: dict[str, str] = {}
    parent_id = str(obj.get("parent_object_id") or "").strip()
    if parent_id:
        roles[parent_id] = "parent"
    for relation in semantic_relations:
        target = str(relation.get("target_object_id") or "").strip()
        if target:
            roles[target] = str(relation.get("relation_type") or "")
    return list(roles.items())


def build_projection(envelopes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (retrieval_records, blocked_records)."""
    blocked: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    for env in envelopes:
        errs = publication_errors(env)
        if errs:
            obj = env.get("knowledge_object") or {}
            blocked.append({
                "object_id": obj.get("object_id"),
                "object_version": obj.get("object_version"),
                "errors": errs,
            })
        else:
            valid.append(env)

    # Context can only be inherited from objects present in the same published export.
    object_index = {e["knowledge_object"]["object_id"]: e["knowledge_object"] for e in valid}
    records: list[dict[str, Any]] = []
    for env in valid:
        obj = env["knowledge_object"]
        if (obj.get("metadata") or {}).get("decision_graph_contract") == "source-decision-graph-v1":
            # Decision content is served through the complete release graph,
            # never as a detached prose recommendation.
            continue
        from src.vorming.source_accountability_v1 import is_source_record
        if role_of(obj) or is_source_record(obj):
            blocked.append({"object_id": obj["object_id"], "errors": ["source_context_not_knowledge"]})
            continue
        # Canonical console objects have their own unrelated ``metadata``
        # container. The human confirmation is a top-level canonical field;
        # pass that field explicitly so generic metadata cannot shadow it.
        served_type = published_object_type(
            {"confirmed_object_type": obj.get("confirmed_object_type")}
        )
        confirmed_recommendation_semantics = (
            confirmed_recommendation_semantics_of(obj)
            if served_type == "recommendation"
            else {}
        )
        if served_type in HISTORICAL_NON_SERVING_TYPES or served_type in NON_SEARCHABLE_TYPES:
            continue
        if served_type not in SEARCHABLE_TYPES:
            continue
        pub = env["publication"]
        content = obj.get("content") or {}
        structure = obj.get("structure") or {}
        source = obj.get("source") or {}

        source_locator = _source_locator(obj)
        chunk_errors: list[str] = []
        if not str(content.get("clean_text") or "").strip():
            chunk_errors.append("semantic_content_missing")
        if not (source_locator or source.get("source_page") is not None or source.get("source_url")):
            chunk_errors.append("source_anchor_missing")
        if chunk_errors:
            blocked.append({
                "object_id": obj.get("object_id"),
                "object_version": obj.get("object_version"),
                "errors": chunk_errors,
            })
            continue

        semantic_relations = confirmed_semantic_relations_for_serving(obj)
        context_roles = _context_roles(obj, semantic_relations)
        missing_context_ids = sorted(oid for oid, _ in context_roles if oid not in object_index)
        if missing_context_ids:
            blocked.append({
                "object_id": obj.get("object_id"),
                "object_version": obj.get("object_version"),
                "errors": [f"context_target_not_published:{oid}" for oid in missing_context_ids],
            })
            continue

        stale_targets = sorted(
            str(row.get("target_object_id") or "")
            for row in semantic_relations
            if str((object_index.get(str(row.get("target_object_id") or "")) or {}).get("object_version") or "")
            != str(row.get("target_object_version") or "")
        )
        if stale_targets:
            blocked.append({
                "object_id": obj.get("object_id"),
                "object_version": obj.get("object_version"),
                "errors": [f"context_target_version_mismatch:{oid}" for oid in stale_targets],
            })
            continue

        context_ids = [oid for oid, _ in context_roles]
        applies_ids = [
            str(row["target_object_id"])
            for row in semantic_relations
            if row.get("relation_type") == "applies_if"
        ]
        except_ids = [
            str(row["target_object_id"])
            for row in semantic_relations
            if row.get("relation_type") == "except_if"
        ]
        literal_context = links_of(obj)
        # Source-bound context is part of the exact reviewed canonical object,
        # just like reviewer-linked context. It must travel with its anchor to
        # the Product API; a source record is never published separately.
        from src.vorming.source_bound_fields_v2 import CONTEXT_KEY, context_roles_for, context_matches_target
        bound_record = (obj.get("metadata") or {}).get(CONTEXT_KEY)
        bound_context = bound_record.get("entries", []) if isinstance(bound_record, dict) else []
        if CONTEXT_KEY in (obj.get("metadata") or {}) and (
            not context_matches_target(obj)
            or any(not isinstance(entry, dict) or entry.get("role") not in context_roles_for(bound_record)
                   or entry.get("unresolved_reason") is not None
                   or not isinstance(entry.get("text"), str) or not entry["text"].strip()
                   or not isinstance(entry.get("span"), dict)
                   or type(entry["span"].get("start")) is not int or type(entry["span"].get("end")) is not int
                   or entry["span"]["start"] < 0 or entry["span"]["end"] - entry["span"]["start"] != len(entry["text"])
                   or not entry.get("source_refs") for entry in bound_context)
        ):
            blocked.append({"object_id": obj["object_id"], "errors": ["source_bound_context_invalid"]})
            continue
        try:
            finding = _finding_payload(obj) if served_type == "explanation" else None
        except (ValueError, KeyError, TypeError, AttributeError):
            blocked.append({"object_id": obj["object_id"], "errors": ["annotation_finding_invalid"]})
            continue
        raw_context = (obj.get("metadata") or {}).get("confirmed_source_context")
        if raw_context is not None and (
            not isinstance(raw_context, list) or len(literal_context) != len(raw_context)
            or any(link.get("version") != CONTRACT or link.get("target_object_id") != obj["object_id"]
                   or link.get("target_literal_hash") != literal_identity(obj)
                   or link.get("source_sha256") != source.get("source_checksum")
                   or link.get("role") not in {"label", "context"}
                   or not isinstance(link.get("text"), str) or not link.get("text")
                   or not link.get("source_fragments") or not link.get("reviewer_id") or not link.get("reason")
                   for link in literal_context)
        ):
            blocked.append({"object_id": obj["object_id"], "errors": ["source_context_invalid"]})
            continue
        context_entries = [
            {
                "object_id": oid,
                "relation_type": role,
                "object_type": published_object_type(
                    {"confirmed_object_type": object_index[oid].get("confirmed_object_type")}
                ),
                "text": _context_summary(object_index[oid]),
            }
            for oid, role in context_roles
        ]

        text_parts: list[str] = []
        if source.get("title"):
            text_parts.append(f"Bron: {source['title']}")
        section_path = structure.get("section_path") or []
        if section_path:
            text_parts.append("Sectie: " + " > ".join(section_path))
        if structure.get("heading"):
            text_parts.append(f"Kop: {structure['heading']}")
        if content.get("context_text"):
            text_parts.append(f"Context: {content['context_text']}")
        for entry in context_entries:
            if entry["text"]:
                label = CONTEXT_LABELS.get(entry["relation_type"], "Gekoppelde context")
                text_parts.append(f"{label}: {entry['text']}")
        for link in literal_context:
            label = "Bronlabel" if link["role"] == "label" else "Broncontext"
            text_parts.append(f"{label}: {link['text']}")
        for entry in bound_context:
            label = ("Onderbouwt de uitspraak" if entry.get('evidence_function') == 'supported_by' else
                     "Verklaart de uitspraak" if entry.get('evidence_function') == 'explains' else
                     f"Broncontext ({entry['role']})")
            text_parts.append(f"{label}: {entry['text']}")
        if content.get("clean_text"):
            text_parts.append(content["clean_text"].strip())
        text_parts.extend(_logic_text(obj.get("logic")))
        if (served_type == "recommendation" and not confirmed_recommendation_semantics
                and (obj.get("metadata") or {}).get("human_annotation")):
            # Older annotations sometimes included the directional strength stamp
            # in their core selection. Keep the canonical source and quote intact.
            text_parts = [_TRAILING_DIRECTIONAL_STAMP.sub("", part).rstrip() for part in text_parts]
        retrieval_text = "\n".join(p for p in text_parts if p).strip()

        chunk_readiness = {
            "status": "ready",
            "basis": "semantic_not_length",
            "anchor_object_id": obj["object_id"],
            "context_object_ids": context_ids,
            "source_anchored": True,
        }
        metadata = {
            "object_id": obj["object_id"],
            "object_version": obj["object_version"],
            "document_id": obj["document_id"],
            "object_type": served_type,
            "content_hash": obj["provenance"]["content_hash"],
            "release_id": pub["release_id"],
            "release_version": pub["release_version"],
            "published_at": pub["published_at"],
            "source_title": source.get("title"),
            "source_url": source.get("source_url"),
            "source_page": source.get("source_page"),
            "source_version": source.get("version"),
            # The source's own colophon/publication date as recorded at ingest.
            # Never substituted by the release or ingest time (#1111).
            "source_publication_date": source.get("publication_date"),
            "topic": content.get("topic", []),
            "target_group": content.get("target_group", []),
            "care_setting": content.get("care_setting", []),
            "parent_object_id": obj.get("parent_object_id"),
            "context_object_ids": context_ids,
            "context_relations": context_entries,
            **({"confirmed_source_context": deepcopy(literal_context)} if literal_context else {}),
            **({"source_bound_context": deepcopy(bound_context)} if bound_context else {}),
            **({"factual_finding": finding} if finding is not None else {}),
            "applies_if_object_ids": applies_ids,
            "except_if_object_ids": except_ids,
            "confirmed_knowledge_relations": semantic_relations,
            "risk_level": (obj.get("risk") or {}).get("risk_level"),
            "confirmed_object_type": served_type,
            "proposed_object_type": obj.get("proposed_object_type"),
            **(
                {
                    "confirmed_recommendation_semantics":
                        confirmed_recommendation_semantics
                }
                if confirmed_recommendation_semantics
                else {}
            ),
            "source_locator": source_locator,
            **({"object_release": pub["object_release"]} if pub.get("object_release") else {}),
            "chunk_readiness": chunk_readiness,
        }
        # Preserve structured clinical logic separately from free-text retrieval text.
        # This is a derived read-only projection of the canonical object and allows
        # downstream consumers to verify operators/thresholds without reparsing text.
        structured_logic = obj.get("logic") or {}
        record_core = {
            "retrieval_id": f"{obj['object_id']}@{obj['object_version']}",
            "retrieval_text": retrieval_text,
            "structured_logic": structured_logic,
            "metadata": metadata,
        }
        record = dict(record_core)
        record["projection_hash"] = canonical_hash(record_core)
        records.append(record)

    records.sort(key=lambda r: r["retrieval_id"])
    return records, blocked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, required=True, help="Published JSONL export from canonical PostgreSQL")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    args = ap.parse_args()

    envelopes = read_optional_jsonl(args.input)
    records, blocked = build_projection(envelopes)
    write_jsonl(records, args.out)
    report = {
        "status": "PASS" if not blocked else "BLOCKED",
        "input_published_envelopes": len(envelopes),
        "retrieval_records": len(records),
        "chunk_ready_records": sum(
            1 for row in records if (row.get("metadata") or {}).get("chunk_readiness", {}).get("status") == "ready"
        ),
        "chunk_readiness_basis": "semantic_not_length",
        "blocked_records": len(blocked),
        "blocked": blocked,
        "embedding_status": "disabled",
        "canonical_data_mutated": False,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
