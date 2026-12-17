"""Bind the shared release rule to canonical evidence in the caller's transaction."""
from collections.abc import Mapping

from src.publication.publication_store_error_v1 import CanonicalPublicationStoreError
from src.publication.release_scope_v1 import active_scope_errors, release_scope


def verify_release_scopes(con, *, ids=(), snapshot="", document="", objects=(), active=False,
                          required=False, expected_scope=None):
    """Check selected releases before filtering by scope, including historical retries."""
    rows = con.execute("""
        SELECT rel.release_id, ev.details, i.object_id, i.object_version, i.content_hash,
               ev.event_id, s.snapshot_id, s.source_checksum, s.source_locator,
               EXISTS (SELECT 1 FROM publication_registry r
                       WHERE r.release_id=rel.release_id AND r.state='active') AS serving
        FROM publication_releases rel
        LEFT JOIN audit_events ev ON ev.entity_type='release' AND ev.entity_id=rel.release_id
            AND ev.event_type='release_published'
        LEFT JOIN publication_release_items i USING (release_id)
        LEFT JOIN canonical_object_sources cs USING (object_id, object_version)
        LEFT JOIN source_snapshots s USING (snapshot_id)
        WHERE rel.release_id=ANY(%s) OR rel.release_id IN (
            SELECT release_id FROM publication_registry
            WHERE state='active' AND (%s OR object_id=ANY(%s)))
            OR rel.release_id IN (
                SELECT x.release_id FROM publication_release_items x
                JOIN canonical_object_sources y USING (object_id, object_version)
                WHERE y.snapshot_id=NULLIF(%s,'') AND rel.status='published')
            OR rel.release_id IN (
                SELECT entity_id FROM audit_events
                WHERE entity_type='release' AND event_type='release_published'
                  AND (details->>'snapshot_id'=NULLIF(%s,'')
                       OR details->>'logical_document_id'=NULLIF(%s,'')))
        """, (list(ids), active, list(objects), snapshot, snapshot, document)).fetchall()
    evidence = {}
    for row in rows:
        rid = row["release_id"]
        event, details, items, _ = evidence.setdefault(rid, (row["event_id"], row["details"], set(), row["serving"]))
        if (not isinstance(details, Mapping) or event != row["event_id"] or not row["object_id"]
                or details.get("snapshot_id") != row["snapshot_id"]
                or (details.get("release_scope") == "knowledge_object" and (
                    details.get("source_sha256") != row["source_checksum"]
                    or details.get("source_locator") != row["source_locator"]))):
            raise CanonicalPublicationStoreError(f"release_scope_invalid:{rid}")
        items.add((row["object_id"], row["object_version"], row["content_hash"]))
    if required:
        for rid in ids:
            if rid not in evidence:
                raise CanonicalPublicationStoreError(f"release_scope_invalid:{rid}")
    for rid, (_, details, items, serving) in evidence.items():
        scope = release_scope(rid, details, items)
        if not scope:
            raise CanonicalPublicationStoreError(f"release_scope_invalid:{rid}")
        if (expected_scope and serving and scope != expected_scope
                and (snapshot == details["snapshot_id"] or document and document == details.get("logical_document_id"))):
            raise CanonicalPublicationStoreError("canonical_active_release_scope_conflict")
    for error in active_scope_errors({rid: details for rid, (_, details, _, serving) in evidence.items() if serving}):
        raise CanonicalPublicationStoreError(error)
