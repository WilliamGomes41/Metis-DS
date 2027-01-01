"""Proof across real object publication, replay, backup, restore and Product API.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.document_admission_support import admit_test_document
from copy import deepcopy
from itertools import product
import json

import pytest
from fastapi.testclient import TestClient

from src.integrity_kernel import stable_hash
from src.operations_console_v1 import ConsoleError
from src.product_api_v1 import create_product_app
from src.publication import object_release_v1 as pilot
from src.publication.canonical_publication_postgres_v1 import (
    CanonicalPublicationStoreError, PostgresCanonicalPublicationStore,
)
from src.publication.publication_chain_recovery_v1 import (
    PostgresPublicationBackupAdapter, backup_publication_chain, check_chain_integrity, restore_publication_chain,
)
from src.publication.release_scope_v1 import document_evidence
from src.settings.api_access_v1 import PostgresApiAccessStore
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from tests.postgres_support import database
from tests.test_human_annotation_review_postgres import approve
from tests.test_logical_document_withdrawal_v1 import _publish
from tests.test_product_api_postgres_authority_v1 import _paths
from tests.test_publish_knowledge_object_postgres import _approve_successor_version, _build_case, _selection, _session
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore


def test_document_history_matches_python_evidence(production_console):
    console = production_console()
    values = ("document", "knowledge_object", None, "other", False, {}, [])
    scopes = [{}] + [{"release_scope": value} for value in values]
    markers = [{}, {"object_release": None}, {"object_release": {}}]
    cases = product(("release-", "release-ko-"), scopes, markers)
    events = [
        (f"{prefix}{index}", {"snapshot_id": f"snapshot-{index}", **scope, **marker})
        for index, (prefix, scope, marker) in enumerate(cases)
    ]
    with console.canonical_publication_store._connect() as con:
        for rid, details in events:
            con.execute("""
                INSERT INTO audit_events (entity_type, entity_id, event_type, actor, details)
                VALUES ('release', %s, 'release_published', 'test', %s::jsonb)
            """, (rid, json.dumps(details)))

    history = console.published_snapshot_ids([details["snapshot_id"] for _, details in events])
    assert len(history) == 2  # Only legacy and explicit documents without either object marker.
    for rid, details in events:
        assert (details["snapshot_id"] in history) == document_evidence(rid, details), (rid, details)


def test_object_scope_restore_and_tampered_replay(production_console, postgres_template, tmp_path):
    console, sid, a, b, actor_id, reviewer, _, _ = _build_case(production_console, tmp_path)
    client = _session(console, "publisher", "test-publisher-pass")
    store = console.canonical_publication_store
    adapter = PostgresPublicationBackupAdapter(store)
    prior = _selection(client, sid, a["object_id"])
    first = pilot.publish(console, actor_id=actor_id, selection=prior)
    approve(console, sid, b["object_id"], reviewer)
    peer = _selection(client, sid, b["object_id"])
    second = pilot.publish(console, actor_id=actor_id, selection=peer)
    _approve_successor_version(console, sid, a["object_id"], reviewer)
    current = _selection(client, sid, a["object_id"], expected_release_id=first)
    successor = pilot.publish(console, actor_id=actor_id, selection=current)
    pilot.withdraw(console, actor_id=actor_id, snapshot_id=sid, object_id=b["object_id"],
                   object_version=peer["object_version"], release_id=second, reason="Test withdrawal")
    access = PostgresApiAccessStore(store.config)
    credential = access.provision_consumer(
        actor_id=actor_id, tenant_name="Test", tenant_content_scope="RESOURCE_SET",
        tenant_document_ids=[a["document_id"]], tenant_scopes=["knowledge:read"], tenant_requests_per_minute=30,
        tenant_max_top_k=5, application_name="Test", environment="TEST", application_content_scope="RESOURCE_SET",
        application_document_ids=[a["document_id"]], application_scopes=["knowledge:read"],
        application_requests_per_minute=30, application_max_top_k=5,
    )

    def output(authority, sources):
        app = create_product_app("real", paths=_paths(tmp_path), api_access_mode="postgres",
                                 api_access_store=access, canonical_publication_store=authority,
                                 immutable_source_store=sources)
        with TestClient(app, headers={"Authorization": f"Bearer {credential.credential}"}) as api:
            assert api.get("/v1/knowledge/" + b["object_id"]).status_code == 404
            response = api.get("/v1/knowledge/" + a["object_id"])
            assert response.status_code == 200
            data = response.json()
            assert data["release"]["release_id"] == successor
            assert data["object_version"] == current["object_version"] != prior["object_version"]
            return {key: value for key, value in data.items() if key != "request_id"}

    before = adapter.export_state()
    archive = tmp_path / "objects.zip"
    backup_publication_chain(archive, database=adapter, source_store=console.immutable_source_store)
    expected = output(store, console.immutable_source_store)
    dsn, template = postgres_template
    with database(dsn, template=template) as config:
        target = PostgresPublicationBackupAdapter(PostgresCanonicalPublicationStore(config))
        sources = MemorySourceStore()
        restore_publication_chain(archive, database=target, source_store=sources)
        assert target.export_state()["tables"] == before["tables"]
        reopened = PostgresCanonicalPublicationStore(config)
        assert reopened.active_publication_rows() == store.active_publication_rows()
        assert output(reopened, sources) == expected

        _publish(reopened, logical_document_id="other", working_revision_id="other-revision",
                 snapshot_id="other-snapshot", release_id="other-release", release_version="1",
                 document_id="other-doc", checksum="b" * 64, published_at="2026-09-01T00:00:02+00:00",
                 object_ids=["other-item"])
        assert check_chain_integrity(target.export_state())["ok"]
        with reopened._connect() as con:
            con.execute("""UPDATE audit_events SET details=details || jsonb_build_object('logical_document_id', %s::text)
                           WHERE entity_id='other-release' AND event_type='release_published'""",
                        (console._envelope(sid)["logical_document_id"],))
        report = check_chain_integrity(target.export_state())
        assert any(error.startswith("canonical_active_release_scope_conflict:") for error in report["errors"])
        with pytest.raises(CanonicalPublicationStoreError, match="canonical_active_release_scope_conflict"):
            reopened.publication_source_proofs({(successor, sid), ("other-release", "other-snapshot")})

    for rid in (first, second, successor):
        for count in (None, True, 1.0):
            state = deepcopy(before)
            details = next(e["details"] for e in state["tables"]["audit_events"]
                           if e["entity_id"] == rid and e["event_type"] == "release_published")
            if count is None:
                del details["item_count"]
            else:
                details["item_count"] = count
            assert f"release_scope_invalid:{rid}" in check_chain_integrity(state)["errors"]

    state = deepcopy(before)
    proof = next(e["details"]["object_release"] for e in state["tables"]["audit_events"]
                 if e["entity_id"] == successor and e["event_type"] == "release_published")
    del proof["package"]["context"]["supporting_evidence_not_applicable"]
    proof["selection"]["package_hash"] = stable_hash(proof["package"])
    assert f"release_scope_invalid:{successor}" in check_chain_integrity(state)["errors"]

    for relation in ("predecessor", "dependencies"):
        state = deepcopy(before)
        proof = next(e["details"]["object_release"] for e in state["tables"]["audit_events"]
                     if e["entity_id"] == successor and e["event_type"] == "release_published")
        package = proof["package"]
        if relation == "predecessor":
            package["predecessor"]["content_hash"] = "0" * 64
            error = f"release_link_invalid:{successor}:{first}"
        else:
            package["dependencies"] = [{**{key: peer[key] for key in (
                "object_id", "object_version", "snapshot_id", "content_hash",
            )}, "release_id": second, "source_checksum": package["source"]["source_sha256"]}]
            error = f"release_dependency_invalid:{successor}:{second}"
        proof["selection"]["package_hash"] = stable_hash(package)
        assert error in check_chain_integrity(state)["errors"]

    # A forged object marker must not exempt a snapshot from the workflow
    # write guard. Even an older invalid event must survive a newer valid one.
    workflow = console.workflow_document_store
    envelope = workflow.get_envelope(sid)
    original = workflow.list_document_objects(sid)
    with store._connect() as con:
        con.execute("""UPDATE audit_events SET details=jsonb_set(details,'{object_release}','{}'::jsonb)
                       WHERE entity_id=%s AND event_type='release_published'""", (first,))
    with pytest.raises(WorkflowDocumentStoreError, match=f"release_scope_invalid:{first}"):
        admit_test_document(workflow, envelope=envelope, objects=[])
    assert workflow.list_document_objects(sid) == original
    with pytest.raises(CanonicalPublicationStoreError, match=f"release_scope_invalid:{first}"):
        store.release_for_snapshot(sid)

    first_details = next(e["details"] for e in before["tables"]["audit_events"]
                         if e["entity_id"] == first and e["event_type"] == "release_published")
    with store._connect() as con:
        con.execute("""UPDATE audit_events SET details=%s::jsonb
                       WHERE entity_id=%s AND event_type='release_published'""", (json.dumps(first_details), first))
        con.execute("""UPDATE audit_events SET details=details-'release_scope'-'object_release'
                       WHERE entity_id=%s AND event_type='release_published'""", (successor,))
    damaged = adapter.export_state()
    assert f"release_scope_invalid:{successor}" in check_chain_integrity(damaged)["errors"]
    with pytest.raises(CanonicalPublicationStoreError, match="release_scope_invalid"):
        store.publication_source_proofs({(successor, sid)})
    with pytest.raises(ConsoleError, match="release_scope_invalid"):
        pilot.publish(console, actor_id=actor_id, selection=current)
    assert adapter.export_state()["tables"] == damaged["tables"]
