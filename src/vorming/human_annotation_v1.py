"""Durable human source selections for initial formation and exact corrections.

The workflow database owns every saved choice. Quotes are transient witnesses;
this module never creates candidate text, identities, review or publication.
"""
import hashlib
import json
from copy import deepcopy
from uuid import UUID

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.vorming.human_annotation_contract_v1 import (
    CORE_FIELDS, EVIDENCE_FUNCTIONS, HISTORICAL_DECISION, HISTORICAL_NEUTRAL,
    NORMALIZATION, ROLES, ROLE_MAP, STATUSES, TYPE_CORE_FIELDS, _relationship_history,
    _validate_historical_links, _validate_relationship_id, fail, historical_finding, relationship_id,
)
from src.vorming.human_annotation_preview_v1 import (
    _field_span, _validate, validate_historical_display, validate_stored_selection,
)
from src.vorming.human_annotation_records_v1 import owns_source, read_set as _read_set
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from src.vorming.source_extraction_record_v1 import SourceIdentity, extraction_record, stored_extraction
from src.vorming.source_preparation_context_v1 import extractor_contract
from src.vorming.source_selection_v1 import authorize
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.workflow_documents_postgres_v1 import _json_text
from src.workflows.workflow_transaction_v1 import workflow_transaction


class AnnotationCoreConflict(ConsoleError):
    def __init__(self, conflicting_annotation_id):
        super().__init__('annotation_core_duplicate')
        self.conflicting_annotation_id = conflicting_annotation_id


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
            from src.operations_console_v1 import docling_console_error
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


def save(console, *, actor_id, snapshot_id, command_id, annotation_id, expected_revision,
         expected_generation, extraction_hash, normalization, selection, expected_objects_revision=None):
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
    if isinstance(selection, dict):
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


def overview(console, *, actor_id, snapshot_id, include_coverage=False):
    envelope = console._envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    row, fragments = _read_set(console, snapshot_id)
    capture, history, pending = _capture_heads(console, snapshot_id, include_coverage=include_coverage)
    return project_overview(console, envelope, row, fragments, capture, history, pending,
                            include_coverage=include_coverage)


def project_overview(console, envelope, row, fragments, capture, history, pending, *,
                     include_coverage=False):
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
    if include_coverage and confirmation is not None:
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
