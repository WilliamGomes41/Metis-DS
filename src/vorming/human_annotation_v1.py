"""Durable human source selections for initial formation and exact corrections.

The workflow database owns every saved choice. Quotes are transient witnesses;
this module never creates candidate text, identities, review or publication.
"""
import hashlib
import json
from copy import deepcopy
from uuid import UUID

import regex

from src.integrity_kernel import stable_hash
from src.operations_console_v1 import ConsoleError
from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from src.vorming.source_preparation_context_v1 import SourceIdentity, extraction_record, extractor_contract, stored_extraction
from src.vorming.source_selection_v1 import authorize
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.workflow_documents_postgres_v1 import _json_text
from src.workflows.workflow_transaction_v1 import workflow_transaction

NORMALIZATION = 'metis-visible-prose-codepoints-v1'
from src.vorming.human_annotation_contract_v1 import CORE_FIELDS,TYPE_CORE_FIELDS,ROLE_MAP
ROLES = ('core',*ROLE_MAP)
EVIDENCE_FUNCTIONS = ('supported_by', 'explains')
STATUSES = ('draft', 'ready', 'uncertain', 'withdrawn')



class AnnotationCoreConflict(ConsoleError):
    def __init__(self, conflicting_annotation_id):
        super().__init__('annotation_core_duplicate')
        self.conflicting_annotation_id = conflicting_annotation_id


def fail(code):
    raise ConsoleError(code)


def owns_source(console, snapshot_id):
    if not snapshot_id:
        return False
    with console.workflow_document_store._connect() as con:
        return con.execute('SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=%s', (snapshot_id,)).fetchone() is not None


def _identity(envelope):
    from dataclasses import asdict
    return asdict(SourceIdentity.from_envelope(envelope))


def require_input_storage(con):
    """New input is safe only with its actual enabled native rollback fences."""
    row=con.execute("SELECT count(*) AS n FROM pg_catalog.pg_trigger t "
        "JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='workflow' AND t.tgenabled IN ('O','A') "
        "AND t.tgdeferrable AND t.tginitdeferred "
        "AND t.tgfoid=to_regprocedure('workflow.guard_annotation_input_transition()') "
        "AND ((c.relname='annotation_versions' AND t.tgname='guard_annotation_input_transition') "
        "OR (c.relname='annotation_heads' AND t.tgname='guard_annotation_head_transition'))").fetchone()
    if row['n']!=2:
        fail('annotation_input_storage_not_ready')


def _locked(console, con, actor_id, snapshot_id):
    # Same authorization-before-document lock order as publication/reprocessing.
    console.workflow_review_store._lock_authorizations(con)
    source = con.execute('SELECT snapshot_id,source_id,document_id,source_sha256 AS sha256,source_version AS version,'
        'content_kind,working_revision_id,logical_document_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE', (snapshot_id,)).fetchone()
    if source is None:
        fail('unknown_snapshot')
    envelope = console.workflow_document_store.get_envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    console._require_mutable_working_revision(snapshot_id, current=True)
    if envelope['class'] == 'beslisboom' and not (envelope.get('received_source') or {}).get('formation_route'):
        from src.vorming.human_annotation_decision_tree_v1 import RETIRED
        history = console._processing_command_envelope(snapshot_id)
        if any(a.get('error_code') == RETIRED for a in history.get('processing_attempts', [])):
            fail(RETIRED)
    if envelope.get('successor_guard'):
        from src.review.decision_successor_v1 import assert_parent_current
        assert_parent_current(console, envelope)
    if any(value != envelope.get(key) for key,value in source.items()):
        fail('annotation_representation_stale')
    require_input_storage(con)
    return envelope


def source_record(console, envelope, *, deadline=None):
    """Read/convert outside the shared transaction; source identity is preserved."""
    source_path, data = console._verified_source_bytes(envelope)
    full = console._legacy_review_source_envelope(envelope)
    fragments = stored_extraction(full)
    if envelope['class'] == 'beslisboom':
        from src.vorming.decision_tree_route_v1 import source_fragments
        from src.vorming.decision_graph_v1 import source_evidence
        kind = envelope['content_kind']
        try:
            fragments = source_fragments(kind, source_path, data, document_id=envelope['document_id'],
                                         source_id=envelope['source_id'], deadline=deadline)
        except Exception as exc:
            # The same conversion as every extraction route: a code plus page numbers, never text.
            from src.vorming.docling_contract_v1 import DoclingError
            from src.operations_console_v1 import ConsoleError, docling_console_error
            if isinstance(exc, DoclingError):
                raise docling_console_error(exc) from exc
            if isinstance(exc, ConsoleError):
                raise
            raise ConsoleError('invalid_boom_freeze' if kind == 'boom' else 'invalid_decision_pdf') from exc
        record = json.loads(json.dumps(extraction_record(envelope, fragments, 'decision-tree-annotation-source-v1')))
        source = {'inventory': source_evidence(source_path, data, kind, fragments, envelope['sha256'])}
        if kind == 'boom':
            source['branches'] = json.loads(data).get('branches', [])
        record['tree_source'] = source
        del record['record_hash']
        record['record_hash'] = stable_hash(record)
        return record
    if fragments is None:
        options = {'deadline': deadline} if deadline is not None else {}
        fragments = console._extract(envelope['content_kind'], source_path,
            document_id=envelope['document_id'], source_id=envelope['source_id'], **options)
    record = full.get('prepared_source_extraction') or extraction_record(
        envelope, fragments, extractor_contract(envelope['content_kind']))
    semantic_source_blocks(fragments)
    return record


def pin_source(console, *, actor_id, snapshot_id, expected_revision, envelope, record, attempt=None):
    """One existing native admission; a claimed worker finishes in this same commit."""
    from src.vorming import annotation_source_window_v1 as windows
    store = console.workflow_document_store
    indexed = windows.prepare_index(store, record) if envelope['class'] != 'beslisboom' else None
    if indexed is not None and attempt is not None:
        # The dispatcher checkpoint already retains this exact extraction.
        # Publish only derived records here, before taking the document lock.
        # No reader can discover them from an unprepared annotation set.
        with store._connect() as con:
            windows.retain(con, store, indexed)
        indexed = None
    with workflow_transaction(store) as con:
        current = _locked(console, con, actor_id, snapshot_id)
        if (_identity(current) != _identity(envelope)
                or current['working_revision_id'] != envelope['working_revision_id']
                or current['logical_document_id'] != envelope['logical_document_id']
                or store.objects_revision(snapshot_id) != expected_revision):
            fail('annotation_objects_stale')
        present = con.execute('SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=%s', (snapshot_id,)).fetchone()
        if not present:
            if (store.current_document_objects(snapshot_id) or current.get('semantic_replay')
                    or (current.get('_document_inputs') or {}).get('replay')):
                fail('annotation_existing_work_requires_takeover')
            attempts = console._processing_history_envelope(snapshot_id).get('processing_attempts') or []
            if any(a.get('state') == 'running' and (attempt is None or a['attempt_id'] != attempt['attempt_id']) for a in attempts):
                fail('annotation_processing_in_progress')
        if attempt is not None:
            from src.vorming.human_annotation_source_v1 import finish_preparation
            finish_preparation(console, con, snapshot_id, attempt)
        if not present:
            FormationTaskStore(store)._immutable(con, 'prepared_extraction_versions', 'record_hash', record['record_hash'],
                ['snapshot_id'], [snapshot_id], record)
            if indexed is not None:
                windows.retain(con, store, indexed)
            con.execute('INSERT INTO workflow.annotation_sets(snapshot_id,working_revision_id,extraction_hash,source_identity,objects_revision,normalization,created_by) '
                'VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s)',
                (snapshot_id, current['working_revision_id'], record['record_hash'], _json_text(_identity(current)), expected_revision, NORMALIZATION, actor_id))


def prepare(console, *, actor_id, snapshot_id, expected_revision):
    envelope = console._envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    console._require_mutable_working_revision(snapshot_id)
    if owns_source(console, snapshot_id):
        return overview(console, actor_id=actor_id, snapshot_id=snapshot_id)
    if console.objects_revision(snapshot_id) != expected_revision:
        fail('annotation_objects_stale')
    record = source_record(console, envelope)
    pin_source(console, actor_id=actor_id, snapshot_id=snapshot_id, expected_revision=expected_revision,
               envelope=envelope, record=record)
    return overview(console, actor_id=actor_id, snapshot_id=snapshot_id)


def _read_set(console, snapshot_id):
    with console.workflow_document_store._connect() as con:
        row = con.execute('SELECT s.*,e.payload AS extraction FROM workflow.annotation_sets s '
            'JOIN workflow.prepared_extraction_versions e ON e.record_hash=s.extraction_hash WHERE s.snapshot_id=%s', (snapshot_id,)).fetchone()
    if row is None:
        fail('annotation_source_not_prepared')
    fragments = stored_extraction({**row['source_identity'], 'prepared_source_extraction': row['extraction']})
    if row['extraction']['record_hash'] != row['extraction_hash'] or fragments is None:
        fail('annotation_representation_stale')
    return row, fragments


def _validate(selection, blocks):
    if not isinstance(selection, dict) or set(selection) - {'status','object_type','ranges','evidence_not_applicable','pending_range','field_evidence','recommendation_semantics','selection_version','disposition','declined_context','recommendation_strength_label'}:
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
    if status not in STATUSES or (kind is not None and kind not in tuple(t for t in CLOSED_OBJECT_TYPES if t!='heading')):
        fail('annotation_selection_invalid')
    ranges = selection.get('ranges', [])
    if not isinstance(ranges, list) or len(ranges)>256:
        fail('annotation_selection_invalid')
    if type(selection.get('evidence_not_applicable', False)) is not bool:
        fail('annotation_selection_invalid')
    result, seen = [], set()
    for anchor in ranges:
        if not isinstance(anchor, dict) or set(anchor) - {'block_id','start','end','quote','role','evidence_function','relationship_id'}:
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
        if role not in ROLES:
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
        if 'relationship_id' in anchor:
            if role=='core' or not isinstance(anchor['relationship_id'],str) or len(anchor['relationship_id'])>1024:
                fail('annotation_relationship_invalid')
            result[-1]['relationship_id']=anchor['relationship_id']
    if status == 'ready':
        if selection.get('pending_range') is not None:
            fail('annotation_pending_range')
        if (kind is None and disposition is None) or not any(a['role']=='core' for a in result):
            fail('annotation_core_required')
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
    if pending is not None:
        pending = _validate({'status':'draft','ranges':[pending]},blocks)['ranges'][0]
    payload={'status':status,'object_type':kind,'ranges':result,'pending_range':pending,
             'evidence_not_applicable':selection.get('evidence_not_applicable',False)}
    if any(a['role'] in ROLES[7:] or 'relationship_id' in a for a in [*result,*([pending] if pending else [])]):
        payload['selection_version']='human-annotation-input-v2'
    if disposition is not None:
        payload.update(disposition=dict(disposition),selection_version='human-annotation-input-v2')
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


def _field_span(span, quote, blocks):
    if not isinstance(span,dict) or set(span)!={'block_id','start','end'}:
        fail('annotation_anchor_invalid')
    anchor=_validate({'status':'draft','ranges':[{**span,'quote':quote,'role':'core'}]},blocks)['ranges'][0]
    return {key:anchor[key] for key in ('block_id','start','end')}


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


def save(console, *, actor_id, snapshot_id, command_id, annotation_id, expected_revision,
         expected_generation, extraction_hash, normalization, selection, expected_objects_revision=None,
         source_role_group=None):
    if not isinstance(snapshot_id,str) or not 1<=len(snapshot_id)<=512 or '\x00' in snapshot_id:
        fail('annotation_command_invalid')
    authorize(console, actor_id, console._envelope(snapshot_id))
    if (not isinstance(command_id,str) or not 1<=len(command_id)<=128 or '\x00' in command_id
            or type(expected_revision) is not int or expected_revision<0
            or type(expected_generation) is not int or expected_generation<0
            or (expected_objects_revision is not None and not isinstance(expected_objects_revision,str))):
        fail('annotation_command_invalid')
    try:
        if str(UUID(annotation_id)) != annotation_id:
            fail('annotation_command_invalid')
    except (ValueError,TypeError,AttributeError):
        fail('annotation_command_invalid')
    from src.vorming.annotation_editor_read_v1 import source_for_anchors
    from src.vorming.human_annotation_contract_v1 import selection_block_ids
    selected_source = None
    if source_role_group is None and isinstance(selection, dict):
        # A valid multi-core command lists the cores in original reading order.
        ranges = selection.get('ranges')
        first_core = None
        if selection.get('status') == 'ready' and isinstance(ranges, list):
            first_core = next((span.get('block_id') for span in ranges
                               if isinstance(span, dict) and span.get('role') == 'core'), None)
        selected_source = source_for_anchors(console, actor_id=actor_id, snapshot_id=snapshot_id,
                                             extraction_hash=extraction_hash, normalization=normalization,
                                             block_ids=selection_block_ids(selection), core_block=first_core)
    if selected_source is None:
        row, fragments = _read_set(console, snapshot_id)
        source_blocks = semantic_source_blocks(fragments)
        proposal_blocks = source_blocks
        tree_source = row['extraction'].get('tree_source')
    else:
        row, fragments = selected_source['row'], selected_source['fragments']
        source_blocks = selected_source['blocks']
        proposal_blocks = selected_source['proposal_blocks']
        tree_source = None
    if extraction_hash != row['extraction_hash'] or normalization != NORMALIZATION:
        fail('annotation_representation_stale')
    if tree_source:
        from src.vorming.human_annotation_decision_tree_v1 import INPUT_CONTRACT, proposal_from_entries, validate_export_choices
        from src.vorming.decision_tree_proposal_v1 import DecisionTreeProposalError
        from src.vorming.knowledge_materialisation_v1 import MaterialisationError
        if source_role_group is not None:
            fail('annotation_command_invalid')
        try:
            proposal_from_entries(selection, fragments=fragments, inventory=tree_source['inventory'])
            if 'branches' in tree_source:
                validate_export_choices(selection, fragments, tree_source['inventory'])
        except (DecisionTreeProposalError, MaterialisationError) as exc:
            raise ConsoleError(exc.code) from exc
        payload = {'status': 'ready', 'ranges': [], 'contract': INPUT_CONTRACT, 'graph': selection}
        core = []
    else:
        payload = _validate(selection, {b['block_id']:b for b in source_blocks})
        # #1060 slice 4: a proposal is answered by adding or declining it, never by
        # ignoring it. Only a live save applies this; recovery and build do not.
        if payload['status']=='ready' and payload.get('disposition') is None and open_proposals(proposal_blocks, payload):
            fail('annotation_context_proposal_open')
        _relationship_history(None,payload,annotation_id)
        core = [{k:a[k] for k in ('block_id','start','end')} for a in payload['ranges'] if a['role']=='core']
        if core and payload.get('disposition') is None:
            from src.vorming.knowledge_materialisation_v1 import resolve_source_selection, MaterialisationError
            try:
                resolve_source_selection(core, fragments=fragments)
            except MaterialisationError as exc:
                raise ConsoleError('annotation_core_source_invalid') from exc
    request_hash = stable_hash({'actor_id':actor_id,'annotation_id':annotation_id,'expected_revision':expected_revision,
        'expected_generation':expected_generation,'extraction_hash':extraction_hash,'normalization':normalization,'selection':payload})
    if expected_objects_revision is not None:
        request_hash = stable_hash({'request': request_hash, 'objects_revision': expected_objects_revision})
    if source_role_group:
        request_hash = stable_hash({'request': request_hash, 'source_role_group': source_role_group})
    with console._store_write_lock(), workflow_transaction(console.workflow_document_store) as con:
        current = _locked(console, con, actor_id, snapshot_id)
        active = con.execute('SELECT * FROM workflow.annotation_sets WHERE snapshot_id=%s FOR UPDATE', (snapshot_id,)).fetchone()
        if _identity(current) != active['source_identity'] or current['working_revision_id'] != active['working_revision_id']:
            fail('annotation_representation_stale')
        receipt = con.execute('SELECT request_hash,result FROM workflow.annotation_commands WHERE snapshot_id=%s AND command_id=%s', (snapshot_id,command_id)).fetchone()
        if receipt:
            if receipt['request_hash'] != request_hash:
                fail('annotation_command_conflict')
            return receipt['result']
        producer = con.execute('SELECT formation_evidence_id FROM workflow.documents WHERE snapshot_id=%s', (snapshot_id,)).fetchone()['formation_evidence_id']
        from src.vorming.annotation_editor_read_v1 import WITNESS, object_witness
        compact = (expected_objects_revision or '').startswith(WITNESS)
        frontier = object_witness(con, snapshot_id) if compact else console.workflow_document_store.objects_revision(snapshot_id)
        if producer:
            from src.vorming.human_annotation_build_v1 import require_revision_storage
            require_revision_storage(con)
            if frontier != expected_objects_revision:
                fail('annotation_objects_stale')
        else:
            # Until the first activation the set's immutable admission revision
            # remains the precondition even for an older caller without a token.
            original = console.workflow_document_store.objects_revision(snapshot_id) if compact else frontier
            if original != active['objects_revision'] or (compact and frontier != expected_objects_revision):
                fail('annotation_objects_stale')
        head = con.execute('SELECT h.revision,h.position,v.payload,v.payload_hash FROM workflow.annotation_heads h JOIN workflow.annotation_versions v '
            'USING(snapshot_id,annotation_id,revision) WHERE h.snapshot_id=%s AND h.annotation_id=%s', (snapshot_id,annotation_id)).fetchone()
        if active['generation'] != expected_generation or (head['revision'] if head else 0) != expected_revision:
            fail('annotation_write_conflict')
        if tree_source and not head and active['generation']:
            fail('annotation_write_conflict')
        if source_role_group is not None:
            from src.vorming.human_annotation_preview_v1 import inspect_for_overview, source_range_key, source_work
            if frontier != expected_objects_revision:
                fail('annotation_objects_stale')
            from src.vorming import confirmed_document_structure_v1 as structure
            inspection = inspect_for_overview(_annotation_heads(con, snapshot_id)['entries'], fragments=fragments,
                                              confirmed_headings=structure.anchors(structure.read(con, snapshot_id)))
            work = source_work(inspection, source_blocks)
            chosen = {source_range_key(span) for span in core}
            if source_role_group:
                disposition = payload['disposition']
                proposal = f"{disposition['role']}:{disposition['reason']}"
                if not any(group['key'] == source_role_group and group['proposal'] == proposal
                           and chosen <= set(group['members']) for group in work['groups']):
                    fail('annotation_source_role_stale')
            elif len(chosen) != 1 or not chosen <= {gap['key'] for gap in work['ranges']}:
                fail('annotation_source_role_stale')
        historical = historical_finding(head['payload']) if head else None
        if historical:
            if stable_hash(head['payload']) != head['payload_hash']:
                fail('annotation_integrity_failed')
            if historical == HISTORICAL_DECISION:
                fail(historical)
            # Earlier formats can retain withdrawn relationship anchors absent from today's command.
            historical_fragments = _read_set(console, snapshot_id)[1] if selected_source is not None else fragments
            validate_historical_display(head['payload'], fragments=historical_fragments, annotation_id=annotation_id)
        if head and head['payload'].get('selection_version') and payload.get('selection_version')!=head['payload']['selection_version']:
            fail('annotation_client_contract_stale')
        _relationship_history(head['payload'] if head else None,payload,annotation_id)
        if producer and head and head['payload'] == payload:
            result = {'annotation_id': annotation_id, 'revision': head['revision'],
                      'generation': active['generation'], 'status': payload['status']}
            result['unchanged'] = True
            result['input_precondition'] = {'entry_revision': expected_revision,
                'generation': expected_generation, 'objects_revision': expected_objects_revision}
            if producer:
                result['objects_revision'] = frontier
            con.execute('INSERT INTO workflow.annotation_commands(snapshot_id,command_id,actor_id,request_hash,result) VALUES(%s,%s,%s,%s,%s::jsonb)',
                (snapshot_id,command_id,actor_id,request_hash,_json_text(result)))
            return result
        if producer:
            bound = con.execute("SELECT payload FROM workflow.document_objects WHERE snapshot_id=%s "
                "AND payload#>>'{metadata,human_annotation,annotation_id}'=%s ORDER BY position DESC LIMIT 1",
                (snapshot_id, annotation_id)).fetchone()
            if bound and (payload['status'] == 'withdrawn' or payload.get('disposition') is not None):
                fail('annotation_replacement_required')
        if core and payload['status'] != 'withdrawn' and payload.get('disposition') is None:
            duplicate = con.execute("SELECT h.annotation_id FROM workflow.annotation_heads h "
                "JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision) "
                "WHERE h.snapshot_id=%s AND h.annotation_id<>%s AND v.status<>'withdrawn' "
                "AND NOT (v.payload ? 'disposition') AND (SELECT jsonb_agg(jsonb_build_object("
                "'block_id',a->'block_id','start',a->'start','end',a->'end') ORDER BY position) "
                "FROM jsonb_array_elements(v.payload->'ranges') WITH ORDINALITY AS r(a,position) "
                "WHERE a->>'role'='core')=%s::jsonb LIMIT 1",
                (snapshot_id,annotation_id,_json_text(core))).fetchone()
            if duplicate:
                raise AnnotationCoreConflict(duplicate['annotation_id'])
        if producer and not bound:
            fail('annotation_replacement_required')
        revision, generation = expected_revision+1, expected_generation+1
        con.execute('INSERT INTO workflow.annotation_versions(snapshot_id,annotation_id,revision,status,author_id,payload,payload_hash) '
            'VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)',
            (snapshot_id,annotation_id,revision,payload['status'],actor_id,_json_text(payload),stable_hash(payload)))
        con.execute('INSERT INTO workflow.annotation_heads(snapshot_id,annotation_id,revision,position) VALUES(%s,%s,%s,%s) '
            'ON CONFLICT(snapshot_id,annotation_id) DO UPDATE SET revision=EXCLUDED.revision',
            (snapshot_id,annotation_id,revision,head['position'] if head else generation))
        has_seals=con.execute("SELECT to_regclass('workflow.annotation_seals') AS name").fetchone()['name'] is not None
        con.execute('UPDATE workflow.annotation_sets SET generation=%s'+(',current_seal_id=NULL' if has_seals else '')+' WHERE snapshot_id=%s', (generation,snapshot_id))
        if producer:
            affected = [r['object_id'] for r in con.execute('SELECT object_id FROM workflow.annotation_pending_objects(%s)', (snapshot_id,)).fetchall()]
            if affected:
                from src.publication.publish_authorization_v1 import invalidate_for_object
                bindings = console.workflow_review_store.read_bindings([snapshot_id]).get(snapshot_id, [])
                for oid in affected:
                    bindings = invalidate_for_object(bindings, oid)
                # Input and withdrawn approval authority share the outer native
                # transaction. No source/canonical field changes before build.
                from src.review.revision_workflow import current_revisions, reset_review_state
                history = deepcopy(console._load_objects(snapshot_id, remember=False))
                current_versions = {r['object_id']: r['object_version'] for r in current_revisions(history, snapshot_id=snapshot_id)}
                for obj in history:
                    if obj['object_id'] not in affected or obj['object_version'] != current_versions[obj['object_id']]:
                        continue
                    reset_review_state(obj)
                from src.review.review_ledger import append_event
                console._commit_prepared_store(objects=(snapshot_id, history), bindings={snapshot_id: bindings},
                    expected_revision=console.workflow_document_store.objects_revision(snapshot_id) if compact else frontier,
                    ledger_fn=lambda: append_event(console._ledger_path, event_type='annotation_correction_saved',
                        object_id=annotation_id, object_version=str(revision), actor=actor_id,
                        details={'snapshot_id': snapshot_id, 'generation': generation, 'affected_objects': affected}))
        result = {'annotation_id':annotation_id,'revision':revision,'generation':generation,'status':payload['status']}
        if expected_objects_revision is not None:
            result['input_precondition'] = {'entry_revision': expected_revision,
                'generation': expected_generation, 'objects_revision': expected_objects_revision}
        if producer:
            result['objects_revision'] = (object_witness(con,snapshot_id) if compact else
                                          console.workflow_document_store.objects_revision(snapshot_id))
        con.execute('INSERT INTO workflow.annotation_commands(snapshot_id,command_id,actor_id,request_hash,result) VALUES(%s,%s,%s,%s,%s::jsonb)',
            (snapshot_id,command_id,actor_id,request_hash,_json_text(result)))
    return result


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


def validate_stored_selection(payload, *, fragments, annotation_id=None):
    """Check imported immutable input with the same source/role rules as save.

    Recovery has no live author decision to repeat. Rebuilding transient quote
    witnesses only validates the retained exact anchor; it never reanchors it.
    """
    blocks = {b['block_id']:b for b in semantic_source_blocks(fragments)}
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


def overview(console, *, actor_id, snapshot_id, include_source_work=False, include_coverage=False):
    envelope = console._envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    row, fragments = _read_set(console, snapshot_id)
    capture, history, pending = _capture_heads(console, snapshot_id, include_coverage=include_source_work or include_coverage)
    return project_overview(console, envelope, row, fragments, capture, history, pending,
                            include_source_work=include_source_work, include_coverage=include_coverage)


def project_overview(console, envelope, row, fragments, capture, history, pending, *,
                     include_source_work=False, include_coverage=False):
    snapshot_id = row['snapshot_id']
    if _identity(envelope) != row['source_identity'] or envelope['working_revision_id'] != row['working_revision_id']:
        fail('annotation_representation_stale')
    blocks = semantic_source_blocks(fragments)
    raw = {f['fragment_id']:f for f in fragments}
    for block in blocks:
        block['locations'] = [{'page':raw[f].get('source_page'),'locator':raw[f].get('source_locator')}
            for f in block['source_fragment_ids'] if f in raw]
    by_id = {b['block_id']:b for b in blocks}
    entries = capture['entries']
    from src.vorming import confirmed_document_structure_v1 as structure
    confirmation = capture[structure.KEY]
    coverage = {structure.KEY: confirmation} if confirmation is not None else {}
    if include_source_work and envelope["class"] != "beslisboom":
        from src.vorming.human_annotation_preview_v1 import inspect_for_overview, source_work
        inspection = inspect_for_overview(entries, fragments=fragments, confirmed_headings=structure.anchors(confirmation))
        coverage['source_work'] = source_work(inspection, blocks)
    if (include_source_work or include_coverage) and confirmation is not None:
        from src.vorming import annotation_section_coverage_v1 as section_coverage
        coverage[section_coverage.KEY] = section_coverage.project(confirmation, blocks, entries, capture.get(section_coverage.KEY))
    for entry in entries:
        if stable_hash(entry['payload']) != entry.pop('payload_hash'):
            fail('annotation_integrity_failed')
        entry.update(entry.pop('payload'))
        for anchor in [*entry['ranges'], *([entry['pending_range']] if entry.get('pending_range') else []),
                       *entry.get('declined_context', []),
                       *([entry['recommendation_strength_label']] if entry.get('recommendation_strength_label') else [])]:
            block = by_id.get(anchor['block_id'])
            if block is None:
                fail('annotation_representation_stale')
            text = block['text'][anchor['start']:anchor['end']]
            if hashlib.sha256(text.encode('utf-8')).hexdigest()!=anchor['quote_sha256']:
                fail('annotation_integrity_failed')
            anchor['quote'] = text
    summary = {'snapshot_id':snapshot_id,'working_revision_id':row['working_revision_id'],
        'source_identity':row['source_identity'],'extraction_hash':row['extraction_hash'],
        'normalization':row['normalization'],'generation':capture['generation'],'entries':entries}
    summary['overview_hash'] = stable_hash(summary)
    from src.review.revision_workflow import current_revisions
    objects = {obj['metadata']['human_annotation']['annotation_id']: {
        'object_id': obj['object_id'], 'object_version': obj['object_version'],
        'text': obj['content']['clean_text'], 'pending': obj['object_id'] in pending}
        for obj in current_revisions(history, snapshot_id=snapshot_id) if (obj.get('metadata') or {}).get('human_annotation')}
    return {**summary,**coverage,'title':envelope['title'],'blocks':blocks,
            'objects_revision':console.workflow_document_store.revision_for_rows(history), 'object_bindings': objects}


def open_proposals(blocks, payload):
    from src.vorming.human_annotation_context_proposal_v1 import proposals
    ranges = list(payload['ranges'])
    # Selecting is the statement: a selection not yet committed already gets its proposal.
    pending = payload.get('pending_range')
    if pending and pending['role'] == 'core' and not any(a['role'] == 'core' for a in ranges):
        ranges.append(pending)
    return proposals(blocks, ranges, payload.get('declined_context') or [])


def _annotation_heads(con, snapshot_id):
    return con.execute('SELECT s.generation,COALESCE(jsonb_agg(jsonb_build_object('
            "'annotation_id',v.annotation_id,'revision',v.revision,'author_id',v.author_id,'payload',v.payload,'payload_hash',v.payload_hash) "
            "ORDER BY h.position) FILTER (WHERE v.annotation_id IS NOT NULL),'[]'::jsonb) AS entries "
            'FROM workflow.annotation_sets s LEFT JOIN workflow.annotation_heads h USING(snapshot_id) '
            'LEFT JOIN workflow.annotation_versions v ON (v.snapshot_id,v.annotation_id,v.revision)=(h.snapshot_id,h.annotation_id,h.revision) '
            'WHERE s.snapshot_id=%s GROUP BY s.generation', (snapshot_id,)).fetchone()


def _capture_heads(console, snapshot_id, *, include_coverage=False):
    # One statement captures heads and generation together, including two-tab writes.
    with console.workflow_document_store._connect() as con:
        con.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        capture = _annotation_heads(con, snapshot_id)
        from src.vorming import confirmed_document_structure_v1 as structure
        capture[structure.KEY] = structure.read(con, snapshot_id)
        if include_coverage and capture[structure.KEY] is not None:
            from src.vorming import annotation_section_coverage_v1 as section_coverage
            capture[section_coverage.KEY] = section_coverage.read(con, snapshot_id)
        history, pending = _overview_objects(con, snapshot_id)
    return capture, history, pending


def _overview_objects(con, snapshot_id):
    history = [r['payload'] for r in con.execute('SELECT payload FROM workflow.document_objects WHERE snapshot_id=%s ORDER BY position', (snapshot_id,)).fetchall()]
    revision_supported = con.execute("SELECT to_regprocedure('workflow.annotation_pending_objects(text)') AS name").fetchone()['name'] is not None
    pending = {r['object_id'] for r in con.execute('SELECT object_id FROM workflow.annotation_pending_objects(%s)', (snapshot_id,)).fetchall()} if revision_supported else set()
    return history, pending


def check_current(console, *, actor_id, snapshot_id, annotation_id, expected_objects_revision=None):
    """Inspect one stored head, with the same basis as the requesting editor."""
    from src.vorming import annotation_editor_read_v1 as editor
    if isinstance(expected_objects_revision, str) and expected_objects_revision.startswith(editor.WITNESS):
        entry, fragments, proposal_blocks, basis = editor.check_input(
            console, actor_id=actor_id, snapshot_id=snapshot_id, annotation_id=annotation_id)
    else:
        envelope = console._envelope(snapshot_id)
        authorize(console, actor_id, envelope)
        row, fragments = _read_set(console, snapshot_id)
        if _identity(envelope) != row['source_identity'] or envelope['working_revision_id'] != row['working_revision_id']:
            fail('annotation_representation_stale')
        capture, history, _ = _capture_heads(console, snapshot_id)
        entry = next((entry for entry in capture['entries'] if entry['annotation_id'] == annotation_id), None)
        if entry is None:
            fail('annotation_not_found')
        basis = {key:row[key] for key in ('snapshot_id', 'working_revision_id', 'extraction_hash', 'normalization')}
        basis.update(generation=capture['generation'], objects_revision=console.workflow_document_store.revision_for_rows(history))
        proposal_blocks = semantic_source_blocks(fragments)
    from src.vorming.human_annotation_preview_v1 import inspect_annotation
    historical = historical_finding(entry['payload'])
    if historical:
        if stable_hash(entry['payload']) != entry['payload_hash']:
            fail('annotation_integrity_failed')
        validate_historical_display(entry['payload'], fragments=fragments, annotation_id=annotation_id)
        codes, signals, proposals = [historical], [], []
    else:
        signals = []
        codes = inspect_annotation(entry, fragments=fragments, require_ready=False, signals=signals)
        proposals = open_proposals(proposal_blocks, entry['payload']) if entry['payload'].get('disposition') is None else []
        if proposals:
            codes.append('annotation_context_proposal_open')
    return {'annotation_id': annotation_id, 'revision': entry['revision'],
            'basis': basis,
            'codes': codes, 'signals': signals, 'proposals': proposals}
