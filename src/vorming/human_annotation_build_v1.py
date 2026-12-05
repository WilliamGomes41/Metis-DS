"""Exact human input sealing through the existing workflow attempt owner."""
from copy import deepcopy

from src.integrity_kernel import stable_hash
from src.vorming import annotation_document_check_v1 as document_check
from src.vorming import human_annotation_v1 as annotations
from src.vorming.human_annotation_contract_v1 import MODE
from src.vorming.human_annotation_preview_v1 import inspect_for_overview
from src.vorming.source_preparation_context_v1 import stored_extraction
from src.workflows.processing_archives_v1 import encoded
from src.workflows.workflow_transaction_v1 import workflow_transaction


def require_storage(con):
    if con.execute("SELECT to_regclass('workflow.annotation_seals') AS name").fetchone()['name'] is None:
        annotations.fail('annotation_build_storage_not_ready')
    annotations.require_input_storage(con)
    required = {
        ('annotation_seals', 'guard_annotation_seal_insert'),
        ('annotation_seals', 'guard_annotation_seal_history'),
        ('annotation_build_commands', 'guard_annotation_build_commands'),
        ('annotation_build_commands', 'guard_annotation_build_receipt'),
        ('processing_attempts', 'require_annotation_build_receipt'),
        ('formation_evidence_members', 'guard_formation_evidence_member'),
        ('annotation_sets', 'guard_annotation_source'),
        ('document_objects', 'guard_annotation_object_insert'),
        ('document_objects', 'guard_annotation_object_update'),
        ('document_objects', 'guard_annotation_object_delete'),
        ('document_objects', 'require_human_annotation_binding'),
        ('processing_attempts', 'guard_annotation_legacy_attempt'),
        ('processing_attempt_inputs', 'guard_annotation_legacy_attempt_input'),
        ('documents', 'guard_annotated_document'),
        ('documents', 'guard_active_formation_evidence'),
        ('formation_evidence_roots', 'guard_formation_evidence_root'),
        ('formation_evidence_roots', 'require_sealed_formation_evidence'),
        ('document_inputs', 'ab_guard_document_input_variant'),
    }
    if document_check.storage_available(con):
        required.update({
            ('annotation_round_events', 'guard_annotation_round_history'),
            ('annotation_seals', 'guard_annotation_document_check_seal'),
            ('processing_attempts', 'guard_annotation_document_check_attempt'),
        })
    present = {(row['table_name'], row['name']) for row in con.execute(
        "SELECT c.relname AS table_name,t.tgname AS name FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='workflow' AND t.tgenabled IN ('O','A')").fetchall()}
    constraint = con.execute("SELECT convalidated FROM pg_constraint WHERE conrelid='workflow.formation_evidence_roots'::regclass "
                             "AND conname='formation_evidence_producer' AND contype='c'").fetchone()
    if not required <= present or not constraint or not constraint['convalidated']:
        annotations.fail('annotation_build_storage_not_ready')


def require_revision_storage(con):
    row = con.execute("SELECT to_regprocedure('workflow.annotation_pending_objects(text)') AS name, "
        "(SELECT count(*) FROM pg_trigger WHERE tgenabled IN ('O','A') AND "
        "((tgrelid='workflow.annotation_seals'::regclass AND tgname='guard_annotation_revision_basis' AND tgdeferrable AND tginitdeferred) "
        "OR (tgrelid='workflow.annotation_heads'::regclass AND tgname='guard_annotation_current_input' AND tgdeferrable AND tginitdeferred) "
        "OR (tgrelid='workflow.formation_evidence_roots'::regclass AND tgname='guard_annotation_revision_producer') "
        "OR (tgrelid='workflow.publish_authorizations'::regclass AND tgname='guard_annotation_pending_approval'))) AS guards").fetchone()
    if row['name'] is None or row['guards'] != 4:
        annotations.fail('annotation_revision_storage_not_ready')


def _capture(con, snapshot_id, store, actor_id):
    require_storage(con)
    row = con.execute('SELECT s.*,e.payload AS extraction,'
        'workflow.annotation_materialization_context(d) AS context '
        'FROM workflow.annotation_sets s JOIN workflow.documents d USING(snapshot_id) '
        'JOIN workflow.prepared_extraction_versions e ON e.record_hash=s.extraction_hash '
        'WHERE s.snapshot_id=%s', (snapshot_id,)).fetchone()
    if row is None:
        annotations.fail('annotation_source_not_prepared')
    entries = con.execute('SELECT v.annotation_id,v.revision,v.payload,v.payload_hash,v.author_id '
        'FROM workflow.annotation_heads h JOIN workflow.annotation_versions v '
        'USING(snapshot_id,annotation_id,revision) WHERE h.snapshot_id=%s ORDER BY h.position',
        (snapshot_id,)).fetchall()
    basis = {key: row[key] for key in ('snapshot_id', 'working_revision_id', 'extraction_hash',
                                     'source_identity', 'objects_revision', 'normalization', 'generation', 'context')}
    from src.vorming import confirmed_document_structure_v1 as structure
    confirmation = structure.read(con, snapshot_id)
    if confirmation is not None:
        basis[structure.KEY] = confirmation
    current_round = document_check.read(con, snapshot_id)
    if current_round is not None:
        basis[document_check.KEY] = document_check.capture(con, snapshot_id, current_round)
    from src.vorming.source_accountability_v1 import CONTAINERS_VERSION
    basis.update(version=MODE, source_accountability_version=CONTAINERS_VERSION, entries=[{key: entry[key] for key in
                                       ('annotation_id', 'revision', 'payload_hash')} for entry in entries])
    if row['context']['class'] == 'beslisboom':
        from src.vorming.human_annotation_decision_tree_v1 import ROUTE
        if 'tree_source' not in row['extraction']:
            annotations.fail('annotation_representation_stale')
        basis.update(route=ROUTE, tree_source=row['extraction']['tree_source'])
    producer = con.execute('SELECT formation_evidence_id FROM workflow.documents WHERE snapshot_id=%s', (snapshot_id,)).fetchone()['formation_evidence_id']
    if producer:
        require_revision_storage(con)
        from src.review.revision_workflow import current_revisions
        history = [r['payload'] for r in con.execute('SELECT payload FROM workflow.document_objects WHERE snapshot_id=%s ORDER BY position', (snapshot_id,)).fetchall()]
        row['objects_revision'] = store.revision_for_rows(history)
        basis.update(objects_revision=row['objects_revision'], revision_basis={
            'version': 'human-annotation-revision-v1', 'proof_id': producer, 'actor_id': actor_id,
            'objects': current_revisions(history, snapshot_id=snapshot_id)})
    return row, entries, {**basis, 'overview_hash': stable_hash(basis)}


def latest_build(connection, snapshot_id):
    """Project the existing durable build command; never start or change a build."""
    active = connection.execute("SELECT a.attempt_id,a.payload->>'state' AS state FROM workflow.annotation_build_commands c "
        "JOIN workflow.processing_attempts a ON a.attempt_id=c.attempt_id WHERE c.snapshot_id=%s "
        "ORDER BY a.started_at DESC,a.attempt_id DESC LIMIT 1", (snapshot_id,)).fetchone()
    return dict(active) if active else None


def overview(console, *, actor_id, snapshot_id, include_coverage=False):
    envelope = console._envelope(snapshot_id)
    annotations.authorize(console, actor_id, envelope)
    with console.workflow_document_store._connect() as con:
        con.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        row, entries, basis = _capture(con, snapshot_id, console.workflow_document_store, actor_id)
        active = latest_build(con, snapshot_id)
        if 'tree_source' not in basis:
            history, pending = annotations._overview_objects(con, snapshot_id)
    fragments = stored_extraction({**row['source_identity'], 'prepared_source_extraction': row['extraction']})
    if fragments is None or row['extraction']['record_hash'] != row['extraction_hash']:
        annotations.fail('annotation_representation_stale')
    if 'tree_source' in basis:
        view = annotations.overview(console, actor_id=actor_id, snapshot_id=snapshot_id)
        if view['generation'] != basis['generation']:
            annotations.fail('annotation_overview_stale')
        return {**view, 'overview_hash': basis['overview_hash'], 'current_build': active,
                'materialization_context': basis['context'], 'document_round': None,
                'inspection': {'findings': []}, 'already_built': bool(row['current_seal_id'] and active and active['state'] == 'succeeded'),
                'can_finalize': len(entries) == 1 and view['objects_revision'] == row['objects_revision']
                    and (not active or active['state'] != 'running') and not (row['current_seal_id'] and active and active['state'] == 'succeeded')}
    from src.vorming.prepared_source_views_v1 import prepare
    source_fragments = fragments
    fragments = prepare(fragments).fragments
    from src.vorming import confirmed_document_structure_v1 as structure
    check_input = basis.get(document_check.KEY)
    inspection = inspect_for_overview(entries, fragments=fragments,
                                      confirmed_headings=structure.anchors(basis.get(structure.KEY)),
                                      allow_unselected=True)
    if not any(row['payload']['status'] == 'ready' and row['payload'].get('disposition') is None
               for row in entries):
        inspection['findings'].append({'annotation_id': None, 'code': 'annotation_knowledge_required'})
    if check_input is None:
        inspection['findings'].append({'annotation_id': None, 'code': 'annotation_document_round_required'})
    else:
        inspection['findings'].extend(document_check.findings(check_input, basis.get(structure.KEY), entries, fragments))
    from src.vorming import annotation_section_coverage_v1 as coverage
    capture = {'generation': basis['generation'], 'entries': entries, structure.KEY: basis.get(structure.KEY),
               coverage.KEY: check_input}
    view = annotations.project_overview(console, envelope, row, source_fragments, capture, history, pending,
                                        include_coverage=include_coverage)
    if structure.KEY not in basis:
        inspection['findings'].append({'annotation_id': None, 'code': 'annotation_structure_confirmation_required'})
    from src.review.knowledge_route_v1 import build_is_current
    already_built = (active and active['state'] == 'succeeded'
                     and build_is_current(view['entries'], view['object_bindings']))
    return {**view, 'title': basis['context']['title'], 'overview_hash': basis['overview_hash'],
            'document_round': check_input['round'] if check_input else None,
            'already_built': bool(already_built), 'materialization_context': basis['context'],
            'inspection': inspection, 'current_build': dict(active) if active else None,
            'can_finalize': not already_built and not inspection['findings'] and view['objects_revision'] == row['objects_revision']
                and (not active or active['state'] != 'running')}


def correction_state(console, snapshot_id, object_id):
    """Return whether a saved correction is waiting for or undergoing a build."""
    return correction_status(console, snapshot_id, object_id)[0]


def correction_status(console, snapshot_id, object_id):
    """Read-only status and any open recovery for this exact object."""
    from src.vorming.human_annotation_recovery_v1 import pending

    with console.workflow_document_store._connect() as con:
        con.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        if con.execute("SELECT to_regprocedure('workflow.annotation_pending_objects(text)') AS name").fetchone()['name'] is None:
            return None, None
        if not con.execute('SELECT 1 FROM workflow.annotation_pending_objects(%s) WHERE object_id=%s',
                           (snapshot_id, object_id)).fetchone():
            return None, None
        active = con.execute("SELECT a.payload->>'state' AS state FROM workflow.annotation_build_commands c "
            "JOIN workflow.processing_attempts a ON a.attempt_id=c.attempt_id WHERE c.snapshot_id=%s "
            "ORDER BY a.started_at DESC,a.attempt_id DESC LIMIT 1", (snapshot_id,)).fetchone()
        if active and active['state'] == 'running':
            return 'building', None
        recovery = next((row for row in pending(con, [snapshot_id])
                         if row['finding']['object_id'] == object_id), None)
        return 'saved', recovery


def finalize(console, *, actor_id, snapshot_id, command_id, overview_hash,
             expected_generation, expected_revision):
    if (not isinstance(command_id, str) or not 1 <= len(command_id) <= 128
            or type(expected_generation) is not int or expected_generation < 0
            or not isinstance(expected_revision, str)):
        annotations.fail('annotation_command_invalid')
    request_hash = stable_hash({'actor_id': actor_id, 'overview_hash': overview_hash,
                               'generation': expected_generation, 'objects_revision': expected_revision})
    # A successful command remains idempotent after its object frontier moved.
    # Authorization is rechecked, never inferred from possession of a receipt.
    annotations.authorize(console, actor_id, console._envelope(snapshot_id))
    def issued_receipt(con):
        receipt = con.execute('SELECT request_hash,result FROM workflow.annotation_build_commands '
            'WHERE snapshot_id=%s AND command_id=%s', (snapshot_id, command_id)).fetchone()
        if receipt:
            if receipt['request_hash'] != request_hash:
                annotations.fail('annotation_command_conflict')
            return receipt['result']
        return None

    with console.workflow_document_store._connect() as con:
        require_storage(con)
        receipt = issued_receipt(con)
    if receipt:
        return receipt
    view = overview(console, actor_id=actor_id, snapshot_id=snapshot_id)
    if not view['can_finalize']:
        # Another request may have reserved this exact command during the overview read.
        with console.workflow_document_store._connect() as con:
            receipt = issued_receipt(con)
        if receipt:
            return receipt
        if view['current_build'] and view['current_build']['state'] == 'running':
            annotations.fail('processing_attempt_in_progress')
        annotations.fail('annotation_document_incomplete')
    with console._store_write_lock(), workflow_transaction(console.workflow_document_store) as con:
        annotations._locked(console, con, actor_id, snapshot_id)
        con.execute('SELECT snapshot_id FROM workflow.annotation_sets WHERE snapshot_id=%s FOR UPDATE', (snapshot_id,))
        row, _, basis = _capture(con, snapshot_id, console.workflow_document_store, actor_id)
        receipt = issued_receipt(con)
        if receipt:
            return receipt
        # Native discovery owns the durable stop and its recovery evidence,
        # including expiry between the preflight and this document lock.
        if (active := latest_build(con, snapshot_id)) and active['state'] == 'running':
            annotations.fail('processing_attempt_in_progress')
        if 'tree_source' not in basis and (basis.get(document_check.KEY, {}).get('round', {}).get('phase') != 'checking'
                or 'confirmed_document_structure' not in basis):
            annotations.fail('annotation_document_incomplete')
        if (basis['overview_hash'] != overview_hash or view['overview_hash'] != overview_hash
                or row['generation'] != expected_generation
                or row['objects_revision'] != expected_revision
                or console.workflow_document_store.objects_revision(snapshot_id) != expected_revision):
            annotations.fail('annotation_overview_stale')
        seal_id = stable_hash(basis)
        con.execute('INSERT INTO workflow.annotation_seals(seal_id,snapshot_id,extraction_hash,generation,'
            'overview_hash,payload,payload_text,created_by) VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s,%s) '
            'ON CONFLICT(seal_id) DO NOTHING', (seal_id, snapshot_id, row['extraction_hash'], row['generation'],
                overview_hash, encoded(basis), encoded(basis), actor_id))
        if row['current_seal_id'] != seal_id:
            con.execute('UPDATE workflow.annotation_sets SET current_seal_id=%s WHERE snapshot_id=%s', (seal_id, snapshot_id))
        envelope = deepcopy(console._processing_command_envelope(snapshot_id, command_id=command_id))
        from src.workflows.formation_task_store_v1 import FormationTaskStore
        # Preserve exact terminal inline history before its representation is
        # moved by the existing document writer, never reopen old model work.
        FormationTaskStore.save_attempts(con, snapshot_id, envelope.get('processing_attempts') or [])
        envelope['processing_storage'] = 'task-v1'
        from src.vorming.processing_retry_v1 import reserve, now
        attempt, fresh = reserve(envelope, command_id=command_id, actor_id=actor_id, revision=expected_revision,
            clock=now(), limits=console._processing_limits(), kind='human_annotation_build', annotation_seal_id=seal_id)
        if not fresh:
            annotations.fail('annotation_command_conflict')
        attempt['dispatch'] = {'version': 'source-dispatch-v2', 'state': 'pending'}
        result = {'seal_id': seal_id, 'attempt_id': attempt['attempt_id'], 'generation': row['generation'],
                  'overview_hash': overview_hash}
        console._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
        con.execute('INSERT INTO workflow.annotation_build_commands(snapshot_id,command_id,actor_id,request_hash,'
            'seal_id,attempt_id,result) VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb)',
            (snapshot_id, command_id, actor_id, request_hash, seal_id, attempt['attempt_id'], encoded(result)))
    return result


def execute(console, *, actor_id, snapshot_id, attempt, deadline):
    """Existing claimed delivery, source/proof preparation, one bundle commit."""
    import time
    from src.workflows.formation_task_store_v1 import FormationTaskStore
    from src.workflows.formation_evidence_v1 import human_capture
    from src.vorming.worker_handover_v1 import locked, validate
    from src.vorming.processing_retry_v1 import finish
    from src.vorming.human_annotation_recovery_v1 import build_step
    store = FormationTaskStore(console.workflow_document_store)
    envelope = deepcopy(console._processing_command_envelope(snapshot_id, attempt_id=attempt['attempt_id']))
    with build_step(2):
        console._verified_source_bytes(envelope)
        with console.workflow_document_store._connect() as con:
            _, seal, entries, _ = human_capture(con, snapshot_id, attempt['attempt_id'])
        extraction = store.retained_extraction(envelope, seal['extraction_hash'])
        fragments = stored_extraction({**envelope, 'prepared_source_extraction': extraction})
        from src.vorming.prepared_source_views_v1 import prepare
        source_ref = store.publish_review_source(store.prepare_review_source(
            {'snapshot_id': snapshot_id, 'extraction_hash': seal['extraction_hash']}, prepare(fragments).payload))
    with locked(console, snapshot_id, attempt['attempt_id']) as (con, document, row, active):
        validate(console, con, document, row, active)
        if active['dispatch'].get('token') != attempt['dispatch']['token']:
            annotations.fail('processing_command_conflict')
        active.setdefault('diagnostic', {})['review_source_ref'] = source_ref
    with build_step(3):
        prepared = store.prepare_formation_evidence(envelope, attempt_id=attempt['attempt_id'])
        proof_ref = store.publish_formation_evidence(envelope, prepared)
    import json
    objects = [json.loads(payload) for role, _, _, payload in prepared.members if role == 'result']
    if seal.get('revision_basis'):
        from src.review.revision_workflow import with_current_revision, knowledge_revision
        rows = console._load_objects(snapshot_id, remember=False)
        # A tree's route review revises its document row; that history is immutable too.
        tree = 'tree_source' in seal
        history = [deepcopy(r) for r in rows if knowledge_revision(r) or (tree and r.get('object_type') == 'document')]
        for obj in objects:
            history = with_current_revision(history, obj)
        objects = history
    with locked(console, snapshot_id, attempt['attempt_id']) as (con, document, row, active):
        validate(console, con, document, row, active)
        if active['dispatch'].get('token') != attempt['dispatch']['token']:
            annotations.fail('processing_command_conflict')
        active['diagnostic'].update(formation_evidence_ref=proof_ref,
            final_validation={'version': 3, 'stage': 'sealed', 'formation_evidence_ref': proof_ref})
    prepared_envelope = deepcopy(console._processing_command_envelope(snapshot_id, attempt_id=attempt['attempt_id']))
    if '_document_inputs' in prepared_envelope:
        prepared_envelope.pop('quality_processing_runs', None)
    prepared_envelope.update(prepared_source_extraction=extraction, human_formation_ref=proof_ref,
        state='captured_not_published', publication_eligibility='eligible_for_transform_and_review'
            if envelope.get('immutable_storage_locator') else 'blocked_pending_immutable_storage')
    if 'tree_source' in seal:
        from src.vorming.human_annotation_decision_tree_v1 import build_graph
        _, graph_fields = build_graph(seal, entries, fragments)
        if graph_fields.get('decision_graph') and seal.get('revision_basis'):
            from src.review.revision_workflow import current_revisions
            versions = {obj['object_id']: obj['object_version'] for obj in current_revisions(objects, snapshot_id=snapshot_id)}
            for node in graph_fields['decision_graph']['nodes']:
                node['object_version'] = versions[node['object_id']]
        prepared_envelope.update(graph_fields)
    prepared_envelope.pop('processing_blocker', None)
    if prepared_envelope.get('replaces_snapshot_id'):
        prepared_envelope['object_diff'] = console._diff_objects(
            console.snapshot_objects(prepared_envelope['replaces_snapshot_id']), objects)
    from src.settings.quality_evidence_v1 import record_processing
    record_processing(prepared_envelope, objects, fragments=fragments, replay=None, started_at=attempt['started_at'])
    prepared_envelope['quality_processing_runs'][-1].update(
        attempt_id=attempt['attempt_id'], execution=MODE, annotation_seal_id=attempt['annotation_seal_id'])
    from src.workflows.review_card_inputs_postgres_v1 import prepare_activation
    with build_step(4):
        review_preparation = prepare_activation(console.workflow_document_store, prepared_envelope, objects, fragments)
        if '_document_inputs' in prepared_envelope:
            prepared_envelope = console.workflow_document_store.prepare_producer_inputs(prepared_envelope)
    with build_step(4), console._reprocessing_transaction(snapshot_id):
        annotations.authorize(console, actor_id, console._envelope(snapshot_id))
        console._assert_source_work_unchanged(envelope, seal['objects_revision'], 'published_objects_must_not_be_rewritten')
        if envelope.get('successor_guard'):
            from src.review.decision_successor_v1 import assert_parent_current
            assert_parent_current(console, envelope)
        if time.monotonic() >= deadline:
            annotations.fail('processing_attempt_expired')
        from src.vorming.processing_retry_v1 import assert_active, now
        current = console._processing_command_envelope(snapshot_id, attempt_id=attempt['attempt_id'])
        active = assert_active(current, attempt['attempt_id'], now())
        if active['dispatch'].get('token') != attempt['dispatch']['token']:
            annotations.fail('processing_command_conflict')
        from src.vorming.attempt_diagnostics_v1 import merge_diagnostics
        merge_diagnostics(prepared_envelope, current)
        finish(prepared_envelope, attempt['attempt_id'], state='succeeded')
        bindings = console.object_review_bindings(snapshot_id) if seal.get('revision_basis') else []
        def record_revisions():
            from src.review.review_ledger import append_event
            from src.review.revision_workflow import current_revisions
            prior = {obj['object_id']: obj for obj in (seal.get('revision_basis') or {}).get('objects', [])}
            for obj in current_revisions(objects, snapshot_id=snapshot_id):
                previous = prior.get(obj['object_id'])
                if previous and previous['object_version'] != obj['object_version']:
                    append_event(console._ledger_path, event_type='revision_created', object_id=obj['object_id'],
                        object_version=obj['object_version'], actor=actor_id,
                        details={'snapshot_id': snapshot_id, 'previous_object_version': previous['object_version'],
                            'reason': 'human annotation correction', 'annotation_seal_id': attempt['annotation_seal_id'],
                            'formation_evidence_ref': proof_ref, 'annotation': obj['metadata'].get('human_annotation')})
        console._commit_prepared_store(objects=(snapshot_id, objects), envelopes={snapshot_id: prepared_envelope},
            bindings={snapshot_id: bindings}, expected_revision=seal['objects_revision'],
            review_card_preparation=review_preparation, formation_activation_ref=proof_ref, ledger_fn=record_revisions)
    return console._receipt(console._envelope(snapshot_id))
