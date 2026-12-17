"""Native PostgreSQL proof of withdrawal and the complete recoverable lifecycle.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.semantic_fixture_support import bind_fixture_selections
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from copy import deepcopy
import re
from threading import Event
from html.parser import HTMLParser
import shutil

import pytest
from fastapi.testclient import TestClient

from src.settings.api_access_v1 import PostgresApiAccessStore
from src.audit_retention_v1 import AuditRetentionService
from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError, PostgresCanonicalPublicationStore
from tests.production_support import application_for
from src.operations_console_v1 import PRE_REVIEW_BLOCKED
from src.product_api_v1 import create_product_app
from src.product_security_v1 import TenantRegistry
from src.publication.publish_readiness_ui_v1 import install_publish_readiness_ui
from src.usage_ledger_v1 import UsageLedger
from src.workflows.workflow_badge_counts_postgres_v1 import FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole
from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter, backup_workflow_chain, restore_workflow_chain
from src.workflows.workflow_document_concurrency_v1 import PostgresConcurrentWorkflowDocumentStore
from src.workflows.workflow_identity_cutover_v1 import CutoverPostgresWorkflowIdentityStore
from src.workflows.workflow_remaining_cutover_v1 import PostgresAuditRegistry
from src.workflows.workflow_remaining_postgres_v1 import PostgresWorkflowRemainingStore
from src.workflows.workflow_review_postgres_v1 import PostgresWorkflowReviewStore
from src.workflows.workflow_transaction_v1 import bind_workflow_stores
from tests.test_api_access_lifecycle_v1 import _provision
from tests.test_workflow_access_recovery_v1 import assert_restored_access
from tests.test_api_access_product_v1 import _paths
from tests.test_logical_document_withdrawal_v1 import _publish, _active_object_ids
from tests.test_publication_chain_recovery_v1 import FakeBlobStore
from tests.test_vsa_publish_readiness_ui_v1 import HTML_FIXTURE, TEST_PASSWORD, _complete_review
from tests.test_workflow_audit_retention_v1 import Archive
from tests.test_workflow_chain_recovery_v1 import expected_restored_workflow, _install_schema, recovery_postgres  # noqa: F401


def _console(root, config, source):
    from tests.production_support import production_application
    return production_application(root, config, azure=True, immutable_source_store=source,
        processing_binder=bind_fixture_selections, environment={'CONSOLE_PUBLIC_ORIGIN':'https://testserver'}).state.operations_kernel


def _client(console, username="publisher.carla"):
    app = application_for(console, trusted_origin="https://testserver")
    client = TestClient(app, base_url="https://testserver", headers={"Origin": "https://testserver"})
    assert client.post("/login", data={"username": username, "password": TEST_PASSWORD}, follow_redirects=False).status_code == 303
    return client


def _ingest(console, accounts, title, version, prior=None):
    bind_fixture_selections(console)
    import uuid
    with TestClient(application_for(console, trusted_origin="https://testserver"),
                    base_url="https://testserver", headers={"Origin": "https://testserver"}) as client:
        response = client.post("/login", data={"username": accounts["researcher"]["username"], "password": TEST_PASSWORD},
                               follow_redirects=False)
        assert response.status_code == 303
        response = client.post("/ingest", data={
            "ingest_kind": "new_version" if prior else "new", "replaces_document": prior or "",
            "title": title, "version": version, "date": "2026-09-01",
            "live_url": f"https://example.test/{title}", "class_": "richtlijn", "family": "continentie",
            "named_reviewers": [accounts["researcher"]["account_id"], accounts["reviewer"]["account_id"]],
            "review_option": "one_other", "review_reviewers": [accounts["reviewer"]["account_id"]],
            "command_id": "receipt-" + uuid.uuid4().hex,
        }, files={"file": (f"source-{title}-{version}.html",
            HTML_FIXTURE.read_bytes() + f"<!-- {title} {version} -->".encode(), "text/html")}, follow_redirects=False)
        assert response.status_code == 303, response.text
        from urllib.parse import urlparse, parse_qs
        sid = parse_qs(urlparse(response.headers["location"]).query)["document"][0]
        assert console.snapshot_objects(sid) == []
        assert not console._envelope(sid).get("processing_attempts")
        from tests.test_review_formation_problems import execute
        execute(console, sid, accounts['researcher']['account_id'], 'start-' + uuid.uuid4().hex)
        assert console._envelope(sid)["processing_attempts"][-1]["state"] == "succeeded"
    receipt = {"snapshot_id": sid}
    return console._envelope(receipt["snapshot_id"])



def _complete_review_http(console, accounts, receipt):
    """Human actions traverse rendered forms and installed HTTP command routes."""
    import re
    from src.vorming.passage_register_v1 import passage_register_of
    from src.review.review_disposition_v1 import definitive_review_disposition
    from src.operations_console_v1 import review_lane
    sid = receipt["snapshot_id"]
    reviewer = _client(console, accounts["reviewer"]["username"])
    target = next(obj for obj in console.snapshot_objects(sid) if obj.get("object_type") == "unclassified")
    requests = []
    def decide(obj, decision, **fields):
        detail = reviewer.get("/review", params={"document": sid, "object": obj["object_id"]})
        assert detail.status_code == 200, detail.text
        revision = re.search(r'name="snapshot_revision" value="([^"]+)"', detail.text)
        assert revision, "rendered review form must own the posted revision"
        interaction = re.search(r'name="interaction_id" value="([^"]+)"', detail.text)
        response = reviewer.post("/review", data={
            "snapshot_id": sid, "object_id": obj["object_id"], "decision": decision,
            "suitability": "ja", "snapshot_revision": revision.group(1),
            "interaction_id": interaction.group(1) if interaction else "",
            **fields,
        }, follow_redirects=False)
        assert response.status_code == 303, response.text
        requests.append((obj["object_id"], decision))
    decide(target, "approve", confirmed_object_type="explanation", applicable="yes",
           complete="yes", placed_correctly="yes", evidence_not_applicable="yes")
    for obj in console.snapshot_objects(sid):
        if obj["object_id"] == target["object_id"] or passage_register_of(obj).get("status") != "selected_as_candidate":
            continue
        if (obj.get("governance") or {}).get("validation_status") in {"approved", "rejected", "superseded"}:
            continue
        decide(obj, "reject", comment="Testfixture: kandidaat definitief afgehandeld.")
    for obj in console.snapshot_objects(sid):
        if obj.get("object_type") == "document" or review_lane(obj) == "fast" or definitive_review_disposition(obj)["final"]:
            continue
        decide(obj, "reject", eindoordeel="afwijzen", comment="Testfixture: bronpassage definitief afgehandeld.")
    assert requests
    print("HUMAN_REVIEW_HTTP_EVIDENCE=" + str({"snapshot_id": sid, "commands": len(requests)}))

def _publish_http(console, client, accounts, receipt):
    _complete_review_http(console, accounts, receipt)
    response = client.post("/publish/document-release", data={"snapshot_id": receipt["snapshot_id"], "publish_confirmed": "yes"}, follow_redirects=False)
    assert response.status_code == 303, response.text
    return console.canonical_publication_store.release_for_snapshot(receipt["snapshot_id"])


def _api(root, config, source):
    root.mkdir(parents=True, exist_ok=True)
    paths = _paths(root)
    return TestClient(create_product_app(
        "real", paths=paths, tenant_registry=TenantRegistry([]),
        api_access_store=PostgresApiAccessStore(config), api_access_mode="postgres",
        canonical_publication_store=PostgresCanonicalPublicationStore(config),
        immutable_source_store=source, usage_ledger=UsageLedger(paths.usage_db),
    ))


def _documents(api, consumer):
    response = api.get("/v1/documents", headers={"Authorization": f"Bearer {consumer.credential}"})
    return response.status_code, sorted(row["document_id"] for row in response.json().get("documents", []))


class _PassageInventory(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.rows = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li" and "data-passage-id" in attrs:
            self.rows.append((attrs["data-passage-id"], attrs["data-passage-category"]))


def _assert_review_projection(console, client, snapshot_id):
    before = deepcopy(console.snapshot_objects(snapshot_id))
    bindings = deepcopy(console.object_review_bindings(snapshot_id))
    dashboard = client.get("/review", params={"document": snapshot_id})
    assert dashboard.status_code == 200
    assert f'data-workboard-document="{snapshot_id}"' in dashboard.text
    assert 'data-personal-state=' in dashboard.text
    assert 'document-disclosure' not in dashboard.text
    assert f'href="/tree?document={snapshot_id}#bewijs"' in dashboard.text
    repair = client.get("/inzicht/document", params={"document": snapshot_id})
    assert repair.status_code == 200
    assert "Bewijs en downloads" in repair.text
    # The diagnosis does not duplicate Review's passage inventory.
    assert _PassageInventory(repair.text).rows == []
    inventory = client.get("/review", params={"document": snapshot_id, "task": "inventory"})
    assert inventory.status_code == 200
    rows = _PassageInventory(inventory.text).rows
    current = {obj["object_id"] for obj in before if obj.get("object_type") != "document"}
    listed = {oid for oid, _ in rows}
    assert len(rows) == len(listed) and listed <= current
    # The personal list holds exactly the reviewer's open knowledge-object work: an object it
    # leaves out offers this reviewer no review action (approved, released or someone else's turn).
    for oid in current - listed:
        other = client.get("/review", params={"document": snapshot_id, "object": oid, "task": "inventory"})
        assert other.status_code == 200
        assert "Dit kennisobject beoordelen" not in other.text
    assert all(category in {"contextual", "batch", "second_review"} for _, category in rows)
    assert console.snapshot_objects(snapshot_id) == before
    assert console.object_review_bindings(snapshot_id) == bindings
    return sorted(rows)


def _as_historical_document(store, release):
    with store._connect() as con:
        row = con.execute("""
            UPDATE audit_events SET details=details-'release_scope'
            WHERE entity_id=%s AND event_type='release_published' AND details->>'release_scope'='document'
            RETURNING details
        """, (release["release_id"],)).fetchone()
        assert row and "object_release" not in row["details"]


def test_http_withdrawal_complete_recovery_and_open_work_resume(recovery_postgres, tmp_path, monkeypatch):
    config = recovery_postgres
    source = FakeBlobStore()
    root = tmp_path / "original"
    console = _console(root, config, source)
    accounts = {
        name: console.create_account(username=username, password=TEST_PASSWORD, roles=roles)
        for name, username, roles in [
            ("researcher", "researcher.anne", ("researcher", "reviewer")),
            ("reviewer", "reviewer.bert", ("reviewer",)),
            ("publisher", "publisher.carla", ("publisher",)),
        ]
    }
    client = _client(console)
    v1 = _ingest(console, accounts, "document-a", "1.0")
    review_client = _client(console, "reviewer.bert")
    _assert_review_projection(console, review_client, v1["snapshot_id"])
    r1 = _publish_http(console, client, accounts, v1)
    _as_historical_document(console.canonical_publication_store, r1)
    published_v1 = deepcopy(console.snapshot_objects(v1["snapshot_id"]))
    assert console.snapshot_objects(v1["snapshot_id"]) == published_v1
    v2 = _ingest(console, accounts, "document-a", "2.0", v1["snapshot_id"])
    _assert_review_projection(console, review_client, v2["snapshot_id"])
    assert console.snapshot_objects(v1["snapshot_id"]) == published_v1
    assert console.document_release_serving_status(v1["snapshot_id"])["serving_status"] == "active"
    r2 = _publish_http(console, client, accounts, v2)
    _as_historical_document(console.canonical_publication_store, r2)
    v3 = _ingest(console, accounts, "document-a", "3.0", v2["snapshot_id"])
    other = _ingest(console, accounts, "document-b", "1.0")
    other_release = _publish_http(console, client, accounts, other)
    assert r1["logical_document_id"] == r2["logical_document_id"] == v3["logical_document_id"]
    pending = deepcopy(console._envelope(v3["snapshot_id"]))
    pending["publication_eligibility"] = PRE_REVIEW_BLOCKED
    pending["processing_blocker"] = {"code": "empty_test_extract"}
    from tests.semantic_fixture_support import install_fixture_history
    install_fixture_history(console, v3["snapshot_id"], [])
    console.workflow_document_store.write_bundle(envelope=pending)
    console.refresh_workflow_documents()
    stale = dict(snapshot_id=v1["snapshot_id"], expected_release_id=r1["release_id"], reason="Source withdrawn", withdraw_confirmed="yes")
    assert client.post("/publish/document-release/withdraw", data=stale).status_code == 409
    assert console.document_release_serving_status(v2["snapshot_id"])["serving_status"] == "active"

    access = PostgresApiAccessStore(config)
    document_ids = tuple({v1["document_id"], v2["document_id"], other["document_id"]})
    active = _provision(access, name="Active", tenant_docs=document_ids, app_docs=document_ids)
    revoked = _provision(access, name="Revoked", tenant_docs=document_ids, app_docs=document_ids)
    access.revoke_credential(actor_id=accounts["publisher"]["account_id"], tenant_id=revoked.tenant_id,
                             application_id=revoked.application_id, credential_id=revoked.credential_id)
    api = _api(tmp_path / "api-before", config, source)
    assert _documents(api, active) == (200, sorted({v2["document_id"], other["document_id"]}))
    assert _documents(api, revoked) == (401, [])
    headers = {"Authorization": f"Bearer {active.credential}"}
    target_url = f"/v1/documents/{v2['document_id']}"
    other_url = f"/v1/documents/{other['document_id']}"
    assert api.get(target_url, headers=headers).status_code == 200
    kept = api.get(other_url, headers=headers).json()
    assert kept["document_id"] == other["document_id"]

    payload = {**stale, "snapshot_id": v2["snapshot_id"], "expected_release_id": r2["release_id"]}
    with monkeypatch.context() as patch:
        patch.setattr(console, "_apply_release_state", lambda *a: (_ for _ in ()).throw(OSError("publication state update unavailable")))
        response = client.post("/publish/document-release/withdraw", data=payload)
    assert response.status_code == 200
    assert 'data-withdrawal-result="pending"' in response.text
    assert _documents(api, active) == (200, [other["document_id"]])
    retired = api.get(target_url, headers=headers)
    assert retired.status_code == 404
    assert retired.json()["detail"]["code"] == "document_not_found"
    remaining = api.get(other_url, headers=headers).json()
    assert remaining == {**kept, "request_id": remaining["request_id"]}
    assert client.post("/publish/document-release/withdraw", data=payload).status_code == 200
    with console.canonical_publication_store._connect() as con:
        events = con.execute("SELECT actor,details FROM audit_events WHERE entity_id=%s AND event_type='release_withdrawn'", (r2["release_id"],)).fetchall()
    assert len(events) == 1
    assert events[0]["actor"] == "publisher.carla"
    assert events[0]["details"]["reason"] == payload["reason"]
    page = client.get("/publish")
    assert page.status_code == 200
    assert 'data-publication-state="withdrawn"' in page.text
    assert 'data-publication-state="superseded"' in page.text
    assert page.text.count("data-withdraw-form") == 1  # Only the other active document.
    assert console._envelope(v3["snapshot_id"]) == pending

    registry = PostgresAuditRegistry(console.workflow_remaining_store)
    archived = registry.create(audit_type="experiment", title="Archived evidence", actor_id=accounts["publisher"]["account_id"], payload={"evidence": "exact"})
    live = registry.create(audit_type="experiment", title="Live evidence", actor_id=accounts["publisher"]["account_id"], payload={"evidence": "live"})
    archive = Archive()
    retention = AuditRetentionService(live_store=registry, archive_store=archive, runtime=console.runtime)
    retention.archive(archived["audit_id"], actor_id=accounts["publisher"]["account_id"])
    inventories_before = {
        receipt["snapshot_id"]: _assert_review_projection(console, review_client, receipt["snapshot_id"])
        for receipt in (v1, v2, other)
    }
    review_client.close()
    adapter = PostgresWorkflowRecoveryAdapter(console.canonical_publication_store)
    active_before = console.canonical_publication_store.active_publication_rows()
    assert {row["publication"]["release_id"] for row in active_before} == {other_release["release_id"]}
    before = adapter.export_state()
    path = tmp_path / "complete-lifecycle.zip"
    manifest = backup_workflow_chain(path, database=adapter, source_store=source, audit_archive_store=archive)
    assert len(manifest["blobs"]) == 4
    api.close()
    client.close()
    shutil.rmtree(root)  # No original Console files or cached source bytes survive.
    _install_schema(config.dsn)
    target_sources, target_audits = FakeBlobStore(), Archive()
    result = restore_workflow_chain(path, database=adapter, source_store=target_sources, audit_archive_store=target_audits)
    assert result["ok"]
    after = adapter.export_state()
    assert after["workflow_tables"] == expected_restored_workflow(before)
    assert after["tables"] == before["tables"]
    assert_restored_access(before, after)
    assert target_sources.blobs == source.blobs

    fresh = _console(tmp_path / "restored", config, target_sources)
    bind_fixture_selections(fresh)
    fresh.reconcile_durable_publications()
    restarted_client = _client(fresh)
    restored_review_client = _client(fresh, "reviewer.bert")
    for sid, inventory in inventories_before.items():
        assert _assert_review_projection(fresh, restored_review_client, sid) == inventory
    restored_review_client.close()
    restarted_api = _api(tmp_path / "api-restored", config, target_sources)
    assert _documents(restarted_api, active) == (401, [])
    scope = dict(actor_id=accounts["publisher"]["account_id"], tenant_id=active.tenant_id,
                 application_id=active.application_id)
    access.set_application_state(**scope, expected_version=2, target_state="ACTIVE")
    replacement = access.issue_credential(**scope)
    assert _documents(restarted_api, active) == (401, [])
    assert _documents(restarted_api, replacement) == (200, [other["document_id"]])
    assert _documents(restarted_api, revoked) == (401, [])
    assert fresh.canonical_publication_store.active_publication_rows() == active_before
    restored_headers = {"Authorization": f"Bearer {replacement.credential}"}
    assert restarted_api.get(target_url, headers=restored_headers).status_code == 404
    restored_doc = restarted_api.get(other_url, headers=restored_headers).json()
    assert restored_doc == {**kept, "request_id": restored_doc["request_id"]}
    assert fresh.document_release_serving_status(v2["snapshot_id"]) == {"release_status": "withdrawn", "serving_status": "inactive"}
    for receipt in (v1, v2):
        assert fresh.publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=receipt["snapshot_id"])["status"] == "BLOCKED"
    assert restarted_client.post("/publish/document-release/withdraw", data=payload).status_code == 200
    assert _documents(restarted_api, replacement) == (200, [other["document_id"]])
    fresh_registry = PostgresAuditRegistry(fresh.workflow_remaining_store)
    restored_retention = AuditRetentionService(live_store=fresh_registry, archive_store=target_audits, runtime=fresh.runtime)
    assert fresh_registry.get_audit(live["audit_id"]) == live
    assert restored_retention.load_archived(archived["audit_id"]) == archived
    assert restored_retention.restore(archived["audit_id"], actor_id=accounts["publisher"]["account_id"]) == archived
    researcher_client = _client(fresh, "researcher.anne")
    resumed = researcher_client.post("/tree/reprocess", data={"snapshot_id": v3["snapshot_id"]}, follow_redirects=False)
    assert resumed.status_code == 404
    assert not fresh.snapshot_objects(v3["snapshot_id"])
    from tests.test_review_formation_problems import execute
    execute(fresh, v3["snapshot_id"], accounts["researcher"]["account_id"], 'recover-v3')
    assert fresh.snapshot_objects(v3["snapshot_id"])
    _assert_review_projection(fresh, researcher_client, v3["snapshot_id"])
    resumed_envelope = fresh._envelope(v3["snapshot_id"])
    for key in ("snapshot_id", "logical_document_id", "working_revision_id", "working_revision_number", "sha256"):
        assert resumed_envelope[key] == pending[key]
    assert _documents(restarted_api, replacement) == (200, [other["document_id"]])


def _kernel_publish(store, number):
    return _publish(store, logical_document_id="logical", working_revision_id=f"w{number}",
                    snapshot_id=f"s{number}", release_id=f"r{number}", release_version=str(number),
                    document_id="document", checksum=str(number) * 64,
                    published_at=f"2026-09-01T00:00:0{number * 2}+00:00", object_ids=[f"o{number}"])


def _kernel_withdraw(store):
    return store.withdraw_logical_document(logical_document_id="logical", expected_release_id="r1",
                                           actor="publisher", reason="reason", withdrawn_at="2026-09-01T00:00:03+00:00")


@pytest.mark.parametrize("first", ["publish", "withdraw", "first_publish"])
def test_publish_and_withdraw_serialize_across_connections(recovery_postgres, monkeypatch, first):
    winner, loser = (PostgresCanonicalPublicationStore(recovery_postgres) for _ in range(2))
    if first != "first_publish":
        _kernel_publish(winner, 1)
    reached, release, attempted = Event(), Event(), Event()
    original_audit = winner._audit
    def hold_before_commit(con, **kwargs):
        original_audit(con, **kwargs)
        if kwargs["event_type"] in {"release_published", "release_withdrawn"}:
            reached.set()
            assert release.wait(10)
    monkeypatch.setattr(winner, "_audit", hold_before_commit)
    original_connect = loser._connect
    @contextmanager
    def observed_connect():
        with original_connect() as con:
            class Connection:
                def transaction(self):
                    return con.transaction()
                def execute(self, query, params=None):
                    if "pg_advisory_xact_lock" in query:
                        attempted.set()
                    return con.execute(query, params)
            yield Connection()
    monkeypatch.setattr(loser, "_connect", observed_connect)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(_kernel_withdraw, winner) if first == "withdraw" else pool.submit(_kernel_publish, winner, 1 if first == "first_publish" else 2)
        try:
            assert reached.wait(10)
            b = pool.submit(_kernel_withdraw, loser) if first == "publish" else pool.submit(_kernel_publish, loser, 2)
            assert attempted.wait(10)
            with pytest.raises(TimeoutError):
                b.result(timeout=0.1)
        finally:
            release.set()
        a.result(timeout=10)
        if first == "publish":
            with pytest.raises(CanonicalPublicationStoreError, match="canonical_expected_release_changed"):
                b.result(timeout=10)
        else:
            b.result(timeout=10)
    assert _active_object_ids(PostgresCanonicalPublicationStore(recovery_postgres)) == {"o2"}


def test_withdrawal_audit_failure_rolls_back_release_registry_and_evidence(recovery_postgres, monkeypatch):
    store = PostgresCanonicalPublicationStore(recovery_postgres)
    _kernel_publish(store, 1)
    adapter = PostgresWorkflowRecoveryAdapter(store)
    before = adapter.export_state()
    original = store._audit
    def fail_last_audit(con, **kwargs):
        original(con, **kwargs)
        if kwargs["event_type"] == "release_withdrawn":
            raise RuntimeError("audit interruption")
    monkeypatch.setattr(store, "_audit", fail_last_audit)
    with pytest.raises(CanonicalPublicationStoreError, match="canonical_postgres_write_failed"):
        _kernel_withdraw(store)
    assert adapter.export_state()["tables"] == before["tables"]
    assert _active_object_ids(store) == {"o1"}


@pytest.mark.parametrize("damage", [
    '{"release_scope":"unknown"}', '{"release_scope":null}',
    '{"object_release":{}}', '{"release_scope":"document","object_release":null}',
    '{"release_scope":"knowledge_object"}',
])
def test_invalid_release_blocks_replay_successor_withdrawal_and_serving(recovery_postgres, damage):
    store = PostgresCanonicalPublicationStore(recovery_postgres)
    _kernel_publish(store, 1)
    with store._connect() as con:
        con.execute("""
            UPDATE audit_events SET details=(details-'release_scope') || %s::jsonb
            WHERE entity_id='r1' AND event_type='release_published'
        """, (damage,))
    adapter = PostgresWorkflowRecoveryAdapter(store)
    before = adapter.export_state()["tables"]
    for action in (lambda: _kernel_publish(store, 1), lambda: _kernel_publish(store, 2),
                   lambda: _kernel_withdraw(store), lambda: store.publication_source_proofs({("r1", "s1")}),
                   lambda: store.release_for_snapshot("s1")):
        with pytest.raises(CanonicalPublicationStoreError, match="release_scope_invalid:r1"):
            action()
    assert adapter.export_state()["tables"] == before
