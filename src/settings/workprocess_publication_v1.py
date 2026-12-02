"""Small per-source change observations and exact immutable publication tuple checks."""

RELEASE_BASES_SQL = """
        WITH wanted AS (SELECT unnest(%(ids)s::text[]) AS sid),
        roots AS MATERIALIZED (
            SELECT e.details->>'snapshot_id' AS sid, e.entity_id AS rid, r.status,
                   e.details->>'item_count' AS expected, e.details->>'source_sha256' AS checksum,
                   e.details->>'logical_document_id' AS logical_id
              FROM audit_events e LEFT JOIN publication_releases r ON r.release_id=e.entity_id
             WHERE e.entity_type='release' AND e.event_type='release_published'
               AND e.details->>'snapshot_id'=ANY(%(ids)s)
        ), release_proof AS (
            SELECT root.sid,root.rid,root.logical_id, root.status,
                   count(i.object_id) > 0 AND count(i.object_id)::text=root.expected
                   AND root.status IN ('published','withdrawn')
                   AND bool_and(c.content_hash=i.content_hash AND c.source_checksum=root.checksum
                                AND s.snapshot_id=root.sid) IS TRUE
                   AND count(i.object_id)=count(s.snapshot_id) AS valid,
                   md5(jsonb_agg(jsonb_build_array(i.object_id,i.object_version,i.content_hash,
                         c.content_hash,c.source_checksum,s.snapshot_id,r.release_id,r.object_version,r.state)
                         ORDER BY i.object_id)::text) AS basis
              FROM roots root LEFT JOIN publication_release_items i ON i.release_id=root.rid
              LEFT JOIN canonical_object_versions c ON (c.object_id,c.object_version)=(i.object_id,i.object_version)
              LEFT JOIN canonical_object_sources s ON (s.object_id,s.object_version)=(i.object_id,i.object_version)
              LEFT JOIN publication_registry r ON r.object_id=i.object_id
             GROUP BY root.sid,root.rid,root.logical_id,root.status,root.expected,root.checksum
        ), history AS (
            SELECT sid,bool_and(valid IS TRUE) AS valid,
                   md5(jsonb_agg(jsonb_build_array(rid,status,basis) ORDER BY rid)::text) AS basis
              FROM release_proof GROUP BY sid
        ), pointers AS (
            SELECT s.snapshot_id AS sid,
                   bool_and(r.state<>'active' OR (ri.object_id IS NOT NULL AND ri.content_hash=c.content_hash
                        AND root.rid IS NOT NULL AND root.status='published')) AS valid,
                   md5(jsonb_agg(jsonb_build_array(r.object_id,r.object_version,r.release_id,r.state,c.content_hash,
                         ri.content_hash) ORDER BY r.object_id)::text) AS basis
              FROM canonical_object_sources s JOIN publication_registry r USING(object_id,object_version)
              JOIN canonical_object_versions c USING(object_id,object_version)
              LEFT JOIN publication_release_items ri USING(release_id,object_id,object_version)
              LEFT JOIN roots root ON root.sid=s.snapshot_id AND root.rid=r.release_id
             WHERE s.snapshot_id=ANY(%(ids)s) GROUP BY s.snapshot_id
        ), related_releases AS MATERIALIZED (
            -- One scan for the logical documents in scope, including successors whose own
            -- snapshot is outside the filter. Never join every source back to the audit table.
            SELECT e.entity_id AS rid, e.details->>'logical_document_id' AS logical_id
              FROM audit_events e WHERE e.entity_type='release' AND e.event_type='release_published'
               AND e.details->>'logical_document_id'=ANY(ARRAY(SELECT DISTINCT logical_id FROM roots WHERE logical_id<>''))
        ), activated AS MATERIALIZED (
            SELECT DISTINCT a.details->>'release_id' AS rid FROM audit_events a
             WHERE a.entity_type='object' AND a.event_type='published'
               AND a.details->>'release_id'=ANY(ARRAY(SELECT rid FROM related_releases))
               AND COALESCE(a.details->>'historical_recovery','false')<>'true'
               AND COALESCE(a.details->>'registry_preserved','false')<>'true'
        ), registered AS MATERIALIZED (
            SELECT DISTINCT r.release_id AS rid FROM publication_registry r WHERE r.state='active'
               AND r.release_id=ANY(ARRAY(SELECT rid FROM related_releases))
        ), logical_state AS MATERIALIZED (
            SELECT e.logical_id,md5(jsonb_agg(jsonb_build_array(e.rid,rel.status,
                    g.rid IS NOT NULL,a.rid IS NOT NULL) ORDER BY e.rid)::text) AS basis
              FROM related_releases e JOIN publication_releases rel ON rel.release_id=e.rid
              LEFT JOIN registered g ON g.rid=e.rid LEFT JOIN activated a ON a.rid=e.rid GROUP BY e.logical_id
        ), lineage AS (
            SELECT q.sid,md5(jsonb_agg(jsonb_build_array(q.logical_id,l.basis) ORDER BY q.logical_id)::text) AS basis
              FROM (SELECT DISTINCT sid,logical_id FROM roots WHERE logical_id<>'') q
              JOIN logical_state l ON l.logical_id=q.logical_id GROUP BY q.sid
        )
        SELECT w.sid, COALESCE(h.valid,true) AND COALESCE(p.valid,true) AS valid,
               h.basis AS release_basis,p.basis AS registry_basis,l.basis AS lineage_basis
          FROM wanted w LEFT JOIN history h USING(sid) LEFT JOIN pointers p USING(sid) LEFT JOIN lineage l USING(sid)
        """


def release_bases(con, ids):
    """One fingerprint per source, no object JSON or member lists across the connection.

    The native store has no single counter covering registry, releases and source binding.
    Its compact sides, release receipt cardinality and successor activation all participate.
    A concurrent change is observed wholly before/after this repeatable read.
    """
    if not ids:
        return {}
    rows = con.execute(RELEASE_BASES_SQL, {'ids':ids}).fetchall()
    return {r['sid']:r for r in rows}


def published_objects(store, con, sid, built):
    """Missing or conflicting publication evidence makes this source's count unknown."""
    tuples = [(row['object_id'], row['object_version'], row['content_hash']) for row in built]
    publications = store.object_publication_membership(sid, tuples, connection=con)
    result = []
    for row, identity in zip(built, tuples, strict=True):
        fact = publications.get(identity)
        if fact is None:
            return None
        same_version = (fact['registry_snapshot_id'] == sid and fact['registry_object_version'] == identity[1])
        if same_version and fact['registry_state'] == 'active':
            if (fact['registry_content_hash'] != identity[2] or not fact['registry_has_release_item']
                    or fact['registry_release_id'] != fact['release_id'] or fact['release_status'] != 'published'):
                return None
            result.append({**row, 'release_id':fact['registry_release_id']})
        elif fact['release_id'] and not (
            fact['release_status'] == 'withdrawn' or fact['withdrawn_at'] or fact['successor_release_id']
            or fact['later_logical_release_id'] or fact['historical_recovery'] and fact['registry_preserved']
            or same_version and fact['registry_state'] == 'emergency_unpublished'
        ):
            return None
    return result
