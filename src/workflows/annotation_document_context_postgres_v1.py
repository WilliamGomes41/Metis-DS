"""Append-only field versions within the caller's annotation transaction."""
import json


def latest(con, snapshot_id, role):
    return con.execute(
        'SELECT * FROM workflow.annotation_document_context WHERE snapshot_id=%s AND role=%s '
        'ORDER BY revision DESC LIMIT 1', (snapshot_id, role)).fetchone()


def linked_versions(con, snapshot_id, links):
    refs = [{'role': link['role'], 'revision': link['revision']} for link in links]
    return con.execute("""
        SELECT v.*, (SELECT max(revision) FROM workflow.annotation_document_context
                     WHERE snapshot_id=v.snapshot_id AND role=v.role) AS current_revision
        FROM workflow.annotation_document_context v
        JOIN (SELECT DISTINCT role, revision FROM jsonb_to_recordset(%s::jsonb)
              AS l(role text, revision bigint)) refs USING (role,revision)
        WHERE snapshot_id=%s
        """, (json.dumps(refs), snapshot_id)).fetchall()


def receipt(con, snapshot_id, command_id):
    return con.execute('SELECT request_hash FROM workflow.annotation_document_context '
                       'WHERE snapshot_id=%s AND command_id=%s', (snapshot_id, command_id)).fetchone()


def append(con, record):
    con.execute("""
        INSERT INTO workflow.annotation_document_context
            (snapshot_id, role, revision, actor_id, basis, ranges, command_id, request_hash)
        VALUES (%(snapshot_id)s, %(role)s, %(revision)s, %(actor_id)s, %(basis)s::jsonb,
                %(ranges)s::jsonb, %(command_id)s, %(request_hash)s)
        """, {**record, 'basis': json.dumps(record['basis']), 'ranges': json.dumps(record['ranges'])})
