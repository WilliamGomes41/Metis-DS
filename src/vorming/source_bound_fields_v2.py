"""Closed source-reference evidence contract; never model-authored field prose."""
from __future__ import annotations

from copy import deepcopy
from src.vorming.semantic_replay_v1 import stable_json_hash
from src.vorming.source_bound_field_schema_v2 import (
    FIELD_DESCRIPTIONS, FIELDS, KEY, MISSING, MODE, TYPE_FIELDS, VERSION,
    _bound_error, bind_fields, evidence_schema,
)

from src.vorming.source_context_binding_v1 import (
    CONTEXT_KEY, CONTEXT_REASONS, CONTEXT_ROLES, CONTEXT_VERSION, MAX_CONTEXT_REFERENCES,
    bind_context, context_evidence_schema, context_matches_target, context_record, context_roles_for,
    resolve_context_literal, validated_context, validate_human_context,
)


def bound_values(record: object, *, text: str, proposed_type: str, context=()) -> dict:
    """Reject stale evidence on correction/type changes, without heuristic repair."""
    if isinstance(record,dict) and record.get('version')=='human-source-bound-fields-v1':
        from src.vorming.human_annotation_fields_v1 import bound_values as read_human
        return read_human(record,text=text,proposed_type=proposed_type,context=context)
    if isinstance(record, dict) and record.get("version") == "source-bound-fields-v3":
        from src.vorming.source_bound_fields_v3 import bound_values as read_v3
        return read_v3(record, text=text, proposed_type=proposed_type, context=context)
    if not isinstance(record, dict) or set(record) != {"version", "candidate_text", "proposed_type", "values", "evidence", "binding_hash"}:
        raise ValueError("source_bound_fields_invalid")
    payload = {k: v for k, v in record.items() if k != "binding_hash"}
    if record["version"] != VERSION or record["binding_hash"] != stable_json_hash(payload):
        raise ValueError("source_bound_fields_invalid")
    if record["candidate_text"] != text or record["proposed_type"] != proposed_type:
        raise ValueError("source_bound_fields_stale")
    if not isinstance(record["values"], dict) or set(record["values"]) - set(FIELDS):
        raise ValueError("source_bound_fields_invalid")
    evidence = record["evidence"]
    if not isinstance(evidence, dict) or set(evidence) != set(FIELDS):
        raise ValueError("source_bound_fields_invalid")
    for field, entry in evidence.items():
        if not isinstance(entry, dict) or set(entry) != {"span", "missing_reason"}:
            raise ValueError("source_bound_fields_invalid")
        if entry["span"] is None:
            if entry["missing_reason"] not in MISSING or field in record["values"]:
                raise ValueError("source_bound_fields_invalid")
        elif entry["missing_reason"] is not None or field not in record["values"]:
            raise ValueError("source_bound_fields_invalid")
    for field, value in record["values"].items():
        literals = value if field == "type_evidence_spans" else [value]
        if not isinstance(literals, list) or not literals or any(not isinstance(v, str) or not v or v not in text for v in literals):
            raise ValueError("source_bound_field_not_literal")
    return deepcopy(record["values"])


def apply_bound_fields(candidate: dict) -> list[str]:
    """Replace derived fields atomically; invalid evidence leaves them empty."""
    from src.vorming.source_bound_fields_v3 import FIELDS as V3_FIELDS
    for field in dict.fromkeys((*FIELDS, *V3_FIELDS)):
        candidate[field] = [] if field == "type_evidence_spans" else ""
    try:
        values = bound_values(candidate.get(KEY),
                              text=str(candidate.get("candidate_text") or ""),
                              proposed_type=str(candidate.get("proposed_type") or ""),
                              context=candidate.get("source_bound_context_entries") or [])
    except ValueError as exc:
        return [str(exc)]
    candidate.update(values)
    return []

def rebind_revision_evidence(previous: dict, revised: dict, *, fragments: list[dict]) -> None:
    """Prepare current evidence; a new selection does not inherit field meaning.

    Literal binding proves bounds/source, not applicability to changed content.
    Therefore only an unchanged selection/type may reuse validated semantics.
    Changed selections get the existing closed missing-evidence contract.
    """
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    from src.vorming.source_bound_fields_v3 import MODE as V3_MODE, FIELDS as V3_FIELDS, bind_fields as bind_v3
    from src.vorming.source_reference_primitives_v1 import LINKS_KEY, literal_identity
    from src.vorming.recommendation_semantics_v1 import PROPOSED_FIELD

    metadata = revised.setdefault('metadata', {})
    old_metadata = previous.get('metadata') or {}
    semantic = metadata.get('semantic_passage') or {}
    mode = semantic.get('formation_mode')
    unchanged = (semantic.get('spans') == (old_metadata.get('semantic_passage') or {}).get('spans')
                 and revised.get('content') == previous.get('content')
                 and revised.get('proposed_object_type') == previous.get('proposed_object_type'))
    if not unchanged:
        # Human context links and recommendation semantics are revision-bound too.
        metadata.pop(LINKS_KEY, None)
        revised.pop(PROPOSED_FIELD, None)
        for field in ('confirmed_recommendation_semantics', 'confirmed_recommendation_strength',
                      'proposed_recommendation_strength', 'confirmed_knowledge_relations', 'proposed_knowledge_relations'):
            revised.pop(field, None)
        revised['confirmed_relations'] = []
        metadata.pop('recommendation_semantics_evidence', None)
        metadata.pop('recommendation_strength_label_evidence', None)
        if metadata.get('human_annotation'):
            metadata['human_annotation'] = {key: value for key, value in metadata['human_annotation'].items()
                                            if key != 'recommendation_strength_label'}
    elif metadata.get(LINKS_KEY) and literal_identity(previous) != literal_identity(revised):
        metadata.pop(LINKS_KEY, None)
    if mode not in {MODE, V3_MODE}:
        return
    blocks = _read_source_blocks(fragments)
    selected = [{**span, 'text': blocks[span['block_id']][0]['text'][span['start']:span['end']]}
                for span in semantic['spans']]
    context = validated_context(previous, fragments, previous['source']['source_checksum'])
    fields = V3_FIELDS if mode == V3_MODE else FIELDS
    if unchanged:
        record = old_metadata.get(KEY)
        # Verify the old binding AND rebuild its exact source references before reuse.
        bound_values(record, text=previous['content']['clean_text'],
                     proposed_type=previous.get('proposed_object_type') or 'unclassified', context=context)
        evidence = record['evidence']
    else:
        evidence = {field: {'span': None, 'missing_reason': 'uncertain'} for field in fields}
        context = bind_context([{'role': role, 'span': None,
                                 'unresolved_reason': 'relation_uncertain'} for role in dict.fromkeys(row['role'] for row in context)], fragments=fragments)
    if CONTEXT_KEY in old_metadata:
        metadata[CONTEXT_KEY] = context_record(context, obj=revised)
    binding = bind_v3 if mode == V3_MODE else bind_fields
    args = {'context': context} if mode == V3_MODE else {}
    rebuilt = binding(evidence, selected=selected, candidate_text=revised['content']['clean_text'],
                      proposed_type=revised.get('proposed_object_type') or 'unclassified', **args)
    if unchanged and rebuilt != old_metadata[KEY]:
        raise ValueError('source_bound_fields_invalid')
    metadata[KEY] = rebuilt
    validated_context(revised, fragments, revised['source']['source_checksum'])


def source_bound_context_valid(obj, *, fragments=None):
    """Validate intrinsic source-bound context from the object and source fragments."""
    from src.vorming.source_reference_primitives_v1 import spans_are_exact
    raw = (obj.get('metadata') or {}).get(CONTEXT_KEY)
    if raw is None:
        return True
    if not isinstance(raw, dict):
        return False
    if raw.get('version')=='human-source-bound-context-v1':
        try:
            if fragments is not None:
                validate_human_context(obj,fragments,(obj.get('source') or {}).get('source_checksum'))
            return context_matches_target(obj)
        except (KeyError,TypeError,ValueError):
            return False
    try:
        valid = context_matches_target(obj)
        entries = raw.get('entries')
        valid = valid and all(isinstance(entry, dict)
            and set(entry) == {'role', 'span', 'unresolved_reason', 'text', 'source_mapping', 'source_refs'}
            and entry['role'] in CONTEXT_ROLES
            and entry['unresolved_reason'] in (None, *CONTEXT_REASONS)
            and isinstance(entry['text'], str)
            and isinstance(entry['source_mapping'], list)
            and isinstance(entry['source_refs'], list)
            and (spans_are_exact([entry['span']]) or
                 (entry['span'] is None and entry['unresolved_reason'] is not None))
            for entry in entries or [])
        if valid and fragments is not None:
            validated_context(obj, fragments, (obj.get('source') or {}).get('source_checksum'))
        return valid
    except (KeyError, TypeError, ValueError):
        return False
