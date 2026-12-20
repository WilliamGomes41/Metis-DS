"""Closed human input/projection vocabulary; no storage or candidate creator."""
import json
from uuid import UUID

import regex

from src.console_error import ConsoleError

MODE = 'human-annotation-v1'
FIELDS_VERSION = 'human-source-bound-fields-v1'
CONTEXT_BINDING_FIELDS = {'population':'target_group_span', 'condition':'condition_span',
                        'actor':'actor_span', 'scope':'scope_span'}
CONTEXT_VERSION = 'human-source-bound-context-v1'
REFERENCE_KEY = 'human_annotation'
CORE_FIELDS = frozenset({'type_evidence_spans','recommendation_evidence_span','factual_claim_span',
                         'support_span','condition_span','exception_span'})
TYPE_CORE_FIELDS={'recommendation':'recommendation_evidence_span','factual_finding':'factual_claim_span',
                  'explanation':'support_span','condition':'condition_span','exception':'exception_span'}
ROLE_MAP = {'population':'target_group','context':'context','condition':'condition',
            'exception':'exception','explanation':'support','evidence':'support',
            'actor':'scope','scope':'scope','timing':'timing','list_introduction':'list_introduction',
            'row_header':'row_header','column_header':'column_header'}



def selection_block_ids(selection):
    """Text needed for an annotation, including evidence outside its main ranges."""
    if not isinstance(selection, dict):
        return set()
    anchors = [selection.get('pending_range'), selection.get('recommendation_strength_label')]
    for name in ('ranges', 'declined_context'):
        if isinstance(selection.get(name), list):
            anchors.extend(selection[name])
    fields = selection.get('field_evidence')
    if isinstance(fields, dict):
        anchors.extend(item.get('span') for item in fields.values() if isinstance(item, dict))
    semantics = selection.get('recommendation_semantics')
    if isinstance(semantics, dict):
        for name in ('direction_evidence', 'strength_evidence'):
            item = semantics.get(name)
            if isinstance(item, dict):
                anchors.append(item.get('span', item))
    return {item['block_id'] for item in anchors
            if isinstance(item, dict) and isinstance(item.get('block_id'), str)}


NORMALIZATION = 'metis-visible-prose-codepoints-v1'
ROLES = ('core',*ROLE_MAP)
DOCUMENT_ROLES = ('population', 'scope', 'exception')
EVIDENCE_FUNCTIONS = ('supported_by', 'explains')
STATUSES = ('draft', 'ready', 'uncertain', 'withdrawn')


def has_task_ranges(card):
    """Identify labelled annotations without assigning roles to historical selections."""
    return isinstance(card, dict) and any(
        isinstance(a, dict) and 'tasks' in a for a in card.get('ranges') or [])


def card_tasks(object_type):
    """Guideline task IDs stay distinct even when they feed the same card row."""
    if object_type == 'definition':
        return {'K11': {'role': 'condition', 'label': 'Afbakening'}}
    if object_type == 'factual_finding':
        shared = card_tasks('recommendation')
        return {
            **{code: shared[code] for code in ('K01', 'K02', 'K03', 'K04', 'K05', 'K06', 'K10')},
            'K12': {'role': 'evidence', 'label': 'Bewijskracht', 'evidence_function': 'supported_by'},
            'K13': {'role': 'evidence', 'label': 'Deskundigenoordeel', 'evidence_function': 'supported_by'},
        }
    if object_type != 'recommendation':
        return {}
    return {
        'K01': {'role': 'population', 'label': 'Voor wie'},
        'K02': {'role': 'scope', 'label': 'Setting'},
        'K03': {'role': 'scope', 'label': 'Situatie'},
        'K04': {'role': 'condition', 'label': 'Voorwaarde'},
        'K05': {'role': 'exception', 'label': 'Uitzondering'},
        'K06': {'role': 'context', 'label': 'Klinische criteria'},
        'K07': {'role': 'strength_label', 'label': 'Sterktelabel'},
        'K08': {'role': 'evidence', 'label': 'Rationale', 'evidence_function': 'explains'},
        'K09': {'role': 'evidence', 'label': 'Overwegingen', 'evidence_function': 'explains'},
        'K10': {'role': 'evidence', 'label': 'Wetenschappelijke onderbouwing', 'evidence_function': 'supported_by'},
    }


def fail(code):
    raise ConsoleError(code)


def document_decisions(links, selected):
    """A decision identifies one exact field version and role on this card.

    Only accepted anchors may be present in the ordinary build input. The
    version owner checks provenance under the same lock as the card write.
    """
    if not isinstance(links, list) or len(links) > len(DOCUMENT_ROLES) * 256:
        fail('annotation_selection_invalid')
    seen = set()
    for link in links:
        if (not isinstance(link, dict)
                or set(link) != {'role', 'revision', 'block_id', 'start', 'end', 'accepted'}
                or link['role'] not in DOCUMENT_ROLES or type(link['accepted']) is not bool
                or type(link['revision']) is not int or not 1 <= link['revision'] < 2**63
                or not isinstance(link['block_id'], str) or not link['block_id'] or '\x00' in link['block_id']
                or type(link['start']) is not int or type(link['end']) is not int
                or not 0 <= link['start'] < link['end'] < 2**63):
            fail('annotation_selection_invalid')
        anchor = (link['block_id'], link['start'], link['end'], link['role'])
        if anchor in seen or link['accepted'] != (anchor in selected):
            fail('annotation_selection_invalid')
        seen.add(anchor)
    return [dict(link) for link in links]


def card_reference(value, *, with_index=False):
    keys = {'annotation_id', 'revision'}
    if with_index:
        keys.add('index')
    if (not isinstance(value, dict) or set(value) != keys
            or not isinstance(value['annotation_id'], str) or len(value['annotation_id']) != 36
            or type(value['revision']) is not int or not 1 <= value['revision'] < 2**63
            or with_index and (type(value['index']) is not int or not 0 <= value['index'] < 256)):
        fail('annotation_relationship_invalid')
    try:
        if str(UUID(value['annotation_id'])) != value['annotation_id']:
            fail('annotation_relationship_invalid')
    except ValueError:
        fail('annotation_relationship_invalid')
    return dict(value)


def shareable(payload, anchor):
    return payload['status'] != 'withdrawn' and valid_shared_range(payload, anchor)


def valid_shared_range(payload, anchor):
    """Withdrawal preserves existing references but ends active sharing."""
    if (payload.get('disposition') is not None or historical_finding(payload)
            or anchor['role'] == 'core'
            or not any(a['role'] == 'core' for a in payload['ranges'])):
        return False
    if any(all(link[k] == anchor[k] for k in ('role', 'block_id', 'start', 'end'))
           for link in payload.get('document_links', [])):
        return False
    tasks = card_tasks(payload.get('object_type'))
    return (any(task['role'] == anchor['role'] for task in tasks.values())
            and all(code in tasks for code in anchor.get('tasks', [])))


def relationship_id(annotation_id, anchor):
    return 'link-v1:'+json.dumps([annotation_id,anchor['role'],anchor['block_id'],anchor['start'],anchor['end']],ensure_ascii=False,separators=(',',':'))


def _relationship_history(previous, payload, annotation_id):
    if (previous and previous.get('field_evidence') is not None
            and payload['status']!='withdrawn' and payload.get('disposition') is None
            and 'field_evidence' not in payload):
        fail('annotation_client_contract_stale')
    def identity(anchor):
        return anchor.get('relationship_id') or relationship_id(annotation_id,anchor)
    ranges=[a for a in payload['ranges'] if a['role']!='core']
    if payload.get('selection_version'):
        for anchor in ranges:
            anchor.setdefault('relationship_id',identity(anchor))
    bound={identity(a):a for a in ranges}
    if len(bound)!=len(ranges):
        fail('annotation_relationship_duplicate')
    if previous and payload['status'] != 'withdrawn':
        # A client that predates task labels can remove an entire relationship,
        # but must not silently erase the functions of a relationship it keeps.
        for old in previous['ranges']:
            if old.get('tasks') and (retained := bound.get(identity(old))) and 'tasks' not in retained:
                fail('annotation_client_contract_stale')
    identities=list(bound.items())
    pending=payload.get('pending_range')
    if pending and 'relationship_id' in pending:
        identities.append((pending['relationship_id'],pending))
    for key,link in identities:
        _validate_relationship_id(key, link['role'], annotation_id)


def _validate_relationship_id(key, role, annotation_id):
    try:
        parts=json.loads(key.removeprefix('link-v1:'))
        if (not key.startswith('link-v1:') or not isinstance(parts,list) or len(parts)!=5
                or parts[0]!=annotation_id or parts[1]!=role or not isinstance(parts[2],str)
                or type(parts[3]) is not int or type(parts[4]) is not int or not 0<=parts[3]<parts[4]):
            fail('annotation_relationship_invalid')
        if key!='link-v1:'+json.dumps(parts,ensure_ascii=False,separators=(',',':')):
            fail('annotation_relationship_invalid')
    except (ValueError,TypeError):
        fail('annotation_relationship_invalid')


HISTORICAL_NEUTRAL = 'annotation_historical_format'
HISTORICAL_DECISION = 'annotation_historical_read_only'


def historical_finding(payload):
    """A neutral pre-042 head can be superseded by an ordinary current save."""
    anchors = [*payload['ranges'], *([payload['pending_range']] if payload.get('pending_range') else [])]
    if ('required_links' in payload and payload['required_links'] != []
            or any(a.get('required_for_meaning', False) is not False for a in anchors)):
        return HISTORICAL_DECISION
    if 'required_links' in payload or any('required_for_meaning' in a for a in anchors):
        return HISTORICAL_NEUTRAL
    return None


def _validate_historical_links(payload, annotation_id, blocks):
    links = payload['required_links']
    if (payload.get('selection_version') != 'human-annotation-input-v2'
            or not isinstance(links, list) or len(links) > 256):
        fail('annotation_integrity_failed')
    bound = {a.get('relationship_id') or relationship_id(annotation_id, a): a
             for a in payload['ranges'] if a['role'] != 'core'}
    seen = set()
    for link in links:
        if not isinstance(link, dict) or set(link) != {
                'relationship_id', 'role', 'evidence_function', 'required_for_meaning', 'withdrawal_reason'}:
            fail('annotation_integrity_failed')
        key, role, essential = link['relationship_id'], link['role'], link['required_for_meaning']
        if (not isinstance(key, str) or len(key) > 1024 or role not in ROLES[1:] or type(essential) is not bool
                or (role == 'evidence' and link['evidence_function'] not in EVIDENCE_FUNCTIONS)
                or (role != 'evidence' and link['evidence_function'] is not None)):
            fail('annotation_integrity_failed')
        _validate_relationship_id(key, role, annotation_id)
        _, _, block_id, start, end = json.loads(key.removeprefix('link-v1:'))
        block = blocks.get(block_id)
        if block is None:
            fail('annotation_representation_stale')
        if end > len(block['text']):
            fail('annotation_anchor_invalid')
        boundaries = {0, *(match.end() for match in regex.finditer(r'\X', block['text']))}
        if start not in boundaries or end not in boundaries:
            fail('annotation_grapheme_boundary_invalid')
        if key in seen or (key in bound and (essential or bound[key].get('required_for_meaning'))):
            fail('annotation_relationship_duplicate')
        seen.add(key)
        reason = link['withdrawal_reason']
        if essential:
            if reason is not None or payload['status'] == 'ready':
                fail('annotation_integrity_failed')
        elif not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
            fail('annotation_integrity_failed')


SOURCE_PREPARATION_MODE = 'human-annotation-source-v1'


class AnnotationBuildBlocked(ValueError):
    """Preserve the proven target when an input inspection refuses a build."""

    def __init__(self, code, findings):
        super().__init__(code)
        self.code = code
        self.findings = tuple(findings)
