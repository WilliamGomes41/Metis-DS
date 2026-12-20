"""Human producer projection into the existing single candidate creator."""
from collections import defaultdict
from copy import deepcopy

from src.vorming.document_spec_v1 import document_spec
from src.vorming.human_annotation_contract_v1 import AnnotationBuildBlocked
from src.vorming.human_annotation_preview_v1 import inspect_document
from src.vorming.human_annotation_contract_v1 import MODE
from src.vorming.human_annotation_preview_v1 import usable_annotation_semantics
from src.vorming.knowledge_materialisation_v1 import materialise_knowledge_candidates, resolve_source_selection
from src.vorming.semantic_passage_v1 import SELECTION_ORIGIN_HUMAN, _reconstructed_blocks, _coverage_remainders


def build_objects(seal, entries, *, fragments):
    if seal.get('context', {}).get('class') == 'beslisboom':
        from src.vorming.human_annotation_decision_tree_v1 import ROUTE, build_graph
        if seal.get('route') != ROUTE:
            raise ValueError('decision_annotation_contract_unsupported')
        return build_graph(seal, entries, fragments)[0]
    from src.vorming.prepared_source_views_v1 import freeze_extraction
    fragments = freeze_extraction(fragments)
    from src.vorming.source_accountability_v1 import VERSION, CONTAINERS_VERSION
    # Missing policy is the immutable HA-2 producer contract. Never reinterpret
    # existing seals while new seals opt into the existing T10 source policy.
    source_version = seal.get('source_accountability_version', VERSION)
    if source_version not in {VERSION, CONTAINERS_VERSION}:
        raise ValueError('annotation_source_policy_invalid')
    from src.vorming import confirmed_document_structure_v1 as structure
    from src.vorming.semantic_passage_v1 import semantic_source_blocks
    definition = seal.get(structure.KEY)
    if definition is not None:
        if any(definition.get(key) != seal[key] for key in ("working_revision_id", "extraction_hash")):
            raise ValueError("annotation_structure_stale")
        blocks = semantic_source_blocks(fragments)
        structure.validated(definition['entries'], blocks)
    from src.vorming import annotation_document_check_v1 as document_check
    check_input = seal.get(document_check.KEY)
    if check_input is not None:
        if check_input.get('version') != 1:
            raise ValueError('annotation_document_check_invalid')
        findings = document_check.findings(check_input, definition, entries, fragments)
        if findings:
            raise AnnotationBuildBlocked('annotation_document_check_invalid', findings)
    confirmed_headings = structure.anchors(definition)
    inspection = inspect_document(entries, fragments=fragments, confirmed_headings=confirmed_headings,
                                  allow_unselected=check_input is not None)
    if inspection['findings']:
        raise AnnotationBuildBlocked('annotation_document_incomplete', inspection['findings'])
    decisions, occupied, context_spans = [], defaultdict(list), []
    for entry in entries:
        payload = entry['payload']
        if payload['status'] == 'withdrawn' or payload.get('disposition') is not None:
            continue
        core = [{key: anchor[key] for key in ('block_id', 'start', 'end')}
                for anchor in payload['ranges'] if anchor['role'] == 'core']
        label = inspection['strength_labels'].get(entry['annotation_id'])
        if label:
            context_spans.append({key: label['label'][key] for key in ('block_id', 'start', 'end')})
        decisions.append({'decision_kind': 'semantic_selection', 'selection_origin': SELECTION_ORIGIN_HUMAN,
            'spans': core, 'source_text': resolve_source_selection(core, fragments=fragments)['source_text'],
            'emit_proposed_type': True, 'proposed_object_type': payload['object_type'],
            'field_evidence': deepcopy(payload['field_evidence']),
            'annotation_ranges': deepcopy(payload['ranges']),
            'recommendation_strength_label': deepcopy(payload.get('recommendation_strength_label')),
            'evidence_not_applicable': payload['evidence_not_applicable'],
            # #1067: only a proposal that binds to the source is built; otherwise the reviewer chooses.
            'recommendation_semantics': deepcopy(payload.get('recommendation_semantics'))
                if usable_annotation_semantics(payload, fragments=fragments) is not None else None,
            'human_annotation': {key: entry[key] for key in ('annotation_id', 'revision', 'payload_hash')}})
        if payload['object_type'] == 'factual_finding':
            if seal['context']['class'] != 'richtlijn':
                raise ValueError('annotation_selection_invalid')
            decisions[-1]['question'] = 'factual_finding'
        for anchor in payload['ranges']:
            if anchor['role'] == 'core':
                occupied[anchor['block_id']].append((anchor['start'], anchor['end']))
            else:
                context_spans.append({key: anchor[key] for key in ('block_id', 'start', 'end')})
    if check_input is not None and not decisions:
        raise ValueError('annotation_knowledge_required')
    context = seal['context']
    units = materialise_knowledge_candidates(decisions, document_id=context['document_id'], fragments=fragments)
    # These are retained source records under the existing accountability owner,
    # never KnowledgeCandidates or an automatic source-role confirmation.
    units.extend(unit for _, unit in _coverage_remainders(
        [row for row in _reconstructed_blocks(fragments) if row[0]['block_id'] not in confirmed_headings],
        document_id=context['document_id'], selected_ranges_by_block=occupied,
        assessments=inspection['source_assessments'], context_spans=context_spans,
        source_version=source_version, retain_unselected=check_input is None))
    from src.vorming.semantic_transform_generic_v1 import canonical_source_manifest, transform_generic
    from src.vorming.admission_gate_v1 import apply_admission_gate
    from src.vorming.passage_register_v1 import apply_passage_register
    spec = document_spec(document_id=context['document_id'], title=context['title'], family=context['family'],
                         class_=context['class'], content_kind=context['content_kind'], units=units)
    objects = transform_generic(spec, canonical_source_manifest(context), fragments)
    objects = apply_admission_gate(objects, klasse=context['class'], fragments=fragments,
                                   document_version=context['version'], source_hash=context['sha256'])
    objects = apply_passage_register(objects)
    if context.get('review_policy'):
        from src.review.review_policy_v1 import project_policy
        project_policy(objects, context['review_policy'])
    if definition is not None:
        structure.project(objects, definition, blocks)
    return objects
