"""Check the PostgreSQL safeguards required by annotation input and builds."""

from src.vorming.human_annotation_contract_v1 import fail


def round_storage_available(con):
    return con.execute("SELECT to_regclass('workflow.annotation_round_events') AS name").fetchone()['name'] is not None


def require_input_storage(con, *, document_context=False):
    """New input is safe only with its actual enabled native rollback fences."""
    row = con.execute(
        "SELECT count(*) AS n FROM pg_catalog.pg_trigger t "
        "JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='workflow' AND t.tgenabled IN ('O','A') "
        "AND t.tgdeferrable AND t.tginitdeferred "
        "AND t.tgfoid=to_regprocedure('workflow.guard_annotation_input_transition()') "
        "AND ((c.relname='annotation_versions' AND t.tgname='guard_annotation_input_transition') "
        "OR (c.relname='annotation_heads' AND t.tgname='guard_annotation_head_transition'))"
    ).fetchone()
    if row['n'] != 2:
        fail('annotation_input_storage_not_ready')
    if document_context:
        guards = con.execute(
            "SELECT count(*) AS n FROM pg_catalog.pg_trigger WHERE "
            "tgrelid=to_regclass('workflow.annotation_document_context') AND tgenabled IN ('O','A') "
            "AND ((tgname='guard_document_context_insert' "
            "AND tgfoid=to_regprocedure('workflow.guard_document_context_source()')) "
            "OR (tgname='guard_document_context_history' "
            "AND tgfoid=to_regprocedure('workflow.guard_annotation_history()')))"
        ).fetchone()
        if guards['n'] != 2:
            fail('annotation_input_storage_not_ready')


def require_storage(con):
    if con.execute("SELECT to_regclass('workflow.annotation_seals') AS name").fetchone()['name'] is None:
        fail('annotation_build_storage_not_ready')
    require_input_storage(con)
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
    if round_storage_available(con):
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
        fail('annotation_build_storage_not_ready')


def require_revision_storage(con):
    row = con.execute("SELECT to_regprocedure('workflow.annotation_pending_objects(text)') AS name, "
        "(SELECT count(*) FROM pg_trigger WHERE tgenabled IN ('O','A') AND "
        "((tgrelid='workflow.annotation_seals'::regclass AND tgname='guard_annotation_revision_basis' AND tgdeferrable AND tginitdeferred) "
        "OR (tgrelid='workflow.annotation_heads'::regclass AND tgname='guard_annotation_current_input' AND tgdeferrable AND tginitdeferred) "
        "OR (tgrelid='workflow.formation_evidence_roots'::regclass AND tgname='guard_annotation_revision_producer') "
        "OR (tgrelid='workflow.publish_authorizations'::regclass AND tgname='guard_annotation_pending_approval'))) AS guards").fetchone()
    if row['name'] is None or row['guards'] != 4:
        fail('annotation_revision_storage_not_ready')
