"""Bind the shared release rule to canonical evidence in the caller's transaction."""
from collections.abc import Mapping

from src.publication.publication_store_error_v1 import CanonicalPublicationStoreError
from src.publication.release_scope_v1 import active_scope_errors, document_evidence, release_scope


def document_evidence_sql(alias: str) -> str:
    """SQL counterpart to document_evidence for a release_published event.

    Only absent scope is legacy. JSON null and either object marker exclude a document.
    """
    if alias not in ("ev", "later_ev", "pub", "next", "event"):
        raise ValueError("Unknown release event alias")
    return f"""(NOT ({alias}.details ? 'object_release' OR starts_with({alias}.entity_id, 'release-ko-'))
                AND COALESCE({alias}.details->'release_scope', '"document"'::jsonb)='"document"'::jsonb)"""


def verify_release_scopes(con, *, ids=(), snapshot="", document="", objects=(),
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
            WHERE state='active' AND object_id=ANY(%s))
            OR rel.release_id IN (
                SELECT x.release_id FROM publication_release_items x
                JOIN canonical_object_sources y USING (object_id, object_version)
                WHERE y.snapshot_id=NULLIF(%s,'') AND rel.status='published')
            OR rel.release_id IN (
                SELECT entity_id FROM audit_events
                WHERE entity_type='release' AND event_type='release_published'
                  AND (details->>'snapshot_id'=NULLIF(%s,'')
                       OR details->>'logical_document_id'=NULLIF(%s,'')))
        """, (list(ids), list(objects), snapshot, snapshot, document)).fetchall()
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


def snapshot_history(con, snapshot_id, *, include_objects=False, object_release_id=""):
    """Find the newest matching seal without requiring registry or source access.

    A historical document event can prevent edits even without serving proof.
    Only a verified single-object decision can leave the working revision open.
    """
    rows = con.execute("""
        SELECT rel.release_id, rel.release_version, rel.release_owner,
               rel.status, rel.published_at, ev.details,
               (SELECT count(*) FROM audit_events other
                WHERE other.entity_type='release' AND other.event_type='release_published'
                  AND other.entity_id=rel.release_id) AS decisions
        FROM audit_events ev
        JOIN publication_releases rel ON rel.release_id=ev.entity_id
        WHERE ev.entity_type='release' AND ev.event_type='release_published'
          AND ev.details->>'snapshot_id'=%s AND rel.status IN ('published','withdrawn')
        ORDER BY rel.published_at DESC NULLS LAST, rel.release_id
    """, (snapshot_id,)).fetchall()
    object_items = {r["release_id"]: set() for r in rows if r["details"].get("release_scope") == "knowledge_object"}
    if object_items:
        for item in con.execute("""
            SELECT release_id, object_id, object_version, content_hash
            FROM publication_release_items WHERE release_id=ANY(%s)
        """, (list(object_items),)).fetchall():
            object_items[item["release_id"]].add((item["object_id"], item["object_version"], item["content_hash"]))
    result = None
    for row in rows:
        rid, details = row["release_id"], row["details"]
        is_object = rid in object_items
        valid = (release_scope(rid, details, object_items[rid]) if is_object else document_evidence(rid, details))
        if row["decisions"] != 1 or not valid:
            raise CanonicalPublicationStoreError(f"release_scope_invalid:{rid}")
        matches = rid == object_release_id if is_object else not object_release_id
        if result is None and (include_objects or matches):
            result = row
    return result
