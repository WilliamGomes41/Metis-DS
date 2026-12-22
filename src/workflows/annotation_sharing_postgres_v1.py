"""Look up existing annotation versions and receipts within the caller's transaction."""

from src.integrity_kernel import stable_hash
from src.vorming.human_annotation_contract_v1 import fail


def receipts(con, sid, prefix):
    return con.execute("""
        SELECT command_id, result FROM workflow.annotation_commands
        WHERE snapshot_id=%s AND starts_with(command_id,%s)
        ORDER BY (result->>'generation')::bigint
        """, (sid, prefix)).fetchall()


def actor_receipt(con, sid, actor_id, command_id):
    row = con.execute(
        'SELECT result FROM workflow.annotation_commands WHERE snapshot_id=%s AND actor_id=%s AND command_id=%s',
        (sid, actor_id, command_id)).fetchone()
    return row and row['result']


def heads(con, sid, ids):
    rows = con.execute("""
        SELECT v.annotation_id,v.revision,v.payload,v.payload_hash
        FROM workflow.annotation_heads h JOIN workflow.annotation_versions v
          USING(snapshot_id,annotation_id,revision)
        WHERE h.snapshot_id=%s AND h.annotation_id=ANY(%s)
        """, (sid, list(ids))).fetchall()
    if any(stable_hash(row['payload']) != row['payload_hash'] for row in rows):
        fail('annotation_integrity_failed')
    return {row['annotation_id']: row for row in rows}


def members(con, sid, reference):
    rows = con.execute("""
        SELECT h.annotation_id FROM workflow.annotation_heads h JOIN workflow.annotation_versions v
          USING(snapshot_id,annotation_id,revision)
        WHERE h.snapshot_id=%s AND v.status<>'withdrawn' AND v.payload->'ranges' @>
          jsonb_build_array(jsonb_build_object('shared',jsonb_build_object(
            'annotation_id',%s::text,'revision',%s::bigint,'index',%s::int)))
        """, (sid, reference['annotation_id'], reference['revision'], reference['index'])).fetchall()
    return {row['annotation_id'] for row in rows}


def originals(con, sid, references):
    if not references:
        return {}
    ids, revisions = zip(*references)
    rows = con.execute("""
        SELECT v.annotation_id,v.revision,v.payload,v.payload_hash
        FROM workflow.annotation_versions v JOIN unnest(%s::text[], %s::bigint[]) AS wanted(annotation_id,revision)
          USING(annotation_id,revision) WHERE v.snapshot_id=%s
        """, (list(ids), list(revisions), sid)).fetchall()
    if any(stable_hash(row['payload']) != row['payload_hash'] for row in rows):
        fail('annotation_integrity_failed')
    return {(row['annotation_id'], row['revision']): row['payload'] for row in rows}
