"""Outbound evidence contracts, applied equally to current and historical rows."""
from src.output_fields import fields, project
from src.review.knowledge_object_state_v1 import FINAL_VALIDATION_STATUSES, RETIRED_VALIDATION_STATUSES


def _scalar_or_record(shape):
    return lambda value: project(value, shape if isinstance(value, dict) else None)


# Source locators document where evidence came from. Storage locators are not evidence.
LOCATOR = fields("locator_type locator_value page source_page paragraph line start end heading fragment_id",
                 section_path=[None], bbox=[None])
_FRAGMENT = fields("raw_object_id fragment_id page source_page start end raw_start raw_end raw_content_hash coordinate_status",
                   source_locator=LOCATOR, bbox=[None])
_BASIS = fields("contract revision primary", assignments=[fields("reviewer_id participation status")])
_POLICY = fields("minimum_required", review_basis=_BASIS, **_BASIS)
DOCUMENT = fields(
    "snapshot_id document_id source_id title version date family class sha256 acquired_at state "
    "publication_eligibility processing_blocker replaces_snapshot_id",
    review_policy=_POLICY, source_declaration=fields("status declared_by declared_at"))

# Source-context review and source-bound passage evidence.
_LINK = fields("version command_id source_object_id source_object_version source_literal_hash target_literal_hash "
               "target_object_version_at_confirmation target_object_id text source_sha256 role reason reviewer_id "
               "reviewed_at", source_fragments=[_FRAGMENT])
_SPAN = fields("source_span_id block_id start end text")
_METADATA = fields(
    "title heading page source_page object_type document_id source_id",
    section_path=[None], source_locator=LOCATOR, confirmed_source_context=[_LINK],
    source_role_review=fields("version role command_id reviewer_id reviewer reviewed_at reason literal_hash source_sha256 group"),
    passage_register=fields("version status source", reason_codes=[None]),
    semantic_passage=fields("version kind text", spans=[_SPAN]),
    review_policy=_POLICY)
_RELATION = fields("type relation relation_type target_id target_object_id source_object_id object_id "
                   "object_version reason status label target_object_version confirmed")
# D3.1 recommendation_semantics_v1. Keep this explicit so future fields require review.
_SEMANTICS = fields("version direction strength strength_status direction_evidence_span "
                    "strength_evidence_span source_label normalization_scheme")
PASSAGE = fields(
    "object_id object_version object_type proposed_object_type confirmed_object_type canonical_hash",
    content=fields("clean_text raw_text text title heading summary context_text",
                   target_group=[None], care_setting=[None], topic=[None]),
    structure=fields("parent_id order level heading sequence", section_path=[None]),
    provenance=fields("canonical_object_hash source_checksum source_hash transformation_mode created_by "
                      "source_extract_hash semantic_spec_version semantic_spec_hash transform_version content_hash "
                      "proposal_id previous_object_version revision_reason revision_patch_hash",
                      source_fragments=[_FRAGMENT]),
    metadata=_METADATA, relations=[_RELATION], confirmed_relations=[_RELATION],
    governance=fields("validation_status publication_status validated_by validation_date review_snapshot_hash "
                      "review_track release_owner release_date superseded_by",
                      review_policy=_POLICY, second_review=fields("required status reviewer review_date snapshot_hash")),
    proposed_recommendation_semantics=_SEMANTICS, confirmed_recommendation_semantics=_SEMANTICS)

# review_ledger.append_event, including the deletion fallback and review_audit_evidence.
EVENT = fields(
    "event_type object_id object_version actor occurred_at previous_event_hash event_hash",
    details=fields("snapshot_id source_hash source_sha256 review_snapshot_hash current_passage decision "
                   "suitability original_suitability final_disposition prior_passage_status comment "
                   "proposed_correction reason revision release_id release_version command_id action "
                   "reviewer_id participation status",
                   source_locator=_scalar_or_record(LOCATOR), reason_codes=[None]))
REMOTE = fields("status size_bytes")
REGISTRY = fields("object_id release_id release_version published_at")
STATE = fields("state publication_eligibility processing_blocker",
               published=_scalar_or_record(fields("release_id release_version published_at status")))
GRAPH = fields("contract source_sha256", entrypoints=[None], unresolved=[None],
               nodes=[fields("object_id object_version mode", evidence_ids=[None])],
               edges=[fields("id from to kind label", evidence_ids=[None])])
REVIEWS = [fields("reviewer_id target at reason")]
_EVIDENCE = fields("kind text page bundle_id bundle_role bundle_index", locator=LOCATOR,
                   bbox=[None], segments=[[[None]]], curves=[[[None]]])


def graph_evidence(inventory, graph):
    """Dynamic keys are fragment IDs referenced by the returned decision graph."""
    if not isinstance(inventory, dict):
        return None
    ids = {key for group in ('nodes', 'edges') for row in (graph or {}).get(group) or []
           for key in (row or {}).get('evidence_ids') or [] if isinstance(key, str)}
    return project(inventory, fields("source_sha256", items=dict.fromkeys(ids, _EVIDENCE)))


_KNOWN_STATUSES = FINAL_VALIDATION_STATUSES | RETIRED_VALIDATION_STATUSES | {
    "draft", "machine_processed", "needs_review", "pending",
}


def validation_status(row):
    status = (row.get("governance") or {}).get("validation_status")
    if isinstance(status, str) and status in _KNOWN_STATUSES:
        return status
    return "unknown" if status else "not_recorded"


def evidence_row(table, row, columns):
    """Reuse the exporter's schema. Source locators need their own nested boundary."""
    projected = {k: row[k] for k in ('snapshot_id', 'objects_revision', *columns) if k in row}
    if table in ('lineage', 'source_views'):
        key = 'locator' if table == 'lineage' else 'source_locator'
        if key in projected:
            projected[key] = project(projected[key], LOCATOR)
    return projected
