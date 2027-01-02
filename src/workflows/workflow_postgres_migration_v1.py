"""Controlled application and verification of the registered workflow migrations."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from azure.identity import DefaultAzureCredential

from src.azure_postgres_credential_v1 import azure_postgres_tls_options
from src.publication.canonical_publication_postgres_v1 import AZURE_POSTGRES_SCOPE


MIGRATION_NAMES = (
    "002_workflow_schema.sql",
    "003_workflow_document_envelope_payload.sql",
    "004_workflow_review_authority.sql",
    "005_workflow_remaining_authority.sql",
    "006_workflow_authorization_payload.sql",
    "008_workflow_lifecycle_identity.sql",
    "009_console_hotpath_indexes.sql",
    "011_workflow_audit_retention.sql",
    "012_console_entra_identity.sql",
    "013_quality_measurements.sql",
    "014_route_comparisons.sql",
    "015_historical_accounts.sql",
    "016_workflow_topic_identity.sql",
    "018_publication_refusal_audit.sql",
    "019_view_checks.sql",
    "020_source_selection_summary.sql",
    "021_formation_task_records.sql",
    "022_formation_task_plans.sql",
    "023_formation_source_views.sql",
    "024_review_dependency_lookup.sql",
    "025_review_interaction_identity_lookup.sql",
    "026_review_source_records.sql",
    "028_processing_archives.sql",
    "029_formation_evidence.sql",
    "030_operational_document_inputs.sql",
    "031_review_dependency_keys.sql",
    "032_object_revision_frontiers.sql",
    "033_statement_object_generation.sql",
    "034_human_annotations.sql",
    "035_annotation_meaning_input.sql",
    "036_human_annotation_build.sql",
    "037_human_annotation_revisions.sql",
    "038_prose_transitions.sql",
    "039_test_document_deletion.sql",
    "040_attempt_index_document_cascade.sql",
    "041_annotation_source_preparation.sql",
    "042_retire_essential_relationships.sql",
    "043_annotation_structure_confirmation.sql",
    "044_annotation_section_coverage.sql",
    "045_annotation_document_check.sql",
    "046_decision_tree_annotation_seals.sql",
    "047_document_input_human_formation_pin.sql",
    "048_annotation_editor_lookup.sql",
    "049_source_summary_replay.sql",
    "050_annotation_document_context.sql",
    "051_native_document_envelope.sql",
    "052_operational_document_triggers.sql",
)
REQUIRED_TRIGGERS = frozenset({
    ("documents", "guard_processing_storage"),
    ("documents", "refuse_inline_document_insert"),
    ("annotation_document_context", "guard_document_context_insert"),
    ("annotation_document_context", "guard_document_context_history"),
    ("annotation_round_events", "guard_annotation_round_history"),
    ("annotation_seals", "guard_annotation_document_check_seal"),
    ("processing_attempts", "guard_annotation_document_check_attempt"),
    ("annotation_structure_confirmations", "guard_annotation_structure_insert"),
    ("annotation_structure_confirmations", "guard_annotation_structure_history"),
    ("annotation_seals", "guard_annotation_structure_seal"),
    ("processing_attempts", "guard_annotation_source_attempt"),
    ("view_checks", "refuse_deleted_test_view_check"),
    ("publication_refusals", "refuse_deleted_test_publication_refusal"),
    ("review_events", "guard_test_deletion_ledger"),
    ("public.source_snapshots", "refuse_deleted_test_source"),
    ("documents", "refuse_deleted_test_document"),
    ("test_document_deletions", "guard_test_deletion_history"),
    ("deleted_test_snapshots", "guard_deleted_test_snapshot_history"),
    ("documents", "guard_prose_transition_document"),
    ("document_inputs", "guard_prose_transition_inputs"),
    ("processing_attempts", "guard_prose_transition_attempt"),
})
REQUIRED_TABLES = frozenset(
    {
        "test_document_deletions", "deleted_test_snapshots",
        "annotation_sets", "annotation_versions", "annotation_heads", "annotation_commands",
        "annotation_structure_confirmations", "annotation_section_coverage", "annotation_round_events",
        "annotation_document_context", "annotation_seals", "annotation_build_commands",
        "document_inputs", "document_processing_records", "processing_archive_inputs",
        "object_revision_frontiers",
        "processing_archive_input_members", "processing_attempt_inputs",
        "accounts",
        "sessions",
        "documents",
        "topics",
        "document_reviewers",
        "document_objects",
        "review_events",
        "publish_authorizations",
        "audit_records",
        "audit_secrets",
        "entra_identities",
        "entra_sessions",
        "entra_flows",
        "route_comparisons",
        "publication_refusals",
        "source_read_roots", "source_read_fragments", "source_read_blocks", "source_read_block_fragments",
    }
)
REFUSAL_COLUMNS = (
    "refusal_id", "recorded_at", "snapshot_id", "object_version", "actor", "verdict",
    "reason_codes", "revision_sha256", "dedup_key", "schema_version",
)
# Named constraints the runtime depends on (ON CONFLICT (dedup_key) needs the UNIQUE).
# (table, name, contype, columns): ON CONFLICT (dedup_key) needs UNIQUE(dedup_key) on exactly this
# table; a same-named constraint elsewhere, a non-unique one or other columns MAG NIET pass (4291505169).
REQUIRED_CONSTRAINTS = frozenset({
    ("document_objects", "require_human_annotation_binding", "t", ()),
    ("annotation_build_commands", "guard_annotation_build_receipt", "t", ()),
    ("processing_attempts", "require_annotation_build_receipt", "t", ()),
    ("formation_evidence_roots", "formation_evidence_producer", "c", ("context_id", "header", "annotation_seal_id")),
    ("annotation_versions", "guard_annotation_input_transition", "t", ()),
    ("annotation_heads", "guard_annotation_head_transition", "t", ()),
    ("publication_refusals", "publication_refusals_dedup_key_uniq", "u", ("dedup_key",)),
    ("object_revision_frontiers", "object_revision_frontiers_pkey", "p", ("snapshot_id", "object_id")),
    ("document_objects", "workflow_object_revision_frontier_fk", "f", ("snapshot_id", "object_id")),
})
REQUIRED_COLUMNS = frozenset(
    {
        ("annotation_sets", "current_seal_id"),
        ("formation_evidence_roots", "annotation_seal_id"),
        ("documents", "document_storage_version"),
        ("document_objects", "review_dependency_keys"),
        ("object_revision_frontiers", "mutation_epoch"),
        ("object_revision_frontiers", "certificate"),
        ("object_revision_frontiers", "certificate_hash"),
        ("document_inputs", "refs"),
        ("processing_attempt_inputs", "record_version"),
        ("documents", "review_source_ref"),
        ("documents", "review_read_envelope"),
        *(("publication_refusals", column) for column in REFUSAL_COLUMNS),
        ("accounts", "retirement"),
        ("documents", "envelope_payload"),
        ("documents", "logical_document_id"),
        ("documents", "working_revision_id"),
        ("documents", "working_revision_number"),
        ("documents", "topic_id"),
        ("topics", "identity_key"),
        ("topics", "display_name"),
        ("document_objects", "position"),
        ("review_events", "actor_text"),
        ("review_events", "event_payload"),
        ("publish_authorizations", "position"),
        ("publish_authorizations", "authorization_payload"),
        ("audit_records", "retention_state"),
    }
)

# Least privileges the console runtime uses per table created by a registered migration
# (#930). `GRANT ... ON ALL TABLES` misses later tables, so verify checks these explicitly.
_S, _I, _U, _D = "SELECT", "INSERT", "UPDATE", "DELETE"
RUNTIME_TABLE_PRIVILEGES = {
    "test_document_deletions": (_S, _I),
    "deleted_test_snapshots": (_S, _I),
    "annotation_seals": (_S, _I),
    "annotation_build_commands": (_S, _I),
    "annotation_sets": (_S, _I, _U),
    "annotation_document_context": (_S, _I),
    "annotation_structure_confirmations": (_S, _I),
    "annotation_section_coverage": (_S, _I, _U),
    "annotation_round_events": (_S, _I),
    "annotation_versions": (_S, _I),
    "annotation_heads": (_S, _I, _U),
    "annotation_commands": (_S, _I),
    "accounts": (_S, _I, _U),
    "sessions": (_S, _I, _U, _D),
    "documents": (_S, _I, _U, _D),
    "topics": (_S, _I),
    "document_reviewers": (_S, _I, _D),
    "document_objects": (_S, _I, _U, _D),
    "object_revision_frontiers": (_S, _I, _U),
    "review_events": (_S, _I, _U),
    "publish_authorizations": (_S, _I, _U, _D),
    "audit_records": (_S, _I, _U, _D),
    "audit_secrets": (_S, _I, _U),
    "entra_identities": (_S, _I, _U),
    "entra_sessions": (_S, _I),
    "entra_flows": (_S, _I, _D),
    "quality_measurements": (_S, _I, _U),
    "route_comparisons": (_S,),
    "publication_refusals": (_S, _I, _D),
    "view_checks": (_S, _I, _U),
    "processing_attempts": (_S, _I, _U),
    "processing_document_summaries": (_S, _I, _U),
    "processing_checkpoints": (_S, _I),
    "prepared_extraction_versions": (_S, _I),
    "formation_inputs": (_S, _I),
    "formation_contexts": (_S, _I, _U),
    "formation_task_results": (_S, _I, _U),
    "formation_task_findings": (_S, _I),
    "formation_task_result_history": (_S, _I),
    "formation_task_plans": (_S, _I),
    "formation_source_views": (_S, _I),
    "source_read_roots": (_S, _I, _U),
    "source_read_fragments": (_S, _I),
    "source_read_blocks": (_S, _I),
    "source_read_block_fragments": (_S, _I),
    "processing_archives": (_S, _I),
    "formation_evidence_roots": (_S, _I, _U),
    "formation_evidence_members": (_S, _I),
    "document_inputs": (_S, _I, _U),
    "document_processing_records": (_S, _I, _D),
    "processing_archive_inputs": (_S, _I, _U),
    "processing_archive_input_members": (_S, _I),
    "processing_attempt_inputs": (_S, _I, _U),
}
# Serial sequences the runtime advances on INSERT (identity columns need no grant).
RUNTIME_SEQUENCE_PRIVILEGES = {
    "review_events_event_id_seq": ("USAGE",),
    "publish_authorizations_authorization_id_seq": ("USAGE",),
    "publication_refusals_refusal_id_seq": ("USAGE",),
}
# Only required when the view check is enabled (METIS_VIEW_CHECK_ORIGIN).
VIEW_CHECK_TABLES = frozenset({"view_checks"})
# Tables from migrations applied outside MIGRATION_NAMES (027, compact review cards).
# Checked whenever present: their triggers write them on every document mutation.
OPTIONAL_MIGRATION_TABLES = {"027_review_card_facts.sql": ("review_fact_state", "review_object_facts")}
COMPACT_CARD_MIGRATION = "027_review_card_facts.sql"
# Functions an optional migration creates: any survivor proves it was applied (its triggers
# keep writing the tables), even if the tables are gone. Kept equal to the file by a test.
OPTIONAL_MIGRATION_MARKERS = {COMPACT_CARD_MIGRATION: (
    "review_card_envelope_for", "refresh_review_card_envelope", "review_card_document_change",
    "review_fact_static_input", "review_fact_live_fields", "invalidate_review_object",
    "review_card_object_change", "review_card_truncate",
)}
OPTIONAL_TABLE_PRIVILEGES = {
    "review_fact_state": (_S, _I, _U),
    "review_object_facts": (_S, _I, _U),
}


class WorkflowMigrationError(RuntimeError):
    """Migration target, digest, connectivity, or schema verification failure."""


def migration_paths(root: Path) -> tuple[Path, ...]:
    paths = tuple(root / "db" / "migrations" / name for name in MIGRATION_NAMES)
    missing = [path.name for path in paths if not path.is_file()]
    if missing:
        raise WorkflowMigrationError("workflow_migration_files_missing:" + ",".join(missing))
    return paths


def migration_digest(paths: Iterable[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        data = path.read_bytes()
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


def connect_entra(*, host: str, database: str, user: str, credential: Any | None = None) -> Any:
    if not host.strip() or not database.strip() or not user.strip():
        raise WorkflowMigrationError("workflow_migration_target_incomplete")
    try:
        import psycopg
        from psycopg.rows import dict_row

        token = (credential or DefaultAzureCredential()).get_token(AZURE_POSTGRES_SCOPE).token
        return psycopg.connect(
            host=host,
            dbname=database,
            user=user,
            password=token,
            **azure_postgres_tls_options(),
            connect_timeout=10,
            row_factory=dict_row,
        )
    except WorkflowMigrationError:
        raise
    except Exception as exc:
        raise WorkflowMigrationError("workflow_migration_postgres_unavailable") from exc


def observe_schema(connection: Any) -> dict[str, Any]:
    """Read schema shape and row counts; never expose row contents."""
    try:
        identity = connection.execute(
            "SELECT current_database() AS database, current_user AS user"
        ).fetchone()
        table_rows = connection.execute(
            "SELECT CASE WHEN table_schema='public' THEN 'public.'||table_name ELSE table_name END AS table_name "
            "FROM information_schema.tables WHERE table_type='BASE TABLE' AND "
            "(table_schema='workflow' OR (table_schema='public' AND table_name='source_snapshots'))"
        ).fetchall()
        column_rows = connection.execute(
            "SELECT table_name,column_name FROM information_schema.columns "
            "WHERE table_schema='workflow'"
        ).fetchall()
        constraint_rows = connection.execute(
            "SELECT c.conname AS conname, t.relname AS table_name, c.contype::text AS contype, "
            "ARRAY(SELECT a.attname::text FROM unnest(c.conkey) AS k(attnum) JOIN pg_attribute a "
            "ON a.attrelid = c.conrelid AND a.attnum = k.attnum ORDER BY a.attnum) AS columns "
            "FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
            "WHERE n.nspname='workflow'"
        ).fetchall()
        tables = {str(row["table_name"]) for row in table_rows}
        trigger_rows = connection.execute(
            "SELECT CASE WHEN n.nspname='public' THEN 'public.'||c.relname ELSE c.relname END AS table_name,t.tgname AS trigger_name FROM pg_trigger t "
            "JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE (n.nspname='workflow' OR (n.nspname='public' AND c.relname='source_snapshots')) "
            "AND NOT t.tgisinternal AND t.tgenabled IN ('O','A')"
        ).fetchall()
        columns = {(str(row["table_name"]), str(row["column_name"])) for row in column_rows}
        counts: dict[str, int] = {}
        for table in sorted(REQUIRED_TABLES & tables):
            # Table names are constants from REQUIRED_TABLES, never user input.
            row = connection.execute(f'SELECT count(*) AS count FROM workflow."{table}"').fetchone()
            counts[table] = int(row["count"])
    except Exception as exc:
        raise WorkflowMigrationError("workflow_schema_observation_failed") from exc
    missing_tables = sorted(REQUIRED_TABLES - tables)
    missing_columns = sorted(f"{table}.{column}" for table, column in REQUIRED_COLUMNS - columns)
    present_constraints = {
        (str(row["table_name"]), str(row["conname"]), str(row.get("contype") or ""), tuple(row.get("columns") or ()))
        for row in constraint_rows
    }
    missing_constraints = sorted(spec[1] for spec in REQUIRED_CONSTRAINTS if spec not in present_constraints)
    present_triggers = {(str(row['table_name']), str(row['trigger_name'])) for row in trigger_rows}
    required_triggers = REQUIRED_TRIGGERS
    if 'public.source_snapshots' not in tables:
        required_triggers = required_triggers - {('public.source_snapshots', 'refuse_deleted_test_source')}
    missing_triggers = sorted(f'{table}.{trigger}' for table, trigger in required_triggers - present_triggers)
    return {
        "status": "PASS" if not missing_tables and not missing_columns and not missing_constraints and not missing_triggers else "BLOCKED",
        "missing_triggers": missing_triggers,
        "missing_constraints": missing_constraints,
        "database": str(identity["database"]),
        "database_user": str(identity["user"]),
        "missing_tables": missing_tables,
        "missing_columns": missing_columns,
        "row_counts": counts,
    }


def observe_runtime_privileges(connection: Any, role: str, *, view_check: bool = False,
                               compact_cards: bool = False, test_document_deletion: bool = False,
                               strict: bool = False) -> dict[str, Any]:
    """Report missing runtime grants and the targeted GRANT lines; never grants anything."""
    if not role.strip():
        raise WorkflowMigrationError("workflow_runtime_role_required")
    try:
        login = connection.execute("SELECT rolcanlogin AS ok FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
        if not login:
            return {"status": "BLOCKED", "runtime_role": role, "error": "workflow_runtime_role_missing",
                    "missing_relations": [], "missing_privileges": [], "grants": []}
        tables = {str(row["relname"]): str(row["relkind"]) for row in connection.execute(
            "SELECT c.relname, c.relkind::text AS relkind FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname='workflow' AND c.relkind IN ('r','S')"
        ).fetchall()}
        missing: list[str] = []
        grants: list[str] = []
        if not login["ok"]:
            missing.append("role:LOGIN")
            grants.append(f'ALTER ROLE "{role}" LOGIN;')
        absent: list[str] = []
        checks = [(name, privs, "r") for name, privs in RUNTIME_TABLE_PRIVILEGES.items()
                  if view_check or name not in VIEW_CHECK_TABLES]
        checks += [(name, privs, "S") for name, privs in RUNTIME_SEQUENCE_PRIVILEGES.items()]
        for migration, optional in OPTIONAL_MIGRATION_TABLES.items():
            # Partly installed counts as installed; compact cards (CONSOLE_REVIEW_CARD_READS) require 027.
            applied = connection.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname='workflow' AND p.proname = ANY(%s)) AS ok",
                (list(OPTIONAL_MIGRATION_MARKERS.get(migration, ())),)).fetchone()["ok"]
            if (applied or any(name in tables for name in optional)
                    or (compact_cards and migration == COMPACT_CARD_MIGRATION)):
                checks += [(name, OPTIONAL_TABLE_PRIVILEGES[name], "r") for name in optional]
        # Every non-trigger function in the schema: the runtime and the triggers call them
        # as the invoker, and nested calls need EXECUTE too. Derived, never a list to maintain.
        for row in connection.execute(
                "SELECT p.oid::regprocedure::text AS signature FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname='workflow' AND p.prorettype <> 'trigger'::regtype ORDER BY 1").fetchall():
            signature = str(row["signature"])
            if not connection.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE') AS ok",
                                      (role, signature)).fetchone()["ok"]:
                missing.append(f"{signature.removeprefix('workflow.')}:EXECUTE")
                grants.append(f'GRANT EXECUTE ON FUNCTION {signature} TO "{role}";')
        database = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if not connection.execute("SELECT has_database_privilege(%s, current_database(), 'CONNECT') AS ok",
                                  (role,)).fetchone()["ok"]:
            missing.append(f"database {database}:CONNECT")
            grants.append(f'GRANT CONNECT ON DATABASE "{database}" TO "{role}";')
        if not connection.execute("SELECT has_schema_privilege(%s, 'workflow', 'USAGE') AS ok",
                                  (role,)).fetchone()["ok"]:
            missing.append("schema workflow:USAGE")
            grants.append(f'GRANT USAGE ON SCHEMA workflow TO "{role}";')
        for name, privileges, kind in sorted(checks):
            if tables.get(name) != kind:
                absent.append(name)  # Not every registered table is in REQUIRED_TABLES.
                continue
            function = "has_table_privilege" if kind == "r" else "has_sequence_privilege"
            lacking = [p for p in privileges if not connection.execute(
                f"SELECT {function}(%s, %s, %s) AS ok", (role, f"workflow.{name}", p)).fetchone()["ok"]]
            if lacking:
                missing += [f"{name}:{p}" for p in lacking]
                target = f"workflow.{name}" if kind == "r" else f"SEQUENCE workflow.{name}"
                grants.append(f'GRANT {", ".join(lacking)} ON {target} TO "{role}";')
        if test_document_deletion:
            from src.documents.test_document_deletion_v1 import DELETE_PRIVILEGES
            for relation, privileges in DELETE_PRIVILEGES.items():
                lacking = [p for p in privileges if not connection.execute(
                    'SELECT has_table_privilege(%s,%s,%s) AS ok',
                    (role,relation,p)).fetchone()['ok']]
                if lacking:
                    missing.extend(relation+':'+p for p in lacking)
                    grants.append(f'GRANT {", ".join(lacking)} ON {relation} TO "{role}";')
        strict_report = _observe_runtime_authority(connection, role, tables) if strict else {}
    except Exception as exc:
        raise WorkflowMigrationError("workflow_runtime_privilege_observation_failed") from exc
    unsafe = strict_report.get('excess_privileges') or strict_report.get('unsafe_role_attributes')
    return {"status": "PASS" if not missing and not absent and not unsafe else "BLOCKED", "runtime_role": role,
            "missing_relations": absent, "missing_privileges": missing, "grants": grants, **strict_report}


def _observe_runtime_authority(connection: Any, role: str, tables: dict[str, str]) -> dict[str, Any]:
    """Inspect one reviewed prohibition and role authority; not a full ACL audit.

    Minimum privilege expectations are deliberately not maxima. PostgreSQL
    evaluates effective rights (including PUBLIC and inheritance); inspecting
    reachable SET ROLE targets also covers non-inherited membership paths.
    """
    reachable = connection.execute(
        "SELECT oid,rolname,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication FROM pg_roles "
        "WHERE rolname=%s OR pg_has_role(%s,oid,'SET') ORDER BY rolname", (role, role)
    ).fetchall()
    excess: list[dict[str, str]] = []
    unsafe: list[dict[str, str]] = []
    relation = 'workflow.publication_refusals'
    for candidate in reachable:
        name = str(candidate['rolname'])
        for column, attribute in [('rolsuper', 'SUPERUSER'), ('rolbypassrls', 'BYPASSRLS'),
                                  ('rolcreaterole', 'CREATEROLE'), ('rolcreatedb', 'CREATEDB'),
                                  ('rolreplication', 'REPLICATION')]:
            if candidate[column]:
                unsafe.append({'role': name, 'attribute': attribute})
        memberships = connection.execute(
            "SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid "
            "WHERE m.member=%s AND m.admin_option ORDER BY r.rolname", (candidate['oid'],)
        ).fetchall()
        unsafe.extend({'role': name, 'attribute': 'ROLE_ADMIN', 'target_role': str(row['rolname'])}
                      for row in memberships)
        if connection.execute("SELECT has_schema_privilege(%s,'workflow','CREATE') AS ok", (name,)).fetchone()['ok']:
            unsafe.append({'role': name, 'attribute': 'SCHEMA_CREATE', 'schema': 'workflow'})
        if tables.get('publication_refusals') == 'r' and connection.execute(
            "SELECT has_table_privilege(%s,%s,'UPDATE') OR "
            "has_any_column_privilege(%s,%s,'UPDATE') AS ok", (name, relation, name, relation)
        ).fetchone()['ok']:
            excess.append({'role': name, 'relation': relation, 'privilege': 'UPDATE',
                           'source': 'effective' if name == role else 'reachable_set_role'})
        # Ownership conveys DDL authority and can bypass an otherwise narrow ACL.
        # USAGE catches inherited ownership membership, including nested roles.
        owners = connection.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='workflow' AND c.relkind IN ('r','p','S','v','m','f') "
            "AND pg_has_role(%s,c.relowner,'USAGE') ORDER BY c.relname", (name,)
        ).fetchall()
        unsafe.extend({'role': name, 'attribute': 'RELATION_OWNER',
                       'relation': 'workflow.' + str(row['relname'])} for row in owners)
    return {
        'inspection_scope': [relation + ':UPDATE', 'workflow:role_authority'],
        'least_privilege_complete': False,
        'unassessed_relations': sorted('workflow.' + table for table, kind in tables.items() if kind == 'r'),
        'excess_privileges': excess,
        'unsafe_role_attributes': unsafe,
        'observed_at': datetime.now(timezone.utc).isoformat(),
    }


def apply_migrations(
    connection: Any,
    *,
    paths: tuple[Path, ...],
    expected_digest: str,
    lock_timeout_ms: int = 5000,
) -> dict[str, Any]:
    if type(lock_timeout_ms) is not int or not 0 < lock_timeout_ms <= 2147483647:
        raise WorkflowMigrationError('workflow_migration_lock_timeout_invalid')
    actual_digest = migration_digest(paths)
    if expected_digest != actual_digest:
        raise WorkflowMigrationError("workflow_migration_digest_mismatch")
    applied: list[str] = []
    try:
        for path in paths:
            with connection.transaction():
                previous_timeout = connection.execute('SHOW lock_timeout').fetchone()['lock_timeout']
                connection.execute("SELECT set_config('lock_timeout', %s, true)", (f'{lock_timeout_ms}ms',))
                connection.execute(path.read_text(encoding="utf-8"))
                # A caller-owned transaction makes this block a savepoint.
                # RELEASE preserves SET LOCAL, so restore it explicitly on success.
                # Failure rolls it back with the transaction/savepoint itself.
                connection.execute("SELECT set_config('lock_timeout', %s, true)", (previous_timeout,))
            applied.append(path.name)
    except Exception as exc:
        raise WorkflowMigrationError(
            "workflow_migration_failed:" + (paths[len(applied)].name if len(applied) < len(paths) else "unknown")
        ) from exc
    verification = observe_schema(connection)
    if verification["status"] != "PASS":
        raise WorkflowMigrationError("workflow_schema_verification_failed")
    return {
        "status": "PASS",
        "digest": actual_digest,
        "applied": applied,
        "verification": verification,
    }
