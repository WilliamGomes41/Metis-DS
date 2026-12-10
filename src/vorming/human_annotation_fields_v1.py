"""Bind and read the explicit field evidence recorded by a human annotator."""

from copy import deepcopy

from src.integrity_kernel import stable_hash
from src.vorming.human_annotation_contract_v1 import CORE_FIELDS, FIELDS_VERSION
from src.vorming.source_bound_fields_v3 import FIELDS, bind_fields as bind_v3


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
