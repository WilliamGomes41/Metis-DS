"""Build and validate persisted literal context for source-bound fields."""

from copy import deepcopy

from src.vorming.human_annotation_contract_v1 import (
    CONTEXT_VERSION as HUMAN_CONTEXT_VERSION, REFERENCE_KEY, ROLE_MAP,
)
from src.vorming.semantic_replay_v1 import stable_json_hash
from src.vorming.source_bound_field_schema_v2 import _bound_error


# Additive contract for context of new v2 proposals; legacy v2 fields stay readable.
CONTEXT_KEY = 'source_bound_context'
CONTEXT_VERSION = 'source-bound-context-v1'
CONTEXT_ROLES = ('target_group', 'timing', 'condition', 'exception', 'negation', 'scope',
                 'list_introduction', 'row_header', 'column_header', 'support')
CONTEXT_REASONS = ('context_uncertain', 'scope_not_stated', 'layout_ambiguous', 'relation_uncertain')
MAX_CONTEXT_REFERENCES = 256


def context_evidence_schema(span: dict) -> dict:
    return {'type': 'array', 'maxItems': MAX_CONTEXT_REFERENCES, 'items': {
        'type': 'object', 'additionalProperties': False,
        'properties': {'role': {'type': 'string', 'enum': list(CONTEXT_ROLES)},
                       'span': {'anyOf': [deepcopy(span), {'type': 'null'}]},
                       'unresolved_reason': {'type': ['string', 'null'], 'enum': [None, *CONTEXT_REASONS]}},
        'required': ['role', 'span', 'unresolved_reason']}}


def bind_context(raw: object, *, fragments: list[dict]) -> list[dict]:
    """Rebuild literal context; source geometry/proximity does not resolve semantics."""
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    if not isinstance(raw, list) or len(raw) > MAX_CONTEXT_REFERENCES:
        raise ValueError('source_bound_context_invalid')
    blocks = _read_source_blocks(fragments, include_headings=True)
    result = []
    for context_index, entry in enumerate(raw):
        if not isinstance(entry, dict) or set(entry) != {'role', 'span', 'unresolved_reason'}:
            raise _bound_error('source_bound_context_invalid', field='context_evidence', context_index=context_index, evidence_ref=entry)
        if entry['role'] not in CONTEXT_ROLES or entry['unresolved_reason'] not in (None, *CONTEXT_REASONS):
            raise _bound_error('source_bound_context_invalid', field='context_evidence', context_index=context_index, evidence_ref=entry)
        span = entry['span']
        text, mapping, source_refs = '', [], []
        if span is None:
            if entry['unresolved_reason'] is None:
                raise _bound_error('source_bound_context_reason_required', field='context_evidence', context_index=context_index, evidence_ref=entry)
        else:
            if not isinstance(span, dict) or set(span) != {'block_id', 'start', 'end'} or span['block_id'] not in blocks:
                raise _bound_error('source_bound_context_unknown_block', field='context_evidence', context_index=context_index, evidence_ref=entry)
            literal = resolve_context_literal(span,fragments=fragments,blocks=blocks,context_index=context_index,evidence_ref=entry)
            text,mapping,source_refs = (literal[key] for key in ('text','source_mapping','source_refs'))
        result.append({**deepcopy(entry), 'text': text, 'source_mapping': mapping, 'source_refs': source_refs})
    if len({stable_json_hash(r) for r in result}) != len(result):
        raise ValueError('source_bound_context_duplicate')
    return result


def resolve_context_literal(span, *, fragments, blocks=None, context_index=0, evidence_ref=None):
    """Resolve source geometry without assigning a context's clinical function."""
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    from src.vorming.source_layout_v1 import mapped_raw_spans
    blocks=blocks if blocks is not None else _read_source_blocks(fragments,include_headings=True)
    if not isinstance(span,dict) or set(span)!={'block_id','start','end'} or span['block_id'] not in blocks:
        raise _bound_error('source_bound_context_unknown_block',field='context_evidence',context_index=context_index,evidence_ref=evidence_ref)
    public,source=blocks[span['block_id']]
    lo,hi=span['start'],span['end']
    if type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=len(public['text']):
        raise _bound_error('source_bound_context_bounds_invalid',field='context_evidence',context_index=context_index,evidence_ref=evidence_ref)
    text=public['text'][lo:hi]
    if not text.strip():
        raise _bound_error('source_bound_context_empty',field='context_evidence',context_index=context_index,evidence_ref=evidence_ref)
    mapping=mapped_raw_spans(source,start=lo,end=hi)
    ids={r['fragment_id'] for r in mapping if r.get('kind')!='join_separator'}
    refs=[{'fragment_id':f['fragment_id'],'fragment_hash':f['fragment_hash'],'source_locator':deepcopy(f.get('source_locator'))}
          for f in fragments if f['fragment_id'] in ids]
    return {'text':text,'source_mapping':mapping,'source_refs':refs}


def context_record(entries: list[dict], *, obj: dict) -> dict:
    if (obj.get('metadata') or {}).get('semantic_passage',{}).get('selection_origin')=='human_annotation':
        return human_context_record(entries,obj=obj)
    from src.vorming.source_reference_primitives_v1 import literal_identity
    return {'version': CONTEXT_VERSION, 'target_object_id': obj['object_id'],
            'target_object_version_at_binding': obj['object_version'],
            'target_literal_hash': literal_identity(obj), 'source': deepcopy(obj['source']), 'entries': deepcopy(entries)}


def validated_context(obj: dict, fragments: list[dict], source_hash: str) -> list[dict]:
    record = (obj.get('metadata') or {}).get(CONTEXT_KEY)
    if isinstance(record,dict) and record.get('version')=='human-source-bound-context-v1':
        return validate_human_context(obj,fragments,source_hash)
    if record is None:
        return []
    if not isinstance(record, dict) or set(record) != {'version', 'target_object_id', 'target_object_version_at_binding',
                                                     'target_literal_hash', 'source', 'entries'}:
        raise ValueError('source_bound_context_invalid')
    entries = record['entries']
    if not isinstance(entries, list):
        raise ValueError('source_bound_context_invalid')
    raw = [{key: row[key] for key in ('role', 'span', 'unresolved_reason')} for row in entries]
    rebuilt = bind_context(raw, fragments=fragments)
    expected = context_record(rebuilt, obj=obj)
    # Existing context semantics allow classification-only target version changes.
    expected['target_object_version_at_binding'] = record['target_object_version_at_binding']
    if record != expected or not source_hash or record['source'].get('source_checksum') != source_hash:
        raise ValueError('source_bound_context_stale')
    return rebuilt


def context_roles_for(record):
    """Closed role reader per persisted context contract, including human input."""
    from src.vorming.human_annotation_contract_v1 import CONTEXT_VERSION as HUMAN_VERSION, ROLE_MAP
    return frozenset(ROLE_MAP.values()) if isinstance(record,dict) and record.get('version')==HUMAN_VERSION else frozenset(CONTEXT_ROLES)


def context_matches_target(obj: dict) -> bool:
    """Read-only identity check; literal source revalidation belongs to writes."""
    record = (obj.get('metadata') or {}).get(CONTEXT_KEY)
    if not isinstance(record, dict) or not isinstance(record.get('entries'), list):
        return False
    expected = context_record(record['entries'], obj=obj)
    expected['target_object_version_at_binding'] = record.get('target_object_version_at_binding')
    return bool(expected['target_object_version_at_binding']) and record == expected


def bind_human_context(ranges, *, fragments):
    """Keep role and function on each entry-specific relationship."""
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    blocks=_read_source_blocks(fragments,include_headings=True)
    result=[]
    for anchor in ranges:
        if anchor['role']=='core':
            continue
        role=ROLE_MAP.get(anchor['role'])
        if role is None:
            raise ValueError('annotation_role_invalid')
        if (anchor['role']=='evidence' and anchor['evidence_function'] not in {'supported_by','explains'}
            or anchor['role']!='evidence' and anchor['evidence_function'] is not None):
            raise ValueError('annotation_relationship_invalid')
        raw={'role':role,'span':{k:anchor[k] for k in ('block_id','start','end')},'unresolved_reason':None}
        resolved=resolve_context_literal(raw['span'],fragments=fragments,blocks=blocks)
        result.append({**raw,**resolved,'annotation_role':anchor['role'],
                       'relationship_id':anchor['relationship_id'],
                       'evidence_function':anchor['evidence_function']})
        if 'tasks' in anchor:
            result[-1]['tasks'] = list(anchor['tasks'])
    return result


def human_context_record(entries, *, obj):
    from src.vorming.source_reference_primitives_v1 import literal_identity
    return {'version':HUMAN_CONTEXT_VERSION,'target_object_id':obj['object_id'],
            'target_object_version_at_binding':obj['object_version'],
            'target_literal_hash':literal_identity(obj),'source':deepcopy(obj['source']),
            'entries':deepcopy(entries)}


def validate_human_context(obj, fragments, source_hash):
    record=(obj.get('metadata') or {}).get('source_bound_context')
    if not isinstance(record,dict) or record.get('version')!=HUMAN_CONTEXT_VERSION:
        raise ValueError('source_bound_context_invalid')
    human=(obj.get('metadata') or {}).get(REFERENCE_KEY)
    if not isinstance(human,dict):
        raise ValueError('annotation_reference_invalid')
    entries=bind_human_context(human['ranges'],fragments=fragments)
    expected=human_context_record(entries,obj=obj)
    expected['target_object_version_at_binding']=record['target_object_version_at_binding']
    if record!=expected or record['source'].get('source_checksum')!=source_hash:
        raise ValueError('source_bound_context_stale')
    return entries
