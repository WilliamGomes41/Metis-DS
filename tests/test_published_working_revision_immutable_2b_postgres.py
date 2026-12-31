"""Repair #220 PostgreSQL historical release projection regression.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

import json
import os
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalConfig
from src.workflows.workflow_document_concurrency_v1 import (
    PUBLISHED_WORKING_REVISION_IMMUTABLE,
    PostgresConcurrentWorkflowDocumentStore,
)
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from src.workflows.workflow_postgres_migration_v1 import apply_migrations, migration_digest, migration_paths


ROOT = Path(__file__).resolve().parents[1]

pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_opslag,
    pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


def _dsn() -> str:
    value = os.getenv("METIS_TEST_POSTGRES_DSN", "").strip()
    if not value:
        pytest.fail("PostgreSQL was not bootstrapped during collection")
    return value


def _store() -> PostgresConcurrentWorkflowDocumentStore:
    store = PostgresConcurrentWorkflowDocumentStore(PostgresCanonicalConfig(dsn=_dsn()))
    with store._connect() as con:
        paths = migration_paths(ROOT)
        apply_migrations(con, paths=paths, expected_digest=migration_digest(paths))
        con.execute((ROOT / "db" / "schema_v2.sql").read_text(encoding="utf-8"))
    return store


def test_withdrawn_projection_is_not_forced_back_to_published() -> None:
    store = _store()
    token = uuid.uuid4().hex
    snapshot_id = f"snap-{token[:16]}-{token[16:24]}"
    account_id = f"acc-{token[:20]}"
    document_id = f"console-richtlijn-repair2b-{token[:8]}"
    release_id = f"release-{token}"
    release_version = f"1.0-{token[:8]}"
    published_at = "2026-09-16T11:30:00+00:00"

    envelope: dict[str, Any] = {
        "snapshot_id": snapshot_id,
        "source_id": f"src-{token[:16]}",
        "document_id": document_id,
        "title": "Repair 2b PostgreSQL fixture",
        "family": "repair2b",
        "class": "richtlijn",
        "state": "captured_not_published",
        "publication_eligibility": "eligible",
        "content_kind": "html",
        "ingest_kind": "new",
        "version": "1.0",
        "date": "2026-09-16",
        "sha256": token * 2,
        "locator": f"g0-local:sources/private/{token * 2}/fixture.html",
        "immutable_storage_locator": f"azure://aidataservice/canonical-sources/{token * 2}/fixture.html",
        "live_url": "",
        "uploader_account_id": account_id,
        "named_reviewers": [],
        "replaces_snapshot_id": None,
        "object_diff": None,
        "clinical_rereview_required": False,
        "acquired_at": "2026-09-16T11:00:00Z",
        "console_version": "repair2b-test",
    }
    objects = [{
        "object_id": f"{document_id}-object",
        "object_version": "1.0",
        "object_type": "explanation",
        "content": {"clean_text": "Historical release work stays immutable."},
    }]

    try:
        with store._connect() as con:
            con.execute(
                "INSERT INTO workflow.accounts(account_id,username,display_name,roles,password_salt,password_hash,created_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)",
                (account_id, f"repair2b-{token}", "Repair 2b", ["researcher"], "salt", "hash"),
            )
        store.write_bundle(envelope=envelope, objects=objects)

        enriched = store.get_envelope(snapshot_id)
        assert enriched is not None
        assert enriched["logical_document_id"]
        assert enriched["working_revision_id"]
        assert enriched["working_revision_number"] == 1
        assert enriched["topic_id"]

        with store._connect() as con:
            con.execute(
                "INSERT INTO publication_releases(release_id,release_version,release_owner,status,created_at,published_at,withdrawn_at) "
                "VALUES(%s,%s,'publisher','withdrawn',%s,%s,%s)",
                (release_id, release_version, published_at, published_at, published_at),
            )
            con.execute(
                "INSERT INTO audit_events(entity_type,entity_id,entity_version,event_type,actor,event_at,details) "
                "VALUES('release',%s,%s,'release_published','publisher',%s,%s::jsonb)",
                (release_id, release_version, published_at, json.dumps({"snapshot_id": snapshot_id})),
            )

        # Intentionally reconcile from the stale pre-trigger envelope. PostgreSQL
        # owns the lifecycle identity projection and may enrich it independently.
        withdrawn = deepcopy(envelope)
        withdrawn.update({
            "state": "withdrawn",
            "published": False,
            "release_id": release_id,
            "release_version": release_version,
            "published_at": published_at,
            "published_by": "publisher",
        })
        store.write_bundle(envelope=withdrawn)
        stored = store.get_envelope(snapshot_id)
        assert stored is not None
        assert stored["state"] == "withdrawn"
        assert stored["published"] is False
        assert stored["logical_document_id"] == enriched["logical_document_id"]
        assert stored["working_revision_id"] == enriched["working_revision_id"]
        assert stored["working_revision_number"] == enriched["working_revision_number"]
        assert stored["topic_id"] == enriched["topic_id"]
        assert stored["family"] == enriched["family"]

        tampered_identity = deepcopy(stored)
        tampered_identity["logical_document_id"] = "ldoc-forbidden-rewrite"
        with pytest.raises(WorkflowDocumentStoreError, match=PUBLISHED_WORKING_REVISION_IMMUTABLE):
            store.write_bundle(envelope=tampered_identity)
        assert store.get_envelope(snapshot_id)["logical_document_id"] == enriched["logical_document_id"]  # type: ignore[index]

        before = store.list_document_objects(snapshot_id)
        mutated = deepcopy(before)
        mutated[0]["content"]["clean_text"] = "Forbidden historical rewrite"
        with pytest.raises(WorkflowDocumentStoreError, match=PUBLISHED_WORKING_REVISION_IMMUTABLE):
            store.write_bundle(
                envelope=stored,
                objects=mutated,
                expected_revision=store.objects_revision(snapshot_id),
            )
        assert store.list_document_objects(snapshot_id) == before
        assert store.get_envelope(snapshot_id)["state"] == "withdrawn"  # type: ignore[index]
    finally:
        with store._connect() as con:
            con.execute("DELETE FROM workflow.documents WHERE snapshot_id=%s", (snapshot_id,))
            con.execute("DELETE FROM workflow.accounts WHERE account_id=%s", (account_id,))
            con.execute("DELETE FROM audit_events WHERE entity_type='release' AND entity_id=%s", (release_id,))
            con.execute("DELETE FROM publication_releases WHERE release_id=%s", (release_id,))


@pytest.fixture(autouse=True)
def isolated_postgres(complete_postgres):
    """All store connections in this test target its own cloned database."""
    return complete_postgres


@pytest.mark.parametrize("layout", ["inline", "tasks", "compact"])
def test_release_projection_checks_reviewers_and_preserves_owned_rows(
        tmp_path, production_console, monkeypatch, layout):
    from tests.historical_receipt_support import historical_receipt, cutover_attempts
    from tests.test_d5_4_review_interaction_evidence import _system

    if layout != "compact":
        historical_receipt(monkeypatch, tasks=False)
    console, _, sid, _ = _system(tmp_path, production_console=production_console)
    if layout == "tasks":
        archived = console.workflow_document_store.get_envelope(sid)
        archived["semantic_replay"].setdefault("provider_evidence", {})["formation_progress"] = {"done": 1}
        console.workflow_document_store.write_bundle(envelope=archived)
        cutover_attempts(console, sid)
    store = console.workflow_document_store
    original = store.get_envelope(sid)
    release = dict(status="withdrawn", release_id="release-history", release_version="1",
                   release_owner="publisher", published_at="2026-09-16T11:30:00+00:00")
    monkeypatch.setattr(store, "_release_history_locked", lambda con, snapshot_id: release)
    submitted = dict(original, state="withdrawn", published=False, release_id=release["release_id"],
                     release_version="1", published_by="publisher", published_at=release["published_at"])

    def rows():
        with store._connect() as con:
            return [con.execute(f"SELECT xmin::text, to_jsonb(t) AS row FROM workflow.{table} t WHERE snapshot_id=%s ORDER BY 2",
                                (sid,)).fetchall() for table in
                    ("document_reviewers", "processing_attempts", "document_objects")]

    before = rows()
    assert before[0] and before[2]
    assert bool(before[1]) == (layout != "inline")
    store.write_bundle(envelope=submitted)
    assert rows() == before
    assert store.get_envelope(sid) == submitted

    with store._connect() as con:
        con.execute("DELETE FROM workflow.document_reviewers WHERE snapshot_id=%s", (sid,))
    with pytest.raises(WorkflowDocumentStoreError, match="workflow_document_reviewers_authority_mismatch"):
        store.write_bundle(envelope=submitted)
