"""Bind and read the explicit field evidence recorded by a human annotator."""

from copy import deepcopy

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.vorming.annotation_task_bindings import checked_tasks, validate_finding
from src.vorming.human_annotation_contract_v1 import CORE_FIELDS, FIELDS_VERSION, has_task_ranges
from src.vorming.source_bound_fields_v3 import FIELDS, bind_fields as bind_v3
from src.vorming.source_context_binding_v1 import context_matches_target


def bind_fields(raw, *, selected, candidate_text, proposed_type, context=()):
    """Preserve v3 obligations; a composite normative core names the core group.

    The researcher already designated exactly that group as the statement of
    the chosen type. This does not guess subject, predicate, action, actor,
    applicability, strength or direction from a whole paragraph.
    """
    if not isinstance(raw,dict) or set(raw)!=set(FIELDS):
        raise ValueError('source_bound_fields_invalid')
    ordinary = deepcopy(raw)
    core_fields = []
    for field, evidence in raw.items():
        if isinstance(evidence,dict) and set(evidence)=={'core'} and evidence['core'] is True:
            if field not in CORE_FIELDS:
                raise ValueError('human_field_core_not_allowed')
            core_fields.append(field)
            ordinary[field] = {'span':None,'missing_reason':'uncertain'}
    bound = bind_v3(ordinary,selected=selected,candidate_text=candidate_text,
                    proposed_type=proposed_type,context=context)
    values = bound['values']
    for field in core_fields:
        values[field] = [candidate_text] if field=='type_evidence_spans' else candidate_text
    payload = {'version':FIELDS_VERSION,'candidate_text':candidate_text,'proposed_type':proposed_type,
               'values':values,'evidence':deepcopy(raw),'context_hash':stable_hash(list(context))}
    return {**payload,'binding_hash':stable_hash(payload)}


def bound_values(record, *, text, proposed_type, context=()):
    if not isinstance(record,dict) or set(record)!={'version','candidate_text','proposed_type','values','evidence','context_hash','binding_hash'}:
        raise ValueError('source_bound_fields_invalid')
    payload = {k:v for k,v in record.items() if k!='binding_hash'}
    if record['version']!=FIELDS_VERSION or record['binding_hash']!=stable_hash(payload):
        raise ValueError('source_bound_fields_invalid')
    if record['candidate_text']!=text or record['proposed_type']!=proposed_type or record['context_hash']!=stable_hash(list(context)):
        raise ValueError('source_bound_fields_stale')
    if set(record['evidence'])!=set(FIELDS):
        raise ValueError('source_bound_fields_invalid')
    ordinary_evidence, ordinary_values = deepcopy(record['evidence']),deepcopy(record['values'])
    for field,evidence in record['evidence'].items():
        if isinstance(evidence,dict) and set(evidence)=={'core'} and evidence['core'] is True:
            expected = [text] if field=='type_evidence_spans' else text
            if field not in CORE_FIELDS or ordinary_values.pop(field,None)!=expected:
                raise ValueError('human_field_core_not_allowed')
            ordinary_evidence[field]={'span':None,'missing_reason':'uncertain'}
    from src.vorming.source_bound_fields_v3 import VERSION, bound_values as read_v3
    legacy = {**payload,'version':VERSION,'values':ordinary_values,'evidence':ordinary_evidence}
    legacy['binding_hash']=stable_hash(legacy)
    read_v3(legacy,text=text,proposed_type=proposed_type,context=context)
    return deepcopy(record['values'])


def finding_entries(obj):
    """Read an explicit finding and its bound context. Historical proposals have no question."""
    metadata = obj.get('metadata') or {}
    card = metadata.get('human_annotation')
    if not isinstance(card, dict) or card.get('question') != 'factual_finding':
        return None
    if obj.get('confirmed_object_type') not in (None, '', 'explanation'):
        return None
    return _bound_task_entries(obj, 'factual_finding')


def recommendation_task_entries(obj):
    """Only new, task-labelled recommendations have an additional review projection."""
    if obj.get('proposed_object_type') != 'recommendation':
        return None
    card = (obj.get('metadata') or {}).get('human_annotation')
    if not has_task_ranges(card):
        return None
    return _bound_task_entries(obj, 'recommendation')


def _bound_task_entries(obj, kind):
    metadata = obj['metadata']
    card = metadata['human_annotation']
    try:
        passage = metadata['semantic_passage']
        core = [{k: anchor[k] for k in ('block_id', 'start', 'end')}
                for anchor in card['ranges'] if anchor['role'] == 'core']
        if (not core or core != passage['spans'] or obj.get('proposed_object_type') != kind
                or passage['selection_origin'] != 'human_annotation'
                or passage['annotation_ref'] != {k: card[k] for k in ('annotation_id', 'revision', 'payload_hash')}
                or not context_matches_target(obj)):
            raise ValueError('annotation_reference_invalid')
        entries = metadata['source_bound_context']['entries']
        fields = metadata['source_bound_fields']
        bound_values(fields, text=obj['content']['clean_text'], proposed_type=kind, context=entries)
        anchors = [a for a in card['ranges'] if a['role'] != 'core']
        witnessed = []
        for anchor, entry in zip(anchors, entries, strict=True):
            if (entry['annotation_role'] != anchor['role']
                    or entry['span'] != {k: anchor[k] for k in ('block_id', 'start', 'end')}
                    or entry['relationship_id'] != anchor['relationship_id']
                    or entry['evidence_function'] != anchor['evidence_function']
                    or entry.get('tasks') != anchor.get('tasks')):
                raise ValueError('source_bound_context_stale')
            if 'tasks' in anchor:
                checked_tasks(anchor, kind, 'ready')
            witnessed.append({**anchor, 'quote': entry['text']})
        if kind == 'factual_finding':
            validate_finding({'field_evidence': fields['evidence'], 'ranges': witnessed})
        return entries
    except (ConsoleError, KeyError, TypeError, AttributeError) as error:
        raise ValueError('annotation_finding_invalid' if kind == 'factual_finding' else 'annotation_task_incompatible') from error
