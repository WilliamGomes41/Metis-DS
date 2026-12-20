"""Present only the already authorized records from one Product API read."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from .integrity_kernel import stable_hash


def _applicability_context(md: dict[str, Any]) -> dict[str, list[str]]:
    """Expose the published target group and care setting as recorded (#1111).

    Values come only from the published projection; an absent value is an
    empty list, never an inferred group or setting.
    """
    return {
        "target_group": [str(item) for item in (md.get("target_group") or [])],
        "care_setting": [str(item) for item in (md.get("care_setting") or [])],
    }


def _corpus_revision(records: list[dict[str, Any]]) -> str:
    identity = [
        (
            str((row.get("metadata") or {}).get("object_id") or ""),
            str((row.get("metadata") or {}).get("object_version") or ""),
            str((row.get("metadata") or {}).get("release_id") or ""),
            str(row.get("projection_hash") or ""),
        )
        for row in records
    ]
    return stable_hash(identity)


def _confirmed_knowledge_relations(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Expose only D4 new-format confirmed semantic relations from projection."""

    md = record.get("metadata") or {}
    value = md.get("confirmed_knowledge_relations")
    if not isinstance(value, list):
        return []
    return [dict(row) for row in value if isinstance(row, dict)]

def _confirmed_recommendation_semantics(record: dict[str, Any]) -> dict[str, Any] | None:
    """Expose only persisted confirmed semantics carried by the projection.

    Deliberately no proposal, source-text, or legacy-strength fallback lives
    in the Product API. Absence therefore stays absence.
    """
    md = record.get("metadata") or {}
    value = md.get("confirmed_recommendation_semantics")
    return dict(value) if isinstance(value, dict) and value else None


class FindingEvidence(BaseModel):
    functions: list[Literal["scientific_evidence", "evidence_certainty", "expert_opinion"]]
    text: str
    source_locators: list[dict[str, str]]


class FactualFinding(BaseModel):
    """Reviewed finding within an explanation, without advice weight."""

    claim: str
    evidence: list[FindingEvidence]


def attach_finding(payload: dict[str, Any], md: dict[str, Any]) -> None:
    finding = md.get("factual_finding")
    if md.get("confirmed_object_type") == "explanation" and finding is not None:
        payload["factual_finding"] = finding
        payload["source"]["locator"] = md.get("source_locator")


def _bound_payload(record: dict[str, Any]) -> dict[str, Any]:
    md = record.get("metadata") or {}
    return {"knowledge_object_id": md.get("object_id"), "object_version": md.get("object_version"), "object_type": md.get("object_type") or md.get("confirmed_object_type"), "content": record.get("retrieval_text"), "advice_weight": False, "labels": ["V", "VN"]}

def _attach_advice_bounds(results: list[dict[str, Any]], records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {(row.get("metadata") or {}).get("object_id"): row for row in records}
    out: list[dict[str, Any]] = []
    for item in results:
        record = by_id.get(item.get("knowledge_object_id")) or {}
        md = record.get("metadata") or {}
        relations = _confirmed_knowledge_relations(record)
        applies_ids = [
            str(row.get("target_object_id") or "")
            for row in relations
            if row.get("relation_type") == "applies_if"
            and str(row.get("target_object_id") or "")
        ]
        except_ids = [
            str(row.get("target_object_id") or "")
            for row in relations
            if row.get("relation_type") == "except_if"
            and str(row.get("target_object_id") or "")
        ]
        item["applies_if"] = []
        item["except_if"] = []
        if item.get("object_type") != "recommendation" or not (applies_ids or except_ids):
            out.append(item)
            continue
        applies, excepts = [], []
        missing = False
        for oid in applies_ids:
            target = by_id.get(oid)
            if not target:
                missing = True
                break
            applies.append(_bound_payload(target))
        if not missing:
            for oid in except_ids:
                target = by_id.get(oid)
                if not target:
                    missing = True
                    break
                excepts.append(_bound_payload(target))
        if missing:
            continue
        item["applies_if"] = applies
        item["except_if"] = excepts
        out.append(item)
    return out

def knowledge_payload(record: dict[str, Any], object_id: str, api_version: str, synthetic: bool) -> dict[str, Any]:
    md = record.get("metadata") or {}
    payload = {"api_version": api_version, "synthetic_fixture": synthetic, "knowledge_object_id": object_id, "object_version": md.get("object_version"), "document_id": md.get("document_id"), "object_type": md.get("confirmed_object_type") or md.get("object_type"), "content": record.get("retrieval_text"), "structured_logic": record.get("structured_logic"), "source": {"title": md.get("source_title"), "url": md.get("source_url"), "page": md.get("source_page"), "version": md.get("source_version"), "publication_date": md.get("source_publication_date")}, **_applicability_context(md), "release": {"release_id": md.get("release_id"), "release_version": md.get("release_version"), "published_at": md.get("published_at")}, "content_hash": md.get("content_hash"), "projection_hash": record.get("projection_hash"), "chunk_readiness": md.get("chunk_readiness")}
    attach_finding(payload, md)
    object_release = md.get("object_release")
    if object_release:
        payload["source"].update(object_release["source"])
        payload["release"]["channel"] = object_release["channel"]
        payload["supporting_evidence_not_applicable"] = object_release["supporting_evidence_not_applicable"]
    semantics = _confirmed_recommendation_semantics(record)
    if semantics is not None:
        payload["recommendation_semantics"] = semantics
    relations = _confirmed_knowledge_relations(record)
    if relations:
        payload["knowledge_relations"] = relations
    return payload
