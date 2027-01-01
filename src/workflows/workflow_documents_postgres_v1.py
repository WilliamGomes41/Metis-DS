"""Shared PostgreSQL document/object store for the Metis operations console.

The console's runtime stores extend this transactional document store.
Migration from the legacy file-backed runtime is an explicit operation.
Publication authority remains separate.
"""
from __future__ import annotations

from src.publication.publication_store_error_v1 import CanonicalPublicationStoreError
from src.publication.release_scope_postgres_v1 import snapshot_history
from src.console_performance_v1 import connect_postgres
from src.vorming.processing_trace_v1 import MAX_TASK_TIMINGS

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from src.azure_postgres_credential_v1 import (
    azure_postgres_tls_options, postgres_dsn_tls_options, shared_postgres_credential,
)
from src.publication.canonical_publication_postgres_v1 import AZURE_POSTGRES_SCOPE, PostgresCanonicalConfig
from src.documents.topic_identity_v1 import topic_identity
from src.workflows import annotation_document_context_postgres_v1, annotation_sharing_postgres_v1
from src.workflows.document_assignment_v1 import CURRENT_DOCUMENT, REVIEWERS_CONSISTENT
from src.workflows.workflow_transaction_v1 import workflow_store_connection

REQUIRED_WORKFLOW_DOCUMENT_TABLES = frozenset(
    {"accounts", "topics", "documents", "document_reviewers", "document_objects"}
)


class WorkflowDocumentStoreError(RuntimeError):
    """Fail-closed workflow document persistence error."""


def insert_restored_documents(con, documents, columns, json_columns, insert_rows):
    """Keep archived projections out of the physical document row."""
    con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
    versions = {"document_storage_version": 1, "processing_storage_version": 1}
    columns = tuple(c for c in columns if c != "envelope_payload")
    insert_rows(con, schema="workflow", table="documents",
                rows=[dict(row, **versions) for row in documents],
                columns=columns + tuple(versions), json_columns=json_columns)


def restore_document_pins(con, documents, originals, pins, human_refs):
    """Restore proof pins and compare the resulting projection before commit."""
    for sid, refs in human_refs.items():
        con.execute('UPDATE workflow.document_inputs SET refs=%s::jsonb WHERE snapshot_id=%s',
                    (json.dumps(refs, ensure_ascii=False), sid))
    for document in documents:
        # Generation was advanced by the ordinary object insertion triggers.
        # Restore the captured allocator/pins, never derive a fresh identity.
        assignments = [c+'=%s'+('::jsonb' if c in {'review_source_ref','review_read_envelope','review_card_envelope'} else '')
                       for c in pins]
        values = [json.dumps(document[c]) if c in {'review_source_ref','review_read_envelope','review_card_envelope'}
                  and document[c] is not None else document[c] for c in pins]
        # Inserting document_inputs advances the revision and modification time.
        original = originals[document['snapshot_id']]
        assignments.extend(['revision=%s', 'updated_at=%s'])
        values.extend([original['revision'], original['updated_at']])
        con.execute('UPDATE workflow.documents SET '+','.join(assignments)+' WHERE snapshot_id=%s',
                    (*values, document['snapshot_id']))
    con.execute("SET CONSTRAINTS workflow.guard_active_formation_evidence IMMEDIATE")
    for row in con.execute("SELECT snapshot_id, workflow.current_document_envelope(d) AS envelope "
                           "FROM workflow.documents d"):
        if row["envelope"] != originals[row["snapshot_id"]]["envelope_payload"]:
            raise WorkflowDocumentStoreError("workflow_document_projection_mismatch")


# Keep replay and processing history out of the review source read.
REVIEW_SOURCE_ROW = f"""
SELECT d.snapshot_id,d.topic_id,t.display_name,
       (SELECT jsonb_object_agg(k,doc.payload->k)
        FROM unnest(ARRAY['snapshot_id','source_id','document_id','version','sha256','content_kind',
                          'named_reviewers','processing_storage','prepared_source_extraction','_document_inputs']) k
        WHERE doc.payload ? k) AS envelope_payload
FROM workflow.documents d LEFT JOIN workflow.topics t ON t.topic_id=d.topic_id
{CURRENT_DOCUMENT}
WHERE d.snapshot_id=%s AND doc.payload#>>'{{prepared_source_extraction,record_hash}}'=%s
"""

STATUS_COLUMNS = """d.snapshot_id,d.title,d.source_version AS version,d.class,d.state,
    d.publication_eligibility,doc.payload->>'processing_blocker' AS processing_blocker"""

NAMED_REVIEWERS = """ARRAY(SELECT r.account_id FROM workflow.document_reviewers r
    WHERE r.snapshot_id=d.snapshot_id ORDER BY r.account_id) AS named_reviewers"""

# Shared compact card shape; every consumer retains the same metadata checks.
DOCUMENT_CARD_COLUMNS = """d.snapshot_id,d.document_id,d.logical_document_id,d.source_id,d.title,d.class,d.state,
                           to_char(d.source_date,'YYYY-MM-DD') AS date,
                           d.replaces_snapshot_id,
                           d.source_version AS version,d.source_sha256 AS sha256,
                           d.publication_eligibility,d.uploader_account_id,
                           d.topic_id,t.display_name AS family,
                           {envelope}->'is_live_capture' AS is_live_capture,
                           {envelope}->>'acquired_at' AS acquired_at,
                           (SELECT jsonb_object_agg(k,{envelope}->k)
                            FROM unnest(ARRAY['review_policy','processing_blocker','source_declaration',
                                             'review_configuration','configuration_source']) k
                            WHERE {envelope} ? k) AS details,
                           {envelope}->'named_reviewers' AS named_reviewers,
                           """ + REVIEWERS_CONSISTENT + """ AS reviewers_consistent"""

# A new receipt has no task summary until its first reservation.
LATEST_ATTEMPT = """
        LEFT JOIN workflow.processing_document_summaries p ON p.snapshot_id=d.snapshot_id
        CROSS JOIN LATERAL (VALUES (
            COALESCE(p.payload, '{"processing_attempts":[]}'::jsonb)->'processing_attempts'
        )) latest(attempts)
"""


def _status_rows(cursor):
    rows = cursor.fetchall()
    for row in rows:
        if not row.pop("summary_ready"):
            raise WorkflowDocumentStoreError("workflow_source_summary_backfill_required")
    return rows


def document_card_rows(con, snapshot_ids):
    return _status_rows(con.execute(f"""
        SELECT {DOCUMENT_CARD_COLUMNS.format(envelope='doc.payload')},
               jsonb_typeof(latest.attempts)='array' AS summary_ready,
               latest.attempts->0->>'state' AS receipt_attempt_state
        FROM workflow.documents d LEFT JOIN workflow.topics t ON t.topic_id=d.topic_id
        {CURRENT_DOCUMENT}
        {LATEST_ATTEMPT}
    """ + (" WHERE d.snapshot_id=ANY(%s)" if snapshot_ids is not None else "")
        + " ORDER BY d.acquired_at,d.snapshot_id",
        ((snapshot_ids,) if snapshot_ids is not None else ())))


def document_summary_rows(con, limit):
    # Select the page before reconstructing any compact inputs.
    documents = "workflow.documents" if limit is None else """
        (SELECT * FROM workflow.documents ORDER BY acquired_at,snapshot_id LIMIT %s)
    """
    return _status_rows(con.execute(f"""
        SELECT {STATUS_COLUMNS},
               jsonb_typeof(latest.attempts)='array' AS summary_ready,
               latest.attempts->0->>'state' AS latest_processing_state,
               latest.attempts->0->>'expires_at' AS latest_processing_expires_at,
               {NAMED_REVIEWERS},
               {REVIEWERS_CONSISTENT.format(envelope="doc.payload")} AS reviewers_consistent
        FROM {documents} d
        {CURRENT_DOCUMENT}
        {LATEST_ATTEMPT}
        ORDER BY d.acquired_at,d.snapshot_id
    """, ((limit,) if limit is not None else ())))


def document_cards_from_rows(rows):
    if any(not row['topic_id'] or not row['family'] for row in rows):
        raise WorkflowDocumentStoreError("workflow_topic_identity_not_prepared")
    if any(not row['reviewers_consistent'] for row in rows):
        raise WorkflowDocumentStoreError('workflow_document_reviewers_authority_mismatch')
    return [{**{key: value for key, value in row.items() if key not in {'details', 'reviewers_consistent'}},
             **(row['details'] or {})} for row in rows]


@contextmanager
def session_lock_for_digest(open_independent_connection: Callable[[], Any], digest: str) -> Iterator[Any]:
    """Serialize work across short transactions on a dedicated PostgreSQL session."""
    # Keep the original 60-bit key so concurrent versions take the same lock.
    key = int(digest[:15], 16)
    with open_independent_connection() as connection:
        connection.autocommit = True
        connection.execute("SELECT pg_advisory_lock(%s)", (key,))
        yield connection
        # On failure, closing the session releases the lock without risking
        # a second SQL error masking the original exception.
        connection.execute("SELECT pg_advisory_unlock(%s)", (key,))


def json_text(value: Any) -> str:
    """Serialize workflow data for PostgreSQL and exact replay comparisons."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _instant_text(value: Any) -> str:
    """Normalize equivalent UTC timestamp spellings for exact replay checks."""
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise WorkflowDocumentStoreError("workflow_document_timestamp_invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _read_legacy_runtime(runtime: Path) -> list[dict[str, Any]]:
    """Read and validate the complete file-backed document snapshot before writing."""
    envelopes_path = runtime / "envelopes.json"
    objects_dir = runtime / "objects"
    if not envelopes_path.exists():
        return []
    try:
        raw = json.loads(envelopes_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowDocumentStoreError("workflow_legacy_envelopes_invalid") from exc
    if not isinstance(raw, dict):
        raise WorkflowDocumentStoreError("workflow_legacy_envelopes_invalid")

    bundles: list[dict[str, Any]] = []
    for key in sorted(raw):
        envelope = raw[key]
        if not isinstance(envelope, dict):
            raise WorkflowDocumentStoreError("workflow_legacy_envelope_invalid")
        snapshot_id = str(envelope.get("snapshot_id") or "")
        if not snapshot_id or snapshot_id != str(key):
            raise WorkflowDocumentStoreError("workflow_legacy_snapshot_identity_mismatch")
        path = objects_dir / f"{snapshot_id}.jsonl"
        try:
            rows = [] if not path.exists() else [
                json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
            ]
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkflowDocumentStoreError("workflow_legacy_objects_invalid") from exc
        seen: set[tuple[str, str]] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise WorkflowDocumentStoreError("workflow_legacy_object_invalid")
            identity = (str(row.get("object_id") or ""), str(row.get("object_version") or ""))
            if not all(identity) or identity in seen:
                raise WorkflowDocumentStoreError("workflow_legacy_object_identity_invalid")
            seen.add(identity)
        bundles.append({"envelope": envelope, "objects": rows})
    return bundles


class PostgresWorkflowDocumentStore:
    """Transactional authority for mutable document envelopes and work objects."""

    document_context = annotation_document_context_postgres_v1
    annotation_sharing = annotation_sharing_postgres_v1

    @staticmethod
    def worker_authority(con, snapshot_id, actor_id):
        """Use the document lock's transaction for both identity and assignment."""
        return con.execute(
            "SELECT account_id,roles,retirement,ARRAY(SELECT r.account_id FROM workflow.document_reviewers r "
            "WHERE r.snapshot_id=%s) AS named_reviewers FROM workflow.accounts WHERE account_id=%s FOR SHARE",
            (snapshot_id, actor_id)).fetchone()

    def dispatched_snapshot_ids(self, *, clock, limit=None, after_snapshot=None) -> list[str]:
        """Bound discovery to pending work and expiry candidates, never claimed live work."""
        if limit is not None and limit <= 0:
            return []
        try:
            with self._connect() as con:
                rows = con.execute("""
                    SELECT d.snapshot_id FROM workflow.documents d
                    WHERE (d.document_storage_version=1 AND d.processing_storage_version=1 AND EXISTS (
                        SELECT 1 FROM workflow.processing_attempts a WHERE a.snapshot_id=d.snapshot_id
                        AND a.payload->>'state'='running' AND a.payload->'dispatch' IS NOT NULL
                        AND (a.payload->'dispatch'->>'state'='pending' OR (a.payload->>'expires_at')::timestamptz<=%(clock)s
                            OR (a.payload->'dispatch'->>'version' IN ('source-dispatch-v2','source-dispatch-v3') AND
                                ((a.payload->'dispatch'->>'lease_expires_at')::timestamptz<=%(clock)s
                                 OR (a.payload->'dispatch'->>'budget_expires_at')::timestamptz<=%(clock)s)))))
                    ORDER BY CASE WHEN (d.acquired_at,d.snapshot_id) <=
                        (SELECT p.acquired_at,p.snapshot_id FROM workflow.documents p WHERE p.snapshot_id=%(after)s)
                        THEN 1 ELSE 0 END, d.acquired_at,d.snapshot_id
                    LIMIT %(limit)s
                """, {"clock": clock, "after": after_snapshot, "limit": limit}).fetchall()
            return [str(row["snapshot_id"]) for row in rows]
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_dispatch_discovery_failed") from exc

    def processing_trace_input(self, header, *, attempts, checkpoints):
        """Read the export window without loading provider calls, raw pages or quality archives."""
        result = self.formation_input(header, trace_only=True)
        with self._connect() as con:
            rows = con.execute("""
                WITH recent AS (
                    SELECT attempt_id, payload, started_at, count(*) OVER () AS total
                    FROM workflow.processing_attempts WHERE snapshot_id=%s
                    ORDER BY started_at DESC, attempt_id DESC LIMIT %s
                )
                SELECT a.total, a.payload - 'diagnostic' AS attempt,
                       a.payload->'diagnostic'->'origin_request_id' AS origin_request_id,
                       a.payload->'diagnostic'->'origin_runtime' AS origin_runtime,
                       a.payload->'diagnostic'->'execution_runtime' AS execution_runtime,
                       a.payload->'diagnostic'->'extraction_checkpoint'->'record_hash' AS extraction_hash,
                       a.payload->'diagnostic'->'omitted_evidence' AS omitted_evidence,
                       timings.events AS formation_timings,
                       COALESCE(NULLIF(a.payload->'diagnostic'->'checkpoints', 'null'), '[]') ||
                           COALESCE(history.events, '[]') AS checkpoints,
                       history.skipped AS _trace_skipped
                FROM recent a
                CROSS JOIN LATERAL (
                    -- Each task can be measured again after its checkpoint write completes.
                    WITH measurements AS (
                        SELECT c.checkpoint_id, item.position, item.timing
                        FROM workflow.processing_checkpoints c
                        CROSS JOIN LATERAL jsonb_array_elements(
                            CASE WHEN jsonb_typeof(c.payload->'formation_timings')='array'
                                 THEN c.payload->'formation_timings'
                                 ELSE jsonb_build_array(c.payload->'timing') END
                        ) WITH ORDINALITY AS item(timing, position)
                        WHERE c.attempt_id=a.attempt_id AND (c.payload ? 'formation_timings' OR c.payload ? 'timing')
                        UNION ALL
                        SELECT 0, item.position, item.timing
                        FROM jsonb_array_elements(CASE WHEN jsonb_typeof(
                            a.payload->'diagnostic'->'formation_timings')='array'
                            THEN a.payload->'diagnostic'->'formation_timings' ELSE '[]' END)
                            WITH ORDINALITY AS item(timing, position)
                    ), latest AS (
                        SELECT DISTINCT ON (timing->>'phase', timing->>'task_id', timing->>'index')
                               timing, checkpoint_id, position
                        FROM measurements WHERE jsonb_typeof(timing)='object'
                        ORDER BY timing->>'phase', timing->>'task_id', timing->>'index',
                                 checkpoint_id DESC, position DESC
                    )
                    SELECT jsonb_agg(timing ORDER BY checkpoint_id, position) AS events
                    FROM (SELECT * FROM latest ORDER BY checkpoint_id DESC, position DESC LIMIT %s) selected
                ) timings
                CROSS JOIN LATERAL (
                    SELECT jsonb_agg(jsonb_build_object('phase', phase, 'at', recorded_at)
                                     ORDER BY checkpoint_id) AS events,
                           COALESCE(max(n) - count(*), 0) AS skipped
                    FROM (SELECT checkpoint_id, phase, recorded_at, count(*) OVER () AS n
                          FROM workflow.processing_checkpoints WHERE attempt_id=a.attempt_id
                          ORDER BY checkpoint_id DESC LIMIT %s) c
                ) history ORDER BY a.started_at, a.attempt_id
            """, (header['snapshot_id'], attempts, MAX_TASK_TIMINGS, checkpoints)).fetchall()
        result['_trace_skipped'] = rows[0]['total'] - len(rows) if rows else 0
        result['processing_attempts'] = []
        for row in rows:
            attempt = row.pop('attempt')
            row.pop('total')
            row['extraction_checkpoint'] = {'record_hash': row.pop('extraction_hash')}
            result['processing_attempts'].append({**attempt, 'diagnostic': row})
        return result

    def annotation_provenance(self, document):
        # Only use the exact revisions from the authorized overview, even during concurrent edits.
        with self._connect() as con:
            rows = con.execute("""
                SELECT v.annotation_id, v.revision, a.display_name, v.recorded_at AT TIME ZONE 'Europe/Amsterdam' AS stamp
                FROM workflow.annotation_heads h
                JOIN workflow.annotation_versions v USING (snapshot_id, annotation_id, revision)
                JOIN workflow.accounts a ON a.account_id = v.author_id
                WHERE h.snapshot_id = %s
            """, (document,))
            return {(r['annotation_id'], r['revision']): (r['display_name'], r['stamp']) for r in rows}

    @staticmethod
    def _release_history_locked(con: Any, snapshot_id: str, *, include_objects: bool = False) -> Mapping[str, Any] | None:
        """Read immutable publication history from canonical PostgreSQL authority.

        Local/test workflow databases may exist without canonical tables. In that
        topology there is no durable publication authority to seal against.
        """
        tables = con.execute(
            "SELECT to_regclass('publication_releases') AS releases, "
            "to_regclass('audit_events') AS events"
        ).fetchone()
        if not tables or tables["releases"] is None or tables["events"] is None:
            return None
        try:
            return snapshot_history(con, snapshot_id, include_objects=include_objects)
        except CanonicalPublicationStoreError as exc:
            raise WorkflowDocumentStoreError(str(exc)) from exc

    @staticmethod
    def _insert_document_locked(con, values, topic_id):
        con.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        return con.execute(
            "INSERT INTO workflow.documents("
            "snapshot_id,source_id,document_id,title,family,topic_id,class,state,publication_eligibility,content_kind,"
            "ingest_kind,source_version,source_date,source_sha256,source_locator,immutable_storage_locator,"
            "live_url,uploader_account_id,replaces_snapshot_id,object_diff,clinical_rereview_required,"
            "acquired_at,console_version,document_storage_version,processing_storage_version) VALUES("
            "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,1,1) "
            "RETURNING logical_document_id,snapshot_id AS source_snapshot_id,source_version,"
            "working_revision_id,working_revision_number",
            (*values[:5], topic_id, *values[5:]),
        ).fetchone()

    @staticmethod
    def _update_document_locked(con, values, topic_id):
        con.execute(
            "UPDATE workflow.documents SET "
            "source_id=%s,document_id=%s,title=%s,family=%s,class=%s,state=%s,publication_eligibility=%s,"
            "content_kind=%s,ingest_kind=%s,source_version=%s,source_date=%s,source_sha256=%s,source_locator=%s,"
            "immutable_storage_locator=%s,live_url=%s,uploader_account_id=%s,replaces_snapshot_id=%s,"
            "object_diff=%s::jsonb,clinical_rereview_required=%s,acquired_at=%s,console_version=%s,topic_id=%s,"
            "revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE snapshot_id=%s",
            (*values[1:], topic_id, values[0]),
        )

    @staticmethod
    def _replace_reviewers_locked(con, snapshot_id, reviewers, *, new=False):
        if not new:
            con.execute("DELETE FROM workflow.document_reviewers WHERE snapshot_id=%s", (snapshot_id,))
        for reviewer in reviewers:
            con.execute(
                "INSERT INTO workflow.document_reviewers(snapshot_id,account_id) VALUES(%s,%s)",
                (snapshot_id, reviewer),
            )

    def __init__(
        self,
        config: PostgresCanonicalConfig | None = None,
        *,
        credential: Any | None = None,
    ) -> None:
        self.config = config or PostgresCanonicalConfig.from_environ()
        self.config.validate()
        self._credential = credential
        self.workflow_transactions_enabled = False

    def _connect(self) -> Any:
        return workflow_store_connection(
            self.open_independent_connection, participates=self.workflow_transactions_enabled,
        )

    def open_independent_connection(self) -> Any:
        """Open a PostgreSQL session owned by the caller."""
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:  # pragma: no cover
            raise WorkflowDocumentStoreError("psycopg_unavailable") from exc
        try:
            if self.config.dsn:
                return connect_postgres(psycopg, self.config.dsn, row_factory=dict_row,
                                        connect_timeout=10, **postgres_dsn_tls_options(self.config.dsn))
            credential = self._credential or shared_postgres_credential()
            token = credential.get_token(AZURE_POSTGRES_SCOPE).token
            return connect_postgres(psycopg,
                host=self.config.host,
                dbname=self.config.database,
                user=self.config.user,
                password=token,
                **azure_postgres_tls_options(),
                connect_timeout=10,
                row_factory=dict_row,
            )
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_postgres_unavailable") from exc

    def verify_schema(self) -> None:
        try:
            with self._connect() as con:
                self._verify_schema_connection(con)
        except WorkflowDocumentStoreError:
            raise
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_document_schema_check_failed") from exc

    def _verify_schema_connection(self, con: Any) -> None:
        """Read the base schema on the caller's startup-verification connection."""
        try:
            rows = con.execute(
                "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='workflow'"
            ).fetchall()
            present = {str(row["tablename"]) for row in rows}
            missing = sorted(REQUIRED_WORKFLOW_DOCUMENT_TABLES - present)
            if missing:
                raise WorkflowDocumentStoreError("workflow_document_schema_missing:" + ",".join(missing))
            column_rows = con.execute(
                "SELECT table_name,column_name FROM information_schema.columns "
                "WHERE table_schema='workflow' AND "
                "((table_name='documents' AND column_name='topic_id') OR "
                "(table_name='topics' AND column_name IN ('topic_id','identity_key','display_name')))"
            ).fetchall()
        except WorkflowDocumentStoreError:
            raise
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_document_schema_check_failed") from exc
        columns = {(str(row["table_name"]), str(row["column_name"])) for row in column_rows}
        required_columns = {
            ("documents", "topic_id"),
            ("topics", "topic_id"),
            ("topics", "identity_key"),
            ("topics", "display_name"),
        }
        missing_columns = sorted(required_columns - columns)
        if missing_columns:
            formatted = ",".join(f"{table}.{column}" for table, column in missing_columns)
            raise WorkflowDocumentStoreError("workflow_document_schema_missing:" + formatted)

    @staticmethod
    def _resolve_topic_locked(con: Any, family: str) -> dict[str, str]:
        try:
            topic_id, identity_key, display_name = topic_identity(family)
        except ValueError as exc:
            raise WorkflowDocumentStoreError("workflow_topic_identity_required") from exc
        con.execute(
            "INSERT INTO workflow.topics(topic_id,identity_key,display_name) "
            "VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (topic_id, identity_key, display_name),
        )
        row = con.execute(
            "SELECT topic_id,identity_key,display_name FROM workflow.topics WHERE identity_key=%s",
            (identity_key,),
        ).fetchone()
        if row is None:
            raise WorkflowDocumentStoreError("workflow_topic_identity_resolution_failed")
        resolved = {
            "topic_id": str(row["topic_id"]),
            "identity_key": str(row["identity_key"]),
            "display_name": str(row["display_name"]),
        }
        if resolved["topic_id"] != topic_id:
            raise WorkflowDocumentStoreError("workflow_topic_identity_conflict")
        return resolved

    def backfill_topic_identity(self) -> dict[str, int]:
        """Idempotently link existing documents to the durable Topic registry.

        Only topic rows and documents.topic_id mutate. family/envelope/source/
        object/review/publication state remains byte-for-byte unchanged.
        """
        inserted_before = 0
        linked = 0
        already_linked = 0
        try:
            with self._connect() as con:
                with con.transaction():
                    con.execute("LOCK TABLE workflow.documents IN SHARE ROW EXCLUSIVE MODE")
                    before = con.execute("SELECT COUNT(*) AS n FROM workflow.topics").fetchone()
                    inserted_before = int(before["n"]) if before else 0
                    rows = con.execute(
                        "SELECT snapshot_id,family,topic_id FROM workflow.documents "
                        "ORDER BY acquired_at,snapshot_id FOR UPDATE"
                    ).fetchall()
                    for row in rows:
                        topic = self._resolve_topic_locked(con, str(row["family"]))
                        current = str(row.get("topic_id") or "")
                        if current and current != topic["topic_id"]:
                            raise WorkflowDocumentStoreError("workflow_topic_identity_conflict")
                        if current:
                            already_linked += 1
                            continue
                        con.execute(
                            "UPDATE workflow.documents SET topic_id=%s WHERE snapshot_id=%s",
                            (topic["topic_id"], str(row["snapshot_id"])),
                        )
                        linked += 1
                    unresolved = con.execute(
                        "SELECT COUNT(*) AS n FROM workflow.documents WHERE topic_id IS NULL"
                    ).fetchone()
                    if unresolved and int(unresolved["n"]):
                        raise WorkflowDocumentStoreError("workflow_topic_identity_backfill_incomplete")
                    after = con.execute("SELECT COUNT(*) AS n FROM workflow.topics").fetchone()
                    topic_count = int(after["n"]) if after else 0
            return {
                "documents": linked + already_linked,
                "linked": linked,
                "already_linked": already_linked,
                "topics_created": topic_count - inserted_before,
                "topics": topic_count,
            }
        except WorkflowDocumentStoreError:
            raise
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_topic_identity_backfill_failed") from exc

    @staticmethod
    def _document_values(envelope: Mapping[str, Any]) -> tuple[Any, ...]:
        required = (
            "snapshot_id", "source_id", "document_id", "title", "family", "class", "state",
            "publication_eligibility", "content_kind", "ingest_kind", "version", "date", "sha256",
            "locator", "uploader_account_id", "acquired_at", "console_version",
        )
        if any(not str(envelope.get(key) or "").strip() for key in required):
            raise WorkflowDocumentStoreError("workflow_document_metadata_incomplete")
        return (
            envelope["snapshot_id"], envelope["source_id"], envelope["document_id"], envelope["title"],
            envelope["family"], envelope["class"], envelope["state"], envelope["publication_eligibility"],
            envelope["content_kind"], envelope["ingest_kind"], envelope["version"], envelope["date"],
            envelope["sha256"], envelope["locator"], envelope.get("immutable_storage_locator"),
            envelope.get("live_url") or "", envelope["uploader_account_id"], envelope.get("replaces_snapshot_id"),
            json.dumps(envelope.get("object_diff"), ensure_ascii=False, sort_keys=True) if envelope.get("object_diff") is not None else None,
            bool(envelope.get("clinical_rereview_required", False)), envelope["acquired_at"], envelope["console_version"],
        )

    @staticmethod
    def _document_projection(envelope: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "snapshot_id": str(envelope.get("snapshot_id") or ""),
            "source_id": str(envelope.get("source_id") or ""),
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "family": str(envelope.get("family") or ""),
            "class": str(envelope.get("class") or ""),
            "state": str(envelope.get("state") or ""),
            "publication_eligibility": str(envelope.get("publication_eligibility") or ""),
            "content_kind": str(envelope.get("content_kind") or ""),
            "ingest_kind": str(envelope.get("ingest_kind") or ""),
            "source_version": str(envelope.get("version") or ""),
            "source_date": str(envelope.get("date") or ""),
            "source_sha256": str(envelope.get("sha256") or ""),
            "source_locator": str(envelope.get("locator") or ""),
            "immutable_storage_locator": envelope.get("immutable_storage_locator"),
            "live_url": str(envelope.get("live_url") or ""),
            "uploader_account_id": str(envelope.get("uploader_account_id") or ""),
            "replaces_snapshot_id": envelope.get("replaces_snapshot_id"),
            "object_diff": envelope.get("object_diff"),
            "clinical_rereview_required": bool(envelope.get("clinical_rereview_required", False)),
            "acquired_at": _instant_text(envelope.get("acquired_at")),
            "console_version": str(envelope.get("console_version") or ""),
        }

    @staticmethod
    def _normalized_database_document(row: Mapping[str, Any]) -> dict[str, Any]:
        def text(value: Any) -> str:
            if hasattr(value, "isoformat"):
                return value.isoformat()
            return str(value or "")
        diff = row.get("object_diff")
        if isinstance(diff, str):
            diff = json.loads(diff)
        return {
            "snapshot_id": str(row["snapshot_id"]), "source_id": str(row["source_id"]),
            "document_id": str(row["document_id"]), "title": str(row["title"]), "family": str(row["family"]),
            "class": str(row["class"]), "state": str(row["state"]),
            "publication_eligibility": str(row["publication_eligibility"]), "content_kind": str(row["content_kind"]),
            "ingest_kind": str(row["ingest_kind"]), "source_version": str(row["source_version"]),
            "source_date": text(row["source_date"]), "source_sha256": str(row["source_sha256"]),
            "source_locator": str(row["source_locator"]), "immutable_storage_locator": row["immutable_storage_locator"],
            "live_url": str(row["live_url"] or ""), "uploader_account_id": str(row["uploader_account_id"]),
            "replaces_snapshot_id": row["replaces_snapshot_id"], "object_diff": diff,
            "clinical_rereview_required": bool(row["clinical_rereview_required"]),
            "acquired_at": _instant_text(row["acquired_at"]), "console_version": str(row["console_version"]),
        }

    def _assert_existing_matches(
        self,
        con: Any,
        envelope: Mapping[str, Any],
        objects: list[dict[str, Any]],
        *,
        expected_topic_id: str | None = None,
    ) -> None:
        snapshot_id = str(envelope["snapshot_id"])
        row = con.execute("SELECT * FROM workflow.documents WHERE snapshot_id=%s", (snapshot_id,)).fetchone()
        if row is None:
            raise WorkflowDocumentStoreError("workflow_document_missing_after_conflict")
        if self._normalized_database_document(row) != self._document_projection(envelope):
            raise WorkflowDocumentStoreError("workflow_document_migration_conflict")
        if expected_topic_id is not None and str(row.get("topic_id") or "") != expected_topic_id:
            raise WorkflowDocumentStoreError("workflow_topic_identity_migration_conflict")
        reviewers = {
            str(item["account_id"])
            for item in con.execute(
                "SELECT account_id FROM workflow.document_reviewers WHERE snapshot_id=%s", (snapshot_id,)
            ).fetchall()
        }
        if reviewers != set(str(x) for x in envelope.get("named_reviewers") or []):
            raise WorkflowDocumentStoreError("workflow_document_reviewers_migration_conflict")
        db_objects = con.execute(
            "SELECT object_id,object_version,payload FROM workflow.document_objects WHERE snapshot_id=%s",
            (snapshot_id,),
        ).fetchall()
        expected = {(str(o["object_id"]), str(o["object_version"])): json_text(o) for o in objects}
        actual = {
            (str(o["object_id"]), str(o["object_version"])): json_text(o["payload"] if isinstance(o["payload"], dict) else json.loads(o["payload"]))
            for o in db_objects
        }
        if actual != expected:
            raise WorkflowDocumentStoreError("workflow_document_objects_migration_conflict")

    def create_document_bundle(
        self,
        *,
        envelope: Mapping[str, Any],
        objects: list[dict[str, Any]],
        allow_exact_existing: bool = False,
    ) -> bool:
        """Persist document + reviewer assignments + all work objects atomically."""
        values = self._document_values(envelope)
        snapshot_id = str(envelope["snapshot_id"])
        reviewers = [str(x) for x in envelope.get("named_reviewers") or []]
        identities = [(str(o.get("object_id") or ""), str(o.get("object_version") or "")) for o in objects]
        if any(not a or not b for a, b in identities) or len(set(identities)) != len(identities):
            raise WorkflowDocumentStoreError("workflow_object_identity_invalid")
        try:
            with self._connect() as con:
                with con.transaction():
                    topic = self._resolve_topic_locked(con, str(envelope["family"]))
                    existing = con.execute(
                        "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE", (snapshot_id,)
                    ).fetchone()
                    if existing:
                        if not allow_exact_existing:
                            raise WorkflowDocumentStoreError("workflow_document_already_exists")
                        self._assert_existing_matches(
                            con,
                            envelope,
                            objects,
                            expected_topic_id=topic["topic_id"],
                        )
                        return False
                    con.execute(
                        "INSERT INTO workflow.documents("
                        "snapshot_id,source_id,document_id,title,family,topic_id,class,state,publication_eligibility,content_kind,"
                        "ingest_kind,source_version,source_date,source_sha256,source_locator,immutable_storage_locator,"
                        "live_url,uploader_account_id,replaces_snapshot_id,object_diff,clinical_rereview_required,"
                        "acquired_at,console_version) VALUES("
                        "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)",
                        (*values[:5], topic["topic_id"], *values[5:]),
                    )
                    for reviewer in reviewers:
                        con.execute(
                            "INSERT INTO workflow.document_reviewers(snapshot_id,account_id) VALUES(%s,%s)",
                            (snapshot_id, reviewer),
                        )
                    for obj in objects:
                        con.execute(
                            "INSERT INTO workflow.document_objects(snapshot_id,object_id,object_version,payload) "
                            "VALUES(%s,%s,%s,%s::jsonb)",
                            (snapshot_id, obj["object_id"], obj["object_version"], json_text(obj)),
                        )
            return True
        except WorkflowDocumentStoreError:
            raise
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_document_bundle_write_failed") from exc

    def document_exists(self, snapshot_id: str) -> bool:
        """Check registration without loading the document or any formation payload."""
        with self._connect() as con:
            return con.execute(
                "SELECT 1 FROM workflow.documents WHERE snapshot_id=%s", (snapshot_id,),
            ).fetchone() is not None

    def get_document(self, snapshot_id: str) -> dict[str, Any] | None:
        try:
            with self._connect() as con:
                row = con.execute("SELECT * FROM workflow.documents WHERE snapshot_id=%s", (snapshot_id,)).fetchone()
            return dict(row) if row else None
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_document_read_failed") from exc

    def list_document_objects(self, snapshot_id: str) -> list[dict[str, Any]]:
        try:
            with self._connect() as con:
                rows = con.execute(
                    "SELECT payload FROM workflow.document_objects WHERE snapshot_id=%s "
                    "ORDER BY object_id,object_version",
                    (snapshot_id,),
                ).fetchall()
            return [dict(row["payload"]) if isinstance(row["payload"], dict) else json.loads(row["payload"]) for row in rows]
        except Exception as exc:
            raise WorkflowDocumentStoreError("workflow_document_objects_read_failed") from exc

    def migrate_legacy_runtime(self, runtime: Path) -> dict[str, int]:
        """Idempotently copy file-backed document work state into PostgreSQL.

        Exact replays are accepted. Any mismatch fails closed and existing database
        state is left authoritative; local files are never used as fallback here.
        """
        bundles = _read_legacy_runtime(Path(runtime))
        inserted = 0
        exact_existing = 0
        for bundle in bundles:
            created = self.create_document_bundle(
                envelope=bundle["envelope"],
                objects=bundle["objects"],
                allow_exact_existing=True,
            )
            if created:
                inserted += 1
            else:
                exact_existing += 1
        return {"documents": len(bundles), "inserted": inserted, "exact_existing": exact_existing}
