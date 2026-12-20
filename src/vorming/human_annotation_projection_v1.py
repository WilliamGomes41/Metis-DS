"""Literal human selections behind the existing deterministic candidate creator.

This module binds fields and context. It never assigns candidate identity or
candidate text. Human-origin is producer provenance, never review approval.
"""
from copy import deepcopy

from src.verified_source_facts import VerifiedSourceFacts
from src.vorming.human_annotation_fields_v1 import FIELDS, bind_fields, bound_values
from src.vorming.semantic_passage_v1 import SELECTION_ORIGIN_HUMAN as ORIGIN
from src.vorming.source_context_binding_v1 import (
    bind_human_context as bind_context, human_context_record as context_record,
    validate_human_context as validate_context,
)

from src.vorming.human_annotation_contract_v1 import (MODE,FIELDS_VERSION,CONTEXT_VERSION,
    REFERENCE_KEY,CORE_FIELDS,TYPE_CORE_FIELDS,ROLE_MAP)


def bind_candidate(candidate, decision, *, fragments):
    """Called by the creator after canonical literal/ID/mapping are determined."""
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    if [{k:a[k] for k in ('block_id','start','end')} for a in decision['annotation_ranges'] if a['role']=='core']!=decision['spans']:
        raise ValueError('annotation_core_source_mismatch')
    if type(decision['evidence_not_applicable']) is not bool:
        raise ValueError('annotation_evidence_required')
    reference=decision.get(REFERENCE_KEY)
    if not isinstance(reference,dict) or set(reference)!={'annotation_id','revision','payload_hash'}:
        raise ValueError('annotation_reference_invalid')
    from uuid import UUID
    if str(UUID(reference['annotation_id']))!=reference['annotation_id'] or type(reference['revision']) is not int or reference['revision']<1:
        raise ValueError('annotation_reference_invalid')
    if not isinstance(reference['payload_hash'],str) or len(reference['payload_hash'])!=64 or any(c not in '0123456789abcdef' for c in reference['payload_hash']):
        raise ValueError('annotation_reference_invalid')
    context=bind_context(decision['annotation_ranges'],fragments=fragments)
    blocks=_read_source_blocks(fragments)
    selected=[{**s,'text':blocks[s['block_id']][0]['text'][s['start']:s['end']]} for s in decision['spans']]
    fields=bind_fields(decision['field_evidence'],selected=selected,candidate_text=candidate['clean_text'],
                       proposed_type=decision['proposed_object_type'],context=context)
    candidate['source_bound_fields']=fields
    candidate['source_bound_context']=context
    candidate['metadata']={REFERENCE_KEY:{**deepcopy(reference),
        'ranges':deepcopy(decision['annotation_ranges']),
        'evidence_not_applicable':decision['evidence_not_applicable']}}
    candidate['semantic_passage'].update(formation_mode=MODE,annotation_ref=deepcopy(reference))
    # Only an explicitly chosen guideline question identifies the new card.
    # Older producer decisions may have proposed the same type without this choice.
    if 'question' in decision:
        if decision['question'] != 'factual_finding' or decision['proposed_object_type'] != decision['question']:
            raise ValueError('annotation_selection_invalid')
        candidate['metadata'][REFERENCE_KEY]['question'] = decision['question']
    if decision['proposed_object_type'] == 'recommendation':
        from src.vorming.semantic_passage_v1 import (
            STRENGTH_LABEL_EVIDENCE, STRENGTH_LABEL_SELECTION,
            _recommendation_semantics_from_proposal, bind_annotation_strength_label,
        )
        selected_with_sections = [{**s, 'section_path': blocks[s['block_id']][0]['section_path']} for s in selected]
        source_blocks = _read_source_blocks(fragments, include_headings=True)
        manual = decision.get(STRENGTH_LABEL_SELECTION)
        label = bind_annotation_strength_label(selected_with_sections, source_blocks, manual, fragments=fragments)
        if label:
            candidate[STRENGTH_LABEL_EVIDENCE] = label
        if manual:
            candidate['metadata'][REFERENCE_KEY][STRENGTH_LABEL_SELECTION] = deepcopy(manual)
        proposed_semantics = decision.get('recommendation_semantics')
        derived = False
        if proposed_semantics is None and manual and label:
            from src.vorming.recommendation_semantics_v1 import source_label_direction, source_literal_strength
            if direction := source_label_direction(label['text']):
                proposed_semantics = {
                    'direction': direction,
                    'direction_evidence': {key: label['direction_anchor'][key] for key in ('block_id', 'start', 'end')},
                    'strength_status': 'explicit', 'strength': source_literal_strength(label['text']),
                    'strength_evidence': {key: label['label'][key] for key in ('block_id', 'start', 'end')},
                }
                derived = True
        if proposed_semantics is not None:
            from src.vorming.semantic_passage_v1 import SemanticPassageError
            try:
                semantics, binding = _recommendation_semantics_from_proposal(
                    proposed_semantics, proposed_type=decision['proposed_object_type'],
                    selected=selected_with_sections, evidence_by_id=source_blocks)
            except SemanticPassageError:
                # A proposal derived from the bound label is only a convenience. When
                # wider source context rejects it, the label stays and review decides.
                if not derived:
                    raise
            else:
                candidate['proposed_recommendation_semantics'] = semantics
                candidate['recommendation_semantics_evidence'] = binding


def has_literal_support(obj, fragments=None):
    """Literal evidence is a relation in this claim, never a second KO/approval.

    Commands resolve the actual pinned source. Intrinsic readfacts carry only
    the existing owner's checked primitive, under its producer contract.
    """
    if isinstance(obj, VerifiedSourceFacts):
        return obj.proof.get('human_support') is True
    if not (obj.get('metadata') or {}).get(REFERENCE_KEY) or fragments is None:
        return False
    try:
        entries = validate_context(obj, fragments, (obj.get('source') or {}).get('source_checksum'))
    except (ValueError, KeyError, TypeError):
        return False
    return any(entry.get('annotation_role') == 'evidence' and entry.get('text')
               and entry.get('evidence_function') in {'supported_by', 'explains'} for entry in entries)
