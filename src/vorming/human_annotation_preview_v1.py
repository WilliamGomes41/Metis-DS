"""Inspect immutable human input before sealing; never create candidates.

Findings name the original annotation or exact unaccounted source range. This
is an input check, not Admission, source-role confirmation or review approval.
The build still has to validate the sole materialiser's actual output.
"""
import hashlib
from copy import deepcopy

import regex

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES
from src.vorming import annotation_definition_v1 as definition
from src.vorming.human_annotation_context_proposal_v1 import proposals
from src.vorming.admission_gate_v1 import literal_field_codes
from src.vorming.annotation_task_bindings import check_application, checked_tasks, missing_leading_condition, validate_finding
from src.vorming.human_annotation_contract_v1 import (
    CORE_FIELDS, EVIDENCE_FUNCTIONS, ROLES as ANNOTATION_ROLES, STATUSES,
    _relationship_history, _validate_historical_links, card_reference, document_decisions, fail, historical_finding,
)
from src.vorming.human_annotation_projection_v1 import bind_context, bind_fields
from src.vorming.knowledge_materialisation_v1 import resolve_source_selection
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from src.vorming.source_accountability_v1 import ROLES, uncovered_ranges, validate_assessments
from src.vorming.source_bound_fields_v3 import TYPE_FIELDS, VIA_RELATION

# Characters is_source_strength_label accepts around a standalone label.
_LABEL_PUNCTUATION = frozenset(' \t\r\n.!?:;,')


def _validate(selection, blocks):
    if not isinstance(selection, dict) or set(selection) - {
            'status','object_type','ranges','evidence_not_applicable','pending_range','field_evidence',
            'recommendation_semantics','selection_version','disposition','declined_context',
            'recommendation_strength_label','document_links'}:
        fail('annotation_selection_invalid')
    status, kind = selection.get('status'), selection.get('object_type')
    disposition=selection.get('disposition')
    if disposition is not None:
        from src.vorming.source_accountability_v1 import ROLES as SOURCE_ROLES
        if not isinstance(disposition,dict) or set(disposition)!={'role','reason'} or kind is not None:
            fail('annotation_source_disposition_invalid')
        if any(disposition[key] is not None and not isinstance(disposition[key],str) for key in ('role','reason')):
            fail('annotation_source_disposition_invalid')
        if (disposition['role'] is not None and disposition['role'] not in SOURCE_ROLES
                or disposition['reason'] is not None and disposition['reason'] not in SOURCE_ROLES.get(disposition['role'],())):
            fail('annotation_source_disposition_invalid')
        if 'field_evidence' in selection or selection.get('recommendation_semantics') is not None or selection.get('evidence_not_applicable'):
            fail('annotation_source_disposition_invalid')
    if status not in STATUSES or (kind not in (None, 'factual_finding') and (kind == 'heading' or kind not in tuple(CLOSED_OBJECT_TYPES))):
        fail('annotation_selection_invalid')
    ranges = selection.get('ranges', [])
    if not isinstance(ranges, list) or len(ranges)>256:
        fail('annotation_selection_invalid')
    if type(selection.get('evidence_not_applicable', False)) is not bool:
        fail('annotation_selection_invalid')
    result, seen = [], set()
    for anchor in ranges:
        if not isinstance(anchor, dict) or set(anchor) - {
                'block_id','start','end','quote','role','evidence_function','relationship_id','tasks','shared'}:
            fail('annotation_anchor_invalid')
        if not isinstance(anchor.get('block_id'),str):
            fail('annotation_anchor_invalid')
        block = blocks.get(anchor['block_id'])
        start, end, role = anchor.get('start'), anchor.get('end'), anchor.get('role')
        if block is None or type(start) is not int or type(end) is not int or not 0<=start<end<=len(block['text']):
            fail('annotation_anchor_invalid')
        boundaries = {0, *(match.end() for match in regex.finditer(r'\X', block['text']))}
        if start not in boundaries or end not in boundaries:
            fail('annotation_grapheme_boundary_invalid')
        exact = block['text'][start:end]
        if anchor.get('quote') != exact:
            fail('annotation_anchor_mismatch')
        if role not in ANNOTATION_ROLES:
            fail('annotation_role_invalid')
        function = anchor.get('evidence_function')
        if (role == 'evidence' and function not in EVIDENCE_FUNCTIONS) or (role != 'evidence' and function is not None):
            fail('annotation_evidence_function_required')
        key = (block['block_id'],start,end,role)
        if key in seen:
            fail('annotation_range_duplicate')
        seen.add(key)
        result.append({'block_id':block['block_id'],'start':start,'end':end,'role':role,'evidence_function':function,
            'quote_sha256':hashlib.sha256(exact.encode('utf-8')).hexdigest()})
        if 'tasks' in anchor:
            result[-1]['tasks'] = checked_tasks(anchor, kind, status)
        if 'shared' in anchor:
            if role == 'core' or 'relationship_id' not in anchor:
                fail('annotation_relationship_invalid')
            result[-1]['shared'] = card_reference(anchor['shared'], with_index=True)
        if 'relationship_id' in anchor:
            if role=='core' or not isinstance(anchor['relationship_id'],str) or len(anchor['relationship_id'])>1024:
                fail('annotation_relationship_invalid')
            result[-1]['relationship_id']=anchor['relationship_id']
    if status == 'ready':
        if selection.get('pending_range') is not None:
            fail('annotation_pending_range')
        if (kind is None and disposition is None) or not any(a['role']=='core' for a in result):
            fail('annotation_core_required')
        if kind == 'factual_finding':
            validate_finding(selection)
        if any('tasks' in a for a in result):
            check_application(ranges)
        evidence = any(a['role']=='evidence' for a in result)
        # #1060: the worker links evidence when the source has it. Whether a claim
        # without linked evidence needs none is the reviewer's decision, which the
        # review transition already demands. Only the contradiction stays refused.
        if disposition is None and evidence and selection.get('evidence_not_applicable',False):
            fail('annotation_evidence_required')
        if disposition is not None and (disposition['role'] not in {'metadata','structure'} or not disposition['reason']
                or any(a['role']!='core' for a in result)):
            fail('annotation_source_disposition_unresolved')
    pending = selection.get('pending_range')
    if isinstance(pending, dict) and "shared" in pending:
        fail("annotation_relationship_invalid")
    if pending is not None:
        if isinstance(pending, dict) and 'tasks' in pending:
            fail('annotation_task_incompatible')
        pending = _validate({'status':'draft','ranges':[pending]},blocks)['ranges'][0]
    payload={'status':status,'object_type':kind,'ranges':result,'pending_range':pending,
             'evidence_not_applicable':selection.get('evidence_not_applicable',False)}
    if any(a['role'] in ANNOTATION_ROLES[7:] or 'relationship_id' in a or 'tasks' in a for a in [*result,*([pending] if pending else [])]):
        payload['selection_version']='human-annotation-input-v2'
    if disposition is not None:
        payload.update(disposition=dict(disposition),selection_version='human-annotation-input-v2')
    if 'document_links' in selection:
        links = document_decisions(selection['document_links'], seen)
        if links and disposition is not None:
            fail('annotation_source_disposition_invalid')
        if links:
            payload.update(document_links=links, selection_version='human-annotation-input-v2')
    if 'field_evidence' in selection:
        from src.vorming.source_bound_fields_v3 import FIELDS
        from src.vorming.source_bound_fields_v3 import MISSING,TARGET_FIELDS,VIA_RELATION
        raw=selection['field_evidence']
        if not isinstance(raw,dict) or set(raw)!=set(FIELDS):
            fail('source_bound_fields_invalid')
        fields={}
        for field,evidence in raw.items():
            if isinstance(evidence,dict) and set(evidence)=={'core'} and evidence['core'] is True:
                if field not in CORE_FIELDS:
                    fail('human_field_core_not_allowed')
                fields[field]={'core':True}
            elif isinstance(evidence,dict) and set(evidence)<={'span','missing_reason','quote'} and set(evidence)>={'span','missing_reason'}:
                if evidence['span'] is None:
                    if evidence['missing_reason'] not in MISSING and not (field in TARGET_FIELDS and evidence['missing_reason']==VIA_RELATION):
                        fail('source_bound_missing_reason_required')
                    fields[field]={'span':None,'missing_reason':evidence['missing_reason']}
                else:
                    if evidence['missing_reason'] is not None:
                        fail('source_bound_field_invalid')
                    fields[field]={'span':_field_span(evidence['span'],evidence.get('quote'),blocks),'missing_reason':None}
            else:
                fail('source_bound_field_invalid')
        payload['selection_version']='human-annotation-input-v2'
        payload['field_evidence']=fields
    if 'recommendation_semantics' in selection:
        raw=selection['recommendation_semantics']
        if raw is not None:
            if not isinstance(raw,dict) or set(raw)!={'direction','direction_evidence','strength_status','strength','strength_evidence'}:
                fail('recommendation_semantics_invalid')
            if (kind not in {None,'recommendation'} or raw['direction'] not in (None,'for','against')
                    or raw['strength_status'] not in (None,'explicit','not_stated','unmapped')
                    or raw['strength'] not in (None,'strong','weak')):
                fail('recommendation_semantics_invalid')
            raw=dict(raw)
            for field in ('direction_evidence','strength_evidence'):
                if raw[field] is not None:
                    witness=raw[field]
                    if not isinstance(witness,dict) or set(witness)!={'span','quote'}:
                        fail('recommendation_semantics_invalid')
                    raw[field]=_field_span(witness['span'],witness['quote'],blocks)
        payload['selection_version']='human-annotation-input-v2'
        payload['recommendation_semantics']=raw
    if 'recommendation_strength_label' in selection:
        label = selection['recommendation_strength_label']
        if kind != 'recommendation' or disposition is not None or not isinstance(label, dict):
            fail('recommendation_strength_label_not_applicable')
        normalized = _validate({'status':'draft', 'ranges':[{**label, 'role':'core'}]}, blocks)['ranges'][0]
        payload['recommendation_strength_label'] = {
            key: normalized[key] for key in ('block_id','start','end','quote_sha256')}
        payload['selection_version'] = 'human-annotation-input-v2'
    if 'declined_context' in selection:
        # #1060 slice 4: source text the worker said does not belong. Exact positions only.
        raw=selection['declined_context']
        if not isinstance(raw,list) or len(raw)>64 or disposition is not None:
            fail('annotation_declined_context_invalid')
        declined=[]
        for row in raw:
            if not isinstance(row,dict) or set(row)!={'block_id','start','end','quote'}:
                fail('annotation_declined_context_invalid')
            anchor=_validate({'status':'draft','ranges':[{**row,'role':'context'}]},blocks)['ranges'][0]
            key={k:anchor[k] for k in ('block_id','start','end','quote_sha256')}
            if key in declined:
                fail('annotation_declined_context_invalid')
            declined.append(key)
        if declined:
            payload.update(declined_context=declined,selection_version='human-annotation-input-v2')
    if 'selection_version' in selection and selection['selection_version']!=payload.get('selection_version'):
        fail('annotation_client_contract_stale')
    return payload


def validate_ranges(ranges, blocks):
    """Apply the card's exact source checks to selections made before a card exists."""
    return _validate({'status': 'draft', 'ranges': ranges}, blocks)['ranges']


def _field_span(span, quote, blocks):
    if not isinstance(span,dict) or set(span)!={'block_id','start','end'}:
        fail('annotation_anchor_invalid')
    anchor = validate_ranges([{**span, 'quote': quote, 'role': 'core'}], blocks)[0]
    return {key:anchor[key] for key in ('block_id','start','end')}


def validate_historical_display(payload, *, fragments, annotation_id):
    """Validate the source and current-format fields of a read-only historical row."""
    selection = deepcopy(payload)
    if 'required_links' in selection:
        _validate_historical_links(payload, annotation_id, {b['block_id']: b for b in semantic_source_blocks(fragments)})
        del selection['required_links']
    anchors = list(selection['ranges'])
    if selection.get('pending_range'):
        anchors.append(selection['pending_range'])
    for anchor in anchors:
        if type(anchor.pop('required_for_meaning', False)) is not bool:
            fail('annotation_integrity_failed')
    try:
        validate_stored_selection(selection, fragments=fragments, annotation_id=annotation_id)
    except ConsoleError as exc:
        # Even an empty list used to set v2. If it was the only v2 field,
        # the modern validator derives no marker for this temporary copy.
        if exc.code != 'annotation_client_contract_stale' or 'required_links' not in payload:
            raise
        del selection['selection_version']
        validate_stored_selection(selection, fragments=fragments, annotation_id=annotation_id)


def witnessed_selection(payload, blocks):
    """Reconstruct transient quotes for the exact saved positions, without reanchoring."""
    selection = deepcopy(payload)
    for anchor in [*selection['ranges'], *([selection['pending_range']] if selection.get('pending_range') else [])]:
        block = blocks.get(anchor['block_id'])
        if block is None:
            fail('annotation_representation_stale')
        anchor['quote'] = block['text'][anchor['start']:anchor['end']]
        anchor.pop('quote_sha256')
    for row in selection.get('declined_context') or []:
        block = blocks.get(row['block_id'])
        if block is None:
            fail('annotation_representation_stale')
        row['quote'] = block['text'][row['start']:row['end']]
        row.pop('quote_sha256')
    for field in (selection.get('field_evidence') or {}).values():
        if field.get('span'):
            span=field['span'];field['quote']=blocks[span['block_id']]['text'][span['start']:span['end']]
    if selection.get('recommendation_semantics'):
        for key in ('direction_evidence','strength_evidence'):
            span=selection['recommendation_semantics'][key]
            if span:
                selection['recommendation_semantics'][key]={'span':span,'quote':blocks[span['block_id']]['text'][span['start']:span['end']]}
    if label := selection.get('recommendation_strength_label'):
        block = blocks.get(label['block_id'])
        if block is None:
            fail('annotation_representation_stale')
        label['quote'] = block['text'][label['start']:label['end']]
        label.pop('quote_sha256')
    return selection


def validate_stored_selection(payload, *, fragments, annotation_id=None):
    """Check imported immutable input with the same source/role rules as save.

    Recovery has no live author decision to repeat. Rebuilding transient quote
    witnesses only validates the retained exact anchor; it never reanchors it.
    """
    blocks = {b['block_id']:b for b in semantic_source_blocks(fragments)}
    selection = witnessed_selection(payload, blocks)
    if _validate(selection, blocks) != payload:
        fail('annotation_integrity_failed')
    if annotation_id is not None:
        rebuilt=deepcopy(payload)
        _relationship_history(None,rebuilt,annotation_id)
        if rebuilt!=payload:
            fail('annotation_integrity_failed')
    core = [{k:a[k] for k in ('block_id','start','end')} for a in payload['ranges'] if a['role']=='core']
    if core and payload.get('disposition') is None:
        from src.vorming.knowledge_materialisation_v1 import resolve_source_selection
        resolve_source_selection(core, fragments=fragments)


def _span(anchor):
    return {key: anchor[key] for key in ('block_id', 'start', 'end')}


def usable_annotation_semantics(payload, *, fragments):
    """#1067: Metis' direction/strength proposal as it may be built, or None.

    The worker never answers for it. A proposal that is incomplete, does not
    bind to the source or fails its contract is no proposal: the reviewer
    chooses. The stored annotation is not changed.
    """
    from src.vorming.recommendation_semantics_v1 import (
        complete_annotation_semantics, validate_recommendation_semantics)
    raw = payload.get('recommendation_semantics')
    if payload.get('object_type') != 'recommendation' or not complete_annotation_semantics(raw):
        return None
    from src.vorming.semantic_passage_v1 import _recommendation_semantics_from_proposal, semantic_source_blocks
    from src.vorming.source_block_reads_v1 import _read_source_blocks
    by_id = {block['block_id']: block for block in semantic_source_blocks(fragments)}
    selected = []
    for anchor in payload['ranges']:
        if anchor['role'] != 'core' or anchor['block_id'] not in by_id:
            continue
        block = by_id[anchor['block_id']]
        selected.append({
            **{key: anchor[key] for key in ('block_id', 'start', 'end')},
            'section_path': block['section_path'],
            'text': block['text'][anchor['start']:anchor['end']],
        })
    if not selected:
        return None
    try:
        semantics, _ = _recommendation_semantics_from_proposal(raw, proposed_type='recommendation', selected=selected,
            evidence_by_id=_read_source_blocks(fragments, include_headings=True))
    except (ValueError, KeyError, TypeError):
        return None
    if not semantics or validate_recommendation_semantics(semantics, confirmed=False):
        return None
    return semantics


def _incomplete_definition(payload, document_class, blocks):
    # The source anchors have already been validated. Context must never
    # supply a missing term or stand in for the defining statement.
    if document_class != 'richtlijn' or payload.get('object_type') != 'definition' or payload.get('disposition') is not None:
        return False
    by_id = {block['block_id']: block['text'] for block in blocks}
    selected = [{**a, 'text': by_id[a['block_id']][a['start']:a['end']]}
                for a in payload['ranges'] if a['role'] == 'core']
    return bool(selected) and not definition.is_complete(selected, payload.get('field_evidence'))


def open_proposals(blocks, payload):
    ranges = list(payload['ranges'])
    # Selecting is the statement: a selection not yet committed already gets its proposal.
    pending = payload.get('pending_range')
    if pending and pending['role'] == 'core' and not any(a['role'] == 'core' for a in ranges):
        ranges.append(pending)
    return proposals(blocks, ranges, payload.get('declined_context') or [])


def inspect_saved_card(entry, fragments, proposal_blocks, document_class, basis, *, blocks=None):
    """Use the same readiness findings for the editor and its saved list."""
    annotation_id = entry['annotation_id']
    historical = historical_finding(entry['payload'])
    if historical:
        if stable_hash(entry['payload']) != entry['payload_hash']:
            fail('annotation_integrity_failed')
        validate_historical_display(entry['payload'], fragments=fragments, annotation_id=annotation_id)
        codes, signals, proposals = [historical], [], []
    else:
        signals = []
        if blocks is None:
            blocks = semantic_source_blocks(fragments)
        codes = inspect_annotation(entry, fragments=fragments, blocks=blocks, require_ready=False, signals=signals)
        if entry['payload']['status'] == 'draft' and _incomplete_definition(entry['payload'], document_class, blocks):
            codes.append('annotation_definition_incomplete')
        if entry['payload']['status'] == 'draft' and missing_leading_condition(entry['payload'], document_class, proposal_blocks):
            codes.append('annotation_condition_required')
        proposals = open_proposals(proposal_blocks, entry['payload']) if entry['payload'].get('disposition') is None else []
        if proposals:
            codes.append('annotation_context_proposal_open')
    return {'annotation_id': annotation_id, 'revision': entry['revision'],
            'basis': basis,
            'codes': codes, 'signals': signals, 'proposals': proposals}


def inspect_annotation(entry, *, fragments, require_ready=True, blocks=None, signals=None):
    """The same per-entry inspection for document sealing and the editor.

    Draft preflight omits only the workflow-status finding. Readiness validation
    is reused without saving or inferring missing answers. Cross-entry identity
    and document coverage remain exclusively in inspect_document.

    Returns the blocking codes. Missing sentence/type parts are signals under
    the admission owner's single policy; pass a list as ``signals`` to receive
    them. They never block readiness, sealing or admission.
    """
    payload = entry['payload']
    if stable_hash(payload) != entry['payload_hash']:
        raise ValueError('annotation_integrity_failed')
    validate_stored_selection(payload, fragments=fragments, annotation_id=entry['annotation_id'])
    if payload['status'] == 'withdrawn':
        return []
    blocks = semantic_source_blocks(fragments) if blocks is None else blocks
    by_id = {block['block_id']: block for block in blocks}
    codes = []
    if not require_ready:
        ready = deepcopy(payload)
        ready['status'] = 'ready'
        try:
            validate_stored_selection(ready, fragments=fragments, annotation_id=entry['annotation_id'])
        except ValueError as error:
            codes.append(getattr(error, 'code', str(error)))
    if require_ready and payload['status'] != 'ready':
        codes.append('annotation_not_ready')
    if payload.get('pending_range') is not None:
        codes.append('annotation_pending_range')
    core = [_span(anchor) for anchor in payload['ranges'] if anchor['role'] == 'core']
    disposition = payload.get('disposition')
    if disposition is None:
        if not payload.get('field_evidence'):
            codes.append('annotation_fields_required')
        if core and payload.get('field_evidence') and payload.get('object_type'):
            # The existing source resolver supplies a transient literal
            # witness. No canonical text, identity or mapping is created.
            literal = resolve_source_selection(core, fragments=fragments)['source_text']
            context = bind_context(payload['ranges'], fragments=fragments)
            selected_literals = [{**span, 'text': by_id[span['block_id']]['text'][span['start']:span['end']]}
                                 for span in core]
            try:
                bound = bind_fields(payload['field_evidence'], selected=selected_literals,
                                    candidate_text=literal, proposed_type=payload['object_type'], context=context)
                row = {**bound['values'], 'candidate_text': literal, 'source_text_exact': literal,
                       'proposed_type': payload['object_type'], 'source_bound_context_entries': context}
                if payload['object_type'] == 'recommendation':
                    if payload.get('recommendation_strength_label'):
                        from src.vorming.semantic_passage_v1 import annotation_strength_label
                        annotation_strength_label(payload, fragments=fragments)
                    semantics = usable_annotation_semantics(payload, fragments=fragments)
                    if semantics is None:
                        codes.append('recommendation_semantics_open')  # the reviewer decides (#1067)
                    else:
                        row['proposed_recommendation_semantics'] = semantics
                codes.extend(literal_field_codes(row, v3=True, check_locator=False))
                for field in TYPE_FIELDS.get(payload['object_type'], ()):
                    if payload['field_evidence'][field].get('missing_reason') == VIA_RELATION:
                        codes.append('annotation_relation_target_missing')
            except ValueError as error:
                # Existing binders use closed error codes; never exception
                # prose or invented repaired values in the overview.
                codes.append(str(error))
        elif not core:
            codes.append('annotation_core_required')
    from src.vorming.admission_gate_v1 import split_human_signals
    blocking, found = split_human_signals(codes)
    if signals is not None:
        signals.extend(found)
    return blocking


def inspect_for_overview(entries, *, fragments, confirmed_headings=(), allow_unselected=False):
    """Preview historical heads without making them eligible for a new seal."""
    current, historical = [], []
    for entry in entries:
        code = historical_finding(entry['payload'])
        if code is None:
            current.append(entry)
            continue
        if stable_hash(entry['payload']) != entry['payload_hash']:
            raise ValueError('annotation_integrity_failed')
        validate_historical_display(entry['payload'], fragments=fragments, annotation_id=entry['annotation_id'])
        historical.append((entry, code))

    result = inspect_document(current, fragments=fragments, confirmed_headings=confirmed_headings,
                              allow_unselected=allow_unselected)
    if historical:
        # Coverage of the current subset cannot establish gaps in this document.
        result['findings'] = [f for f in result['findings'] if f['code'] != 'annotation_source_unaccounted']
        result['unaccounted_ranges'] = []
        for entry, code in historical:
            result['entries'].append({'annotation_id': entry['annotation_id'], 'revision': entry['revision'], 'codes':[code]})
            result['findings'].append({'annotation_id': entry['annotation_id'], 'code': code})
    return result


from src.vorming.source_reconstruction_v1 import with_reconstruction_cache


@with_reconstruction_cache
def inspect_document(entries, *, fragments, confirmed_headings=(), allow_unselected=False):
    """Accept stored {annotation_id,revision,payload,payload_hash} entries.

    Duplicate core identities are refused without merging. Shared context and
    equal words at different source locations do not collide. This inspection
    alone never authorizes object activation.
    """
    from src.vorming.prepared_source_views_v1 import freeze_extraction
    fragments = freeze_extraction(fragments)
    blocks = semantic_source_blocks(fragments)
    findings, checked, selected, assessments, covered = [], [], [], [], {}
    strength_labels = {}
    if not blocks:
        findings.append({'annotation_id': None, 'code': 'annotation_source_empty'})
    seen = set()
    core_owners = {}
    for entry in entries:
        payload = entry['payload']
        core = tuple((a['block_id'], a['start'], a['end']) for a in payload['ranges'] if a['role'] == 'core')
        if core and payload['status'] != 'withdrawn' and payload.get('disposition') is None:
            core_owners.setdefault(core, []).append(entry['annotation_id'])
    for entry in entries:
        annotation_id = entry['annotation_id']
        if annotation_id in seen:
            raise ValueError('annotation_integrity_failed')
        seen.add(annotation_id)
        payload = entry['payload']
        signals = []
        codes = inspect_annotation(entry, fragments=fragments, blocks=blocks, signals=signals)
        if payload['status'] == 'withdrawn':
            checked.append({'annotation_id': annotation_id, 'revision': entry['revision'], 'codes': []})
            continue
        core = [_span(anchor) for anchor in payload['ranges'] if anchor['role'] == 'core']
        disposition = payload.get('disposition')
        owners = core_owners.get(tuple((a['block_id'], a['start'], a['end']) for a in core), [])
        if disposition is None and len(owners) > 1:
            # Keep the established document finding order.
            index = sum(code in {'annotation_not_ready','annotation_pending_range'} for code in codes)
            codes.insert(index, 'annotation_core_duplicate')
        elif disposition is not None and payload['status'] == 'ready':
            assessments.extend({'span': span, **disposition} for span in core)
        codes = list(dict.fromkeys(codes))
        checked.append({'annotation_id': annotation_id, 'revision': entry['revision'], 'codes': codes,
                        **({'signals': signals} if signals else {})})
        for code in codes:
            finding = {'annotation_id': annotation_id, 'code': code}
            if code == 'annotation_core_duplicate':
                finding['related_annotation_ids'] = [owner for owner in owners if owner != annotation_id]
            findings.append(finding)
        if not codes and disposition is None:
            selected.append({'spans': core})
            for anchor in payload['ranges']:
                covered.setdefault(anchor['block_id'], []).append((anchor['start'], anchor['end']))
            if payload.get('object_type') == 'recommendation':
                from src.vorming.semantic_passage_v1 import annotation_strength_label
                label = annotation_strength_label(payload, fragments=fragments)
                if label:
                    strength_labels[annotation_id] = label
                    anchor = label['label']
                    # The proof stays the exact cue; its accepted punctuation is accounted for too.
                    text = next(block['text'] for block in blocks if block['block_id'] == anchor['block_id'])
                    start, end = anchor['start'], anchor['end']
                    while start and text[start - 1] in _LABEL_PUNCTUATION:
                        start -= 1
                    while end < len(text) and text[end] in _LABEL_PUNCTUATION:
                        end += 1
                    covered.setdefault(anchor['block_id'], []).append((start, end))
    try:
        validate_assessments(assessments, blocks, selected)
    except ValueError as error:
        findings.append({'annotation_id': None, 'code': str(error)})
        assessments = []
    for assessment in assessments:
        span = assessment['span']
        covered.setdefault(span['block_id'], []).append((span['start'], span['end']))
    gaps = []
    for block in () if allow_unselected else blocks:
        if block['block_id'] in confirmed_headings:
            continue
        for start, end in uncovered_ranges(len(block['text']), covered.get(block['block_id'], [])):
            if block['text'][start:end].strip():
                gaps.append({'block_id': block['block_id'], 'start': start, 'end': end,
                             'quote': block['text'][start:end]})
    if gaps:
        findings.append({'annotation_id': None, 'code': 'annotation_source_unaccounted'})
    return {'entries': checked, 'findings': findings, 'unaccounted_ranges': gaps,
            'source_assessments': deepcopy(assessments), 'strength_labels': strength_labels}
