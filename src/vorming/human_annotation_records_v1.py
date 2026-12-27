"""Read the pinned source and current revisions of an annotation set."""
from contextlib import nullcontext
from dataclasses import dataclass

from src.vorming.human_annotation_contract_v1 import fail
from src.vorming.source_extraction_record_v1 import SourceIdentity, stored_extraction


def owns_source(console, snapshot_id):
    if not snapshot_id:
        return False
    with console.workflow_document_store._connect() as con:
        return con.execute('SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=%s', (snapshot_id,)).fetchone() is not None


@dataclass(frozen=True)
class EditorHeader:
    """Request only metadata on the editor's existing database connection."""
    connection: object


def read_set(console, snapshot_id):
    """The editor reads only the header in its caller's transaction, without loading the extraction."""
    header = isinstance(console, EditorHeader)
    if header:
        connection = nullcontext(console.connection)
        query = """
            SELECT d.snapshot_id,d.class,d.title,d.source_sha256 AS sha256,d.source_version AS version,
                   d.source_id,d.document_id,d.content_kind,d.uploader_account_id,d.working_revision_id,
                   jsonb_build_object('review_policy',policy.value->'review_policy',
                                      'review_configuration',policy.value->'review_configuration') AS envelope,
                   policy.value->'named_reviewers' AS named,
                   ARRAY(SELECT account_id FROM workflow.document_reviewers WHERE snapshot_id=d.snapshot_id
                         ORDER BY account_id) AS assigned,
                   s.source_identity,s.extraction_hash,s.normalization,s.generation,s.current_seal_id,
                   s.working_revision_id AS annotation_revision,
                   seal.generation AS sealed_generation,d.formation_evidence_id
            FROM workflow.documents d LEFT JOIN workflow.annotation_sets s USING(snapshot_id)
            LEFT JOIN workflow.annotation_seals seal ON seal.seal_id=s.current_seal_id
            CROSS JOIN LATERAL (SELECT COALESCE(d.review_read_envelope, workflow.current_document_envelope(d)) AS value) policy
            WHERE d.snapshot_id=%s
            """
    else:
        connection = console.workflow_document_store._connect()
        query = ('SELECT s.*,e.payload AS extraction FROM workflow.annotation_sets s '
                 'JOIN workflow.prepared_extraction_versions e ON e.record_hash=s.extraction_hash WHERE s.snapshot_id=%s')
    with connection as con:
        row = con.execute(query, (snapshot_id,)).fetchone()
    if header:
        return row
    if row is None:
        fail('annotation_source_not_prepared')
    fragments = stored_extraction({**row['source_identity'], 'prepared_source_extraction': row['extraction']})
    if row['extraction']['record_hash'] != row['extraction_hash'] or fragments is None:
        fail('annotation_representation_stale')
    return row, fragments


def read_heads(con, snapshot_id):
    return con.execute('SELECT s.generation,COALESCE(jsonb_agg(jsonb_build_object('
            "'annotation_id',v.annotation_id,'revision',v.revision,'author_id',v.author_id,'payload',v.payload,'payload_hash',v.payload_hash) "
            "ORDER BY h.position) FILTER (WHERE v.annotation_id IS NOT NULL),'[]'::jsonb) AS entries "
            'FROM workflow.annotation_sets s LEFT JOIN workflow.annotation_heads h USING(snapshot_id) '
            'LEFT JOIN workflow.annotation_versions v ON (v.snapshot_id,v.annotation_id,v.revision)=(h.snapshot_id,h.annotation_id,h.revision) '
            'WHERE s.snapshot_id=%s GROUP BY s.generation', (snapshot_id,)).fetchone()


def latest_build(connection, snapshot_id):
    """Project the existing durable build command; never start or change a build."""
    active = connection.execute("SELECT a.attempt_id,a.payload->>'state' AS state FROM workflow.annotation_build_commands c "
        "JOIN workflow.processing_attempts a ON a.attempt_id=c.attempt_id WHERE c.snapshot_id=%s "
        "ORDER BY a.started_at DESC,a.attempt_id DESC LIMIT 1", (snapshot_id,)).fetchone()
    return dict(active) if active else None


def source_identity(envelope):
    from dataclasses import asdict
    return asdict(SourceIdentity.from_envelope(envelope))
