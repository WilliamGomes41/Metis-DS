"""One knowledge-object release through PostgreSQL, Review, console and Product API.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import re
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src import request_diagnostics_v1 as diagnostics
from src.operations_console_v1 import ConsoleError
from src.product_api_v1 import create_product_app
from src.publication import object_bundle_v1, object_release_v1 as pilot
from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError
from src.settings.api_access_v1 import CHECK_SCOPE, PostgresApiAccessStore
from tests.production_support import application_for, production_application, restart_production
from tests.test_human_annotation_review_postgres import (
    approve, correction_request, execute_build, save_second_claim, saved_source,
)
from tests.test_product_api_postgres_authority_v1 import _paths
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore

pytestmark = [
    pytest.mark.release_control_scope_belofte, pytest.mark.release_control_opslag,
    pytest.mark.release_control_toegang, pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop, pytest.mark.release_control_releasebewijs,
]
ORIGIN = "https://testserver"
AZURE_ORIGIN = "https://console.example.test"
SOURCE = {"license": "Synthetic test data", "author": "Metis test team", "persistent_id": "urn:metis:test:annotation"}


def _session(console, username, password, *, origin=ORIGIN):
    client = TestClient(application_for(console), headers={"Origin": origin})
    response = client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
    assert response.status_code == 303, response.text
    return client


def _post(client, selection):
    return client.post("/publish/knowledge-object", data=selection)


def _selection(publisher, sid, oid, *, label="Intern testkanaal", expected_release_id=""):
    params = {"document": sid, "confirm_object": oid}
    if expected_release_id:
        params["expected_release_id"] = expected_release_id
    result = publisher.get("/publish", params=params)
    assert result.status_code == 200, result.text
    class ConfirmationForm(HTMLParser):
        active = False

        def handle_starttag(self, tag, attributes):
            fields = dict(attributes)
            if tag == "form" and fields.get("action") == "/publish/knowledge-object":
                self.active = True
            if self.active and tag == "input" and fields.get("type") == "hidden":
                selection[fields["name"]] = fields["value"]

        def handle_endtag(self, tag):
            if tag == "form":
                self.active = False

    selection = {}
    ConfirmationForm().feed(result.text)
    fields = set(pilot.SELECTION_FIELDS)
    if expected_release_id:
        fields.add("expected_release_id")
        assert "Vervanging bevestigen" in result.text
        assert "Actieve voorganger" in result.text and "Goedgekeurde opvolger" in result.text
    assert set(selection) == fields, result.text
    assert label in result.text
    return selection


def _build_case(production_console, tmp_path, *, approve_first=True, azure=False):
    blob = MemorySourceStore()
    console, actor, sid, original = saved_source(
        production_console, tmp_path, context_function="supported_by", for_build=False,
        immutable_source_store=blob, azure=azure,
    )
    save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    reviewer = console._envelope(sid)["named_reviewers"][0]
    candidates = [obj for obj in console.snapshot_objects(sid) if obj.get("metadata", {}).get("human_annotation")]
    a, b = sorted(candidates, key=lambda row: row["content"]["clean_text"], reverse=True)
    assert a["content"]["clean_text"].startswith("De kwetsbare huid")
    if approve_first:
        approve(console, sid, a["object_id"], reviewer)
    publisher = console.create_account("publisher", "test-publisher-pass", roles=("publisher",))
    digest = console._envelope(sid)["sha256"]
    setting = "METIS_KO_RELEASE_SOURCES" if azure else "CONSOLE_TEST_KO_RELEASE_SOURCES"
    settings = {setting: json.dumps({digest: SOURCE})}
    restored = production_application(
        console.root, console.workflow_document_store.config, environment=settings, azure=azure,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=blob,
    ).state.operations_kernel
    return restored, sid, a, b, publisher["account_id"], reviewer, settings, original


@pytest.fixture
def case(production_console, tmp_path):
    return _build_case(production_console, tmp_path)


def assert_preview_unpublished(store):
    with store._connect() as con:
        for query in ("SELECT 1 FROM publication_releases",
                      "SELECT 1 FROM audit_events WHERE event_type='release_published'"):
            assert con.execute(query).fetchone() is None
    assert store.active_publication_rows() == []
    return datetime.now(timezone.utc)


def assert_published_evidence(store, release, after_preview):
    with store._connect() as con:
        rows = con.execute("""
            SELECT r.release_version, r.published_at, e.event_at, e.entity_version
            FROM publication_releases r JOIN audit_events e ON e.entity_id=r.release_id
            WHERE r.release_id=%s AND e.entity_type='release' AND e.event_type='release_published'
        """, (release["release_id"],)).fetchall()
    row, = rows
    assert row["release_version"] == row["entity_version"] == release["release_version"] != "preview"
    assert after_preview <= row["published_at"] == row["event_at"] == datetime.fromisoformat(release["published_at"])


@pytest.mark.parametrize("azure", [False, True])
def test_publish_exact_ko_in_open_workflow_and_replay_through_restart(production_console, tmp_path, azure):
    console, sid, a, b, actor_id, reviewer, settings, _ = _build_case(production_console, tmp_path, azure=azure)
    origin = AZURE_ORIGIN if azure else ORIGIN
    channel = "production" if azure else "internal_test"
    aid, bid = a["object_id"], b["object_id"]
    assert bid in console.consider_publish(actor_id=actor_id, snapshot_id=sid)["unresolved_review_object_ids"]
    client = _session(console, "publisher", "test-publisher-pass", origin=origin)
    selection = _selection(client, sid, aid, label="Productie" if azure else "Intern testkanaal")
    assert selection["channel"] == channel
    after_preview = assert_preview_unpublished(console.canonical_publication_store)

    bad = _post(client, {**selection, "content_hash": "0" * 64})
    assert bad.status_code == 409, bad.text
    assert client.post("/publish/knowledge-object", data=selection, headers={"Origin": "https://other.invalid"}).status_code == 403
    no_publisher = _session(console, "reviewer", "human-build-secret", origin=origin)
    assert _post(no_publisher, selection).status_code >= 400

    store = console.canonical_publication_store
    assert store.active_publication_rows() == []
    if azure:
        assert _post(client, {**selection, "channel": "internal_test"}).status_code == 409
        with pytest.raises(ValueError, match="object_release_requires_azure_publication_authority"):
            pilot.configure_production(console, next(iter(settings.values())), running_in_azure=False)
        from src.integrity_kernel import stamp_canonical_hashes
        from tests.test_product_api_postgres_authority_v1 import _object

        envelope = console._envelope(sid)
        sha, locator = envelope["sha256"], envelope["immutable_storage_locator"]
        legacy = _object()
        legacy.update(object_id="legacy-object", document_id="legacy-document")
        legacy["source"]["source_checksum"] = sha
        store.persist_published_release(
            logical_document_id="legacy-logical", working_revision_id="legacy-working",
            snapshot_id="legacy-source", release_id="legacy-release", release_version="1",
            release_owner="test", source_sha256=sha, source_locator=locator,
            published_at="2026-10-20T12:00:00+00:00",
            objects=[stamp_canonical_hashes(legacy)],
        )
    with store._connect() as con:
        build_count = con.execute(
            "SELECT count(*) AS n FROM workflow.annotation_build_commands WHERE snapshot_id=%s", (sid,)
        ).fetchone()["n"]
    with ThreadPoolExecutor(2) as concurrent:
        responses = list(concurrent.map(lambda _: _post(client, selection), range(2)))
    assert all(result.status_code == 200 for result in responses), [result.text for result in responses]
    releases = [re.search(r'data-ko-release="([^"]+)"', result.text).group(1) for result in responses]
    release_id = releases[0]
    assert releases == [release_id] * 2
    assert _post(client, {**selection, "package_hash": "0" * 64}).status_code == 409
    assert store.active_object_releases(sid, channel=channel) == {(aid, selection["object_version"]): release_id}
    assert store.active_object_release_dependencies({(aid, a["object_version"])}, channel=channel) == {}
    dependency = store.active_object_release_dependencies({(aid, selection["object_version"])}, channel=channel)
    assert dependency[(aid, selection["object_version"])]["binding"] == {
        "object_id": aid, "object_version": selection["object_version"],
        "content_hash": selection["content_hash"], "release_id": release_id, "snapshot_id": sid,
        "source_checksum": console._envelope(sid)["sha256"],
    }
    assert not console.snapshot_is_published(sid)
    assert store.release_for_snapshot(sid) is None
    status = console.consider_publish(actor_id=actor_id, snapshot_id=sid)
    assert bid in status["unresolved_review_object_ids"]
    assert console._envelope(sid)["state"] not in {"published", "superseded", "withdrawn"}
    assert "data-ko-release-active" in client.get("/publish", params={"document": sid}).text
    evidence = client.get("/inzicht/document/publicatiebewijs", params={"document": sid, "release": release_id})
    assert evidence.status_code == 200 and evidence.json()["release"]["release_id"] == release_id
    assert evidence.json()["consistent"] is True
    with store._connect() as con:
        assert con.execute(
            "SELECT count(*) AS n FROM workflow.annotation_build_commands WHERE snapshot_id=%s", (sid,)
        ).fetchone()["n"] == build_count
        assert con.execute(
            "SELECT count(*) AS n FROM audit_events WHERE entity_id=%s AND event_type='release_published'", (release_id,)
        ).fetchone()["n"] == 1

    def product_client(config, source):
        access = PostgresApiAccessStore(config)
        api = create_product_app("real", paths=_paths(tmp_path), api_access_mode="postgres",
                                 api_access_store=access, canonical_publication_store=store,
                                 immutable_source_store=source)
        return TestClient(api), access

    prod, access = product_client(store.config, console.immutable_source_store)
    scopes = ["knowledge:read", CHECK_SCOPE]
    credential = access.provision_consumer(
        actor_id=actor_id, tenant_name="Test", tenant_content_scope="RESOURCE_SET",
        tenant_document_ids=[a["document_id"]], tenant_scopes=scopes, tenant_requests_per_minute=30,
        tenant_max_top_k=5, application_name="Test", environment="TEST", application_content_scope="RESOURCE_SET",
        application_document_ids=[a["document_id"]], application_scopes=scopes,
        application_requests_per_minute=30, application_max_top_k=5,
    )
    headers = {"Authorization": f"Bearer {credential.credential}"}
    for api in (prod, product_client(store.config, console.immutable_source_store)[0]):
        response = api.get("/v1/knowledge/" + aid, headers=headers)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["object_version"] == selection["object_version"]
        assert result["content_hash"] == selection["content_hash"]
        assert result["release"]["release_id"] == release_id
        assert_published_evidence(store, result["release"], after_preview)
        assert result["release"]["channel"] == channel
        assert result["source"]["persistent_id"] == SOURCE["persistent_id"]
        assert api.get("/v1/knowledge/" + bid, headers=headers).status_code == 404
        reference = {"origin": "knowledge", "release_id": release_id,
                     **{key: result[key] for key in ("knowledge_object_id", "object_version", "content_hash")}}
        checked = api.post("/v1/publication-references/check", headers=headers, json={"references": [reference]})
        assert checked.status_code == 200, checked.text
        assert checked.json()["results"][0]["state"] == "active"

    resumed = production_application(
        console.root, console.workflow_document_store.config, environment=settings, azure=azure,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    assert _post(_session(resumed, "publisher", "test-publisher-pass", origin=origin), selection).status_code == 200
    if azure:
        assert resumed._verify_active_authority_sources() == 2
        assert {row["publication"]["release_id"] for row in store.active_publication_rows()} == {
            release_id, "legacy-release",
        }
    assert not resumed.snapshot_is_published(sid)
    assert bid in resumed.consider_publish(actor_id=actor_id, snapshot_id=sid)["unresolved_review_object_ids"]
    approve(resumed, sid, bid, reviewer)
    assert store.active_object_releases(sid, channel=channel) == {(aid, selection["object_version"]): release_id}
    disabled = restart_production(console)
    assert _post(_session(disabled, "publisher", "test-publisher-pass", origin=origin), selection).status_code == 404


def test_ordinary_deletion_preserves_open_review_and_released_source(case, monkeypatch):
    console, sid, a, b, actor_id, _, _, _ = case
    client = _session(console, "publisher", "test-publisher-pass")
    selection = _selection(client, sid, a["object_id"])
    assert _post(client, selection).status_code == 200
    assert not console.snapshot_is_published(sid)

    envelope = console._envelope(sid)
    locator = envelope["immutable_storage_locator"]
    source_bytes = console.immutable_source_store.load_verified(locator)
    removed = []
    monkeypatch.setattr(console.immutable_source_store, "delete_verified", removed.append, raising=False)
    response = client.post("/documents/delete", data={
        "snapshot_id": sid, "confirm": "1", "confirm_title": envelope["title"], "next": "/tree",
    })
    assert response.status_code == 400
    assert "kan hier niet worden verwijderd" in response.text
    assert not removed
    assert console.immutable_source_store.load_verified(locator) == source_bytes
    assert b["object_id"] in console.consider_publish(actor_id=actor_id, snapshot_id=sid)["unresolved_review_object_ids"]
    assert console.canonical_publication_store.active_object_releases(sid)


def _assert_unavailable(client, store, method, params, error_type):
    events = []
    error = error_type("canonical_postgres_read_failed")
    with patch.object(store, method, side_effect=error) as read, patch.object(
        diagnostics._LOGGER, "info", lambda fmt, data: events.append(json.loads(data)),
    ):
        result = client.get("/publish", params=params)
    read.assert_called_once()
    assert result.status_code == 200
    assert "Publicatiestatus onbekend" in result.text
    assert "Ververs deze pagina" in result.text
    assert "canonical_postgres_read_failed" not in result.text
    assert "confirm_object=" not in result.text
    assert 'action="/publish/knowledge-object' not in result.text
    assert 'name="expected_release_id"' not in result.text
    errors = [event["error"] for event in events if event.get("error")]
    assert len(errors) == 1
    assert errors[0]["handled"] and errors[0]["type"] == error_type.__name__


def test_unavailable_release_reads_hide_actions_and_report_once(case):
    console, sid, *_ = case
    client = _session(console, "publisher", "test-publisher-pass")
    store = console.canonical_publication_store
    for method, extra in (
        ("object_release_cards", {}),
        ("object_release_cards", {"bundle": "1"}),
        ("object_release_conflicts", {"bundle": "1"}),
    ):
        for error_type in (ConsoleError, CanonicalPublicationStoreError):
            _assert_unavailable(client, store, method, {"document": sid, **extra}, error_type)
    assert_preview_unpublished(store)


def test_bundle_recovers_after_read_failure_and_rechecks_conflicts(case):
    console, sid, a, _, actor, *_ = case
    client = _session(console, "publisher", "test-publisher-pass")
    store = console.canonical_publication_store
    params = {"document": sid, "bundle": "1"}
    _assert_unavailable(client, store, "object_release_conflicts", params, CanonicalPublicationStoreError)
    assert store.object_release_cards(sid, channel=console.object_release_channel) == []
    restored = client.get("/publish", params=params)
    assert "Controleer de bundel" in restored.text and "Publicatiestatus onbekend" not in restored.text
    oid = a["object_id"]
    selection = object_bundle_v1.preview(console, actor_id=actor, snapshot_id=sid, object_ids=[oid])["selection"]
    single = _selection(client, sid, oid)
    assert_preview_unpublished(store)
    release = pilot.publish(console, actor_id=actor, selection=single)
    pilot.withdraw(console, actor_id=actor, snapshot_id=sid, object_id=oid, object_version=single["object_version"],
                   release_id=release, reason="Historische vrijgave")
    assert store.object_release_conflicts([oid]) == {oid}
    current = client.get("/publish", params=params)
    assert "Er zijn geen kennisobjecten beschikbaar voor deze bundel" in current.text
    assert "Publicatiestatus onbekend" not in current.text
    refused = client.post("/publish/knowledge-object/bundle", data={"confirmation": json.dumps(selection)})
    assert refused.status_code == 409 and oid in refused.text
    assert store.active_publication_rows() == []


def test_precommit_failure_and_document_scope_guard(case, monkeypatch):
    console, sid, a, _, actor_id, _, _, _ = case
    client = _session(console, "publisher", "test-publisher-pass")
    selection = _selection(client, sid, a["object_id"])
    store = console.canonical_publication_store
    audit = store._audit

    def fail_before_commit(connection, **event):
        if event["event_type"] == "release_published":
            raise RuntimeError("interrupted publication commit")
        return audit(connection, **event)

    monkeypatch.setattr(store, "_audit", fail_before_commit)
    assert _post(client, selection).status_code == 503
    assert store.active_publication_rows() == []
    monkeypatch.setattr(store, "_audit", audit)
    assert _post(client, selection).status_code == 200
    with pytest.raises(ConsoleError, match="canonical_object_release_already_exists"):
        pilot.publish(console, actor_id=actor_id, selection={**selection, "confirmation_id": str(uuid4())})

    published = store.active_publication_rows()[0]
    envelope = console._envelope(sid)
    with pytest.raises(CanonicalPublicationStoreError, match="canonical_active_release_scope_conflict"):
        store.persist_published_release(snapshot_id=sid, logical_document_id=envelope["logical_document_id"],
            working_revision_id=envelope["working_revision_id"], source_sha256=envelope["sha256"],
            source_locator=envelope["immutable_storage_locator"], release_id="legacy-attempt",
            release_version="1.0", release_owner="test", published_at="2026-12-06T16:00:00+00:00",
            objects=[published["knowledge_object"]])
    with pytest.raises(CanonicalPublicationStoreError, match="canonical_active_release_scope_conflict"):
        store.withdraw_logical_document(logical_document_id=envelope["logical_document_id"],
            expected_release_id=published["publication"]["release_id"], actor="test", reason="scope test",
            withdrawn_at="2026-12-06T16:00:00+00:00")


def test_missing_source_package_failed_integrity_and_stale_review_refuse_release(case, monkeypatch):
    from src.vorming import human_annotation_v1 as annotation

    console, sid, a, _, actor_id, reviewer, _, original = case
    client = _session(console, "publisher", "test-publisher-pass")
    selection = _selection(client, sid, a["object_id"])
    envelope = console._envelope(sid)
    with monkeypatch.context() as missing_package:
        missing_package.setattr(console, "object_release_sources", {"1" * 64: SOURCE})
        page = client.get("/publish", params={"document": sid, "confirm_object": a["object_id"]})
        assert "mist herkomst of gebruiksrechten" in page.text
        assert "Publicatiestatus onbekend" not in page.text
        assert "mist herkomst of gebruiksrechten" in _post(client, selection).text
    with monkeypatch.context() as corrupt_source:
        corrupt_source.setitem(console.immutable_source_store.blobs, envelope["immutable_storage_locator"], b"bad")
        assert "originele bron niet verifiëren" in _post(client, selection).text
    command = correction_request(console, sid, original)
    next(row for row in command["selection"]["ranges"] if row["role"] == "evidence")["evidence_function"] = "explains"
    annotation.save(console, actor_id=reviewer, **command)
    assert not any(binding["valid"] for binding in console.object_review_bindings(sid)
                   if binding["object_id"] == a["object_id"])
    with pytest.raises(ConsoleError, match="object_release_readiness_failed"):
        pilot.publish(console, actor_id=actor_id, selection=selection)
    assert console.canonical_publication_store.active_publication_rows() == []


def test_object_release_refuses_active_document_release(case):
    console, sid, a, _, actor_id, _, _, _ = case
    selection = pilot.preview(console, actor_id=actor_id, snapshot_id=sid, object_id=a["object_id"])["selection"]
    store = console.canonical_publication_store
    source = console._envelope(sid)
    approved = next(obj for obj in console.snapshot_objects(sid) if obj["object_id"] == a["object_id"])
    # Persist a previous document version for the same logical document.
    older_id = "legacy-snapshot"
    store.persist_published_release(
        snapshot_id=older_id, logical_document_id=source["logical_document_id"], working_revision_id="legacy-work",
        source_sha256=source["sha256"], source_locator=source["immutable_storage_locator"],
        release_id="legacy-document-release", release_version="0.9", release_owner="test",
        published_at="2026-12-05T16:00:00+00:00", objects=[approved],
    )
    with pytest.raises(ConsoleError, match="canonical_active_release_scope_conflict"):
        pilot.publish(console, actor_id=actor_id, selection=selection)
    assert [row["publication"]["release_id"] for row in store.active_publication_rows()] == ["legacy-document-release"]


def test_reviewed_relation_requires_exact_active_target(production_console, tmp_path, monkeypatch):
    from src.review.knowledge_relation_review_v1 import relation_choice_value
    from tests.test_relation_rebuild_e2e_1067 import _approve_with_relation, _propose_a_to_b

    _propose_a_to_b(monkeypatch)
    console, sid, a, b, actor_id, reviewer, _, _ = _build_case(
        production_console, tmp_path, approve_first=False,
    )
    [proposal] = b["proposed_knowledge_relations"]
    assert proposal["target_object_id"] == a["object_id"]
    _approve_with_relation(console, sid, b["object_id"], reviewer, [relation_choice_value(proposal)])

    with pytest.raises(ConsoleError, match="object_release_dependency_unavailable"):
        pilot.preview(console, actor_id=actor_id, snapshot_id=sid, object_id=b["object_id"])
    assert console.canonical_publication_store.active_publication_rows() == []


@pytest.mark.parametrize("azure", [False, True])
def test_object_withdrawal_is_exact_replayable_and_keeps_independent_serving(
        production_console, tmp_path, monkeypatch, azure):
    console, sid, a, b, actor_id, reviewer, settings, _ = _build_case(production_console, tmp_path, azure=azure)
    origin = AZURE_ORIGIN if azure else ORIGIN
    channel = "production" if azure else "internal_test"
    label = "Productie" if azure else "Intern testkanaal"
    client = _session(console, "publisher", "test-publisher-pass", origin=origin)
    a_selection = _selection(client, sid, a["object_id"], label=label)
    a_release = pilot.publish(console, actor_id=actor_id, selection=a_selection)
    approve(console, sid, b["object_id"], reviewer)
    b_selection = _selection(client, sid, b["object_id"], label=label)
    b_release = pilot.publish(console, actor_id=actor_id, selection=b_selection)

    page = client.get("/publish", params={"document": sid})
    assert "Kennisobject intrekken" in page.text and a_release in page.text
    data = {"snapshot_id": sid, "object_id": a["object_id"], "object_version": a_selection["object_version"],
            "release_id": a_release, "reason": "Verouderd bronadvies", "confirmed": "yes"}
    url = "/publish/knowledge-object/withdraw"
    assert client.post(url, data={**data, "object_version": "retired"}).status_code == 409
    assert client.post(url, data={**data, "reason": ""}).status_code == 409
    assert _session(console, "reviewer", "human-build-secret", origin=origin).post(url, data=data).status_code >= 400
    assert client.post(url, data=data, headers={"Origin": "https://other.invalid"}).status_code == 403
    store = console.canonical_publication_store
    original_audit = store._audit

    def fail_withdrawal_audit(connection, **event):
        if event["event_type"] == "release_withdrawn":
            raise RuntimeError("interrupted withdrawal commit")
        return original_audit(connection, **event)

    with monkeypatch.context() as failed:
        failed.setattr(store, "_audit", fail_withdrawal_audit)
        assert client.post(url, data=data).status_code == 503
        assert set(store.active_object_releases(sid, channel=channel).values()) == {a_release, b_release}
    response = client.post(url, data=data)
    assert response.status_code == 200 and "Kennisobject ingetrokken" in response.text

    resumed = production_application(
        console.root, console.workflow_document_store.config, environment=settings, azure=azure,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    replay = _session(resumed, "publisher", "test-publisher-pass", origin=origin)
    assert replay.post(url, data=data).status_code == 200
    assert replay.post(url, data={**data, "reason": "Andere reden"}).status_code == 409
    assert store.active_object_releases(sid, channel=channel) == {(b["object_id"], b_selection["object_version"]): b_release}
    evidence = replay.get("/inzicht/document/publicatiebewijs", params={"document": sid, "release": a_release})
    assert evidence.status_code == 200 and evidence.json()["release"]["release_id"] == a_release
    assert evidence.json()["release"]["withdrawal"]["reason"] == data["reason"]
    with store._connect() as con:
        assert con.execute(
            "SELECT count(*) AS n FROM audit_events WHERE entity_id=%s AND event_type='release_withdrawn'",
            (a_release,),
        ).fetchone()["n"] == 1

    scopes = [CHECK_SCOPE, "knowledge:read"]
    access = PostgresApiAccessStore(store.config)
    credential = access.provision_consumer(
        actor_id=actor_id, tenant_name="Test", tenant_content_scope="RESOURCE_SET",
        tenant_document_ids=[a["document_id"]], tenant_scopes=scopes, tenant_requests_per_minute=30,
        tenant_max_top_k=5, application_name="Test", environment="TEST", application_content_scope="RESOURCE_SET",
        application_document_ids=[a["document_id"]], application_scopes=scopes,
        application_requests_per_minute=30, application_max_top_k=5,
    )
    headers = {"Authorization": f"Bearer {credential.credential}"}
    api = TestClient(create_product_app("real", paths=_paths(tmp_path), api_access_mode="postgres",
                      api_access_store=access, canonical_publication_store=store,
                      immutable_source_store=console.immutable_source_store))
    assert api.get("/v1/knowledge/" + a["object_id"], headers=headers).status_code == 404
    assert api.get("/v1/knowledge/" + b["object_id"], headers=headers).status_code == 200
    references = [{"origin": "knowledge", "release_id": release, "knowledge_object_id": choice["object_id"],
                   "object_version": choice["object_version"], "content_hash": choice["content_hash"]}
                  for release, choice in [(a_release, a_selection), (b_release, b_selection)]]
    checked = api.post("/v1/publication-references/check", headers=headers, json={"references": references})
    assert checked.status_code == 200
    assert [row["state"] for row in checked.json()["results"]] == ["withdrawn", "active"]


def test_object_withdrawal_refuses_an_exact_registered_dependency(case, monkeypatch):
    console, sid, a, b, actor_id, reviewer, _, _ = case
    store = console.canonical_publication_store
    a_selection = pilot.preview(console, actor_id=actor_id, snapshot_id=sid, object_id=a["object_id"])["selection"]
    a_release = pilot.publish(console, actor_id=actor_id, selection=a_selection)
    approve(console, sid, b["object_id"], reviewer)
    dependency = store.active_object_release_dependencies({(a["object_id"], a_selection["object_version"])})
    # Seed a native registry package with a mandatory dependent release.
    monkeypatch.setattr(pilot, "_dependency_package", lambda *args, **kwargs: list(dependency.values()))
    b_selection = pilot.preview(console, actor_id=actor_id, snapshot_id=sid, object_id=b["object_id"])["selection"]
    b_release = pilot.publish(console, actor_id=actor_id, selection=b_selection)

    response = _session(console, "publisher", "test-publisher-pass").post("/publish/knowledge-object/withdraw", data={
        "snapshot_id": sid, "object_id": a["object_id"], "object_version": a_selection["object_version"],
        "release_id": a_release, "reason": "Verouderd bronadvies", "confirmed": "yes",
    })
    assert response.status_code == 409 and b_release in response.text
    assert set(store.active_object_releases(sid).values()) == {a_release, b_release}

    # The page names the dependent release from the registry, not from exception text.
    real_withdraw = pilot.withdraw

    def leaky_withdraw(*args, **kwargs):
        try:
            return real_withdraw(*args, **kwargs)
        except ConsoleError as exc:
            raise ConsoleError(exc.code, "internal-exception-detail") from exc

    monkeypatch.setattr(pilot, "withdraw", leaky_withdraw)
    leaked = _session(console, "publisher", "test-publisher-pass").post("/publish/knowledge-object/withdraw", data={
        "snapshot_id": sid, "object_id": a["object_id"], "object_version": a_selection["object_version"],
        "release_id": a_release, "reason": "Verouderd bronadvies", "confirmed": "yes",
    })
    assert leaked.status_code == 409 and b_release in leaked.text
    assert "internal-exception-detail" not in leaked.text


@pytest.mark.parametrize("azure", [False, True])
def test_successor_replaces_only_expected_version(production_console, tmp_path, monkeypatch, azure):
    console, sid, a, b, actor_id, reviewer, settings, _ = _build_case(production_console, tmp_path, azure=azure)
    origin = AZURE_ORIGIN if azure else ORIGIN
    label = "Productie" if azure else "Intern testkanaal"
    client = _session(console, "publisher", "test-publisher-pass", origin=origin)
    prior = _selection(client, sid, a["object_id"], label=label)
    a_release = pilot.publish(console, actor_id=actor_id, selection=prior)
    approve(console, sid, b["object_id"], reviewer)
    peer = _selection(client, sid, b["object_id"], label=label)
    b_release = pilot.publish(console, actor_id=actor_id, selection=peer)
    _approve_successor_version(console, sid, a["object_id"], reviewer)
    overview = client.get("/publish", params={"document": sid})
    assert "Controleer vervanging" in overview.text
    choice = _selection(client, sid, a["object_id"], label=label, expected_release_id=a_release)
    assert choice["object_version"] != prior["object_version"]
    store = console.canonical_publication_store
    original_audit = store._audit
    old_active = store.active_object_releases(sid, channel=choice["channel"])

    def fail_replacement_audit(connection, **event):
        if event["event_type"] == "release_published":
            raise RuntimeError("interrupted replacement")
        return original_audit(connection, **event)

    with monkeypatch.context() as failed:
        failed.setattr(store, "_audit", fail_replacement_audit)
        assert _post(client, choice).status_code == 503
        assert store.active_object_releases(sid, channel=choice["channel"]) == old_active

    assert _post(client, {**choice, "expected_release_id": b_release}).status_code == 409
    assert client.post("/publish/knowledge-object", data=choice,
                       headers={"Origin": "https://other.invalid"}).status_code == 403
    response = _post(client, choice)
    assert response.status_code == 200 and "Kennisobject vervangen" in response.text, response.text
    successor = re.search(r'data-ko-release="([^"]+)"', response.text).group(1)
    resumed = production_application(
        console.root, console.workflow_document_store.config, environment=settings, azure=azure,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    replay = _session(resumed, "publisher", "test-publisher-pass", origin=origin)
    assert successor in _post(replay, choice).text
    assert _post(replay, {**choice, "confirmation_id": str(uuid4())}).status_code == 409
    assert _post(replay, {**choice, "object_version": prior["object_version"]}).status_code == 409

    assert resumed.canonical_publication_store.active_object_releases(sid, channel=choice["channel"]) == {
        (a["object_id"], choice["object_version"]): successor,
        (b["object_id"], peer["object_version"]): b_release,
    }
    proof = replay.get("/inzicht/document/publicatiebewijs", params={"document": sid, "release": successor})
    assert proof.status_code == 200
    assert proof.json()["release"]["predecessor"] == {
        "release_id": a_release, "snapshot_id": sid, **{key: prior[key] for key in ("object_id", "object_version", "content_hash")},
    }
    bindings = [(choice, successor), (prior, a_release), (peer, b_release)]
    selectors = [(release, item["object_id"], item["object_version"], item["content_hash"])
                 for item, release in bindings]
    observation = resumed.canonical_publication_store.publication_reference_observation(selectors)
    assert [observation.states[key] for key in selectors] == ["active", "superseded", "active"]


def _approve_successor_version(console, sid, oid, reviewer):
    from tests.ko_review_fixture_support import affirmative_assessment

    console.confirm_object_type(
        actor_id=reviewer, snapshot_id=sid, object_id=oid, confirmed_object_type="definition",
        expected_revision=console.objects_revision(sid),
    )
    console.review_object(
        actor_id=reviewer, snapshot_id=sid, object_id=oid, decision="approve",
        confirmed_object_type="definition", assessment=affirmative_assessment(),
        evidence_not_applicable=False, expected_revision=console.objects_revision(sid),
    )


def test_publisher_selects_predecessor_after_review_of_new_source_version(production_console, tmp_path):
    from src.vorming import human_annotation_v1 as annotation

    console, sid, a, b, actor_id, reviewer, _, _ = _build_case(production_console, tmp_path, azure=True)
    client = _session(console, "publisher", "test-publisher-pass", origin=AZURE_ORIGIN)
    prior = _selection(client, sid, a["object_id"], label="Productie")
    a_release = pilot.publish(console, actor_id=actor_id, selection=prior)
    approve(console, sid, b["object_id"], reviewer)
    peer = _selection(client, sid, b["object_id"], label="Productie")
    b_release = pilot.publish(console, actor_id=actor_id, selection=peer)
    envelope = console._envelope(sid)
    researcher = envelope["uploader_account_id"]
    next_sid = console.receive_source(
        actor_id=researcher, filename="updated.html", content_type="text/html",
        data=b"<html><body><p>Onderzoek beschrijft dit verband.</p><p>De beoordeling betreft volwassenen.</p></body></html>",
        ingest_kind="new_version", replaces_snapshot_id=sid, revision_reason="Nieuwe richtlijntekst",
        title=envelope["title"], version="2.0", date="2026-12-06", live_url="",
        class_=envelope["class"], family=envelope["family"], named_reviewers=[reviewer],
    )["snapshot_id"]
    annotation.prepare(console, actor_id=researcher, snapshot_id=next_sid,
                       expected_revision=console.objects_revision(next_sid))
    save_second_claim(console, researcher, next_sid)
    execute_build(console, researcher, next_sid)
    successor = next(obj for obj in console.snapshot_objects(next_sid)
                     if obj.get("metadata", {}).get("human_annotation"))
    approve(console, next_sid, successor["object_id"], reviewer)

    new_envelope = console._envelope(next_sid)
    console.object_release_sources[new_envelope["sha256"]] = SOURCE
    params = {"document": next_sid, "confirm_object": successor["object_id"]}
    for error_type in (CanonicalPublicationStoreError, ConsoleError):
        _assert_unavailable(client, console.canonical_publication_store, "active_object_release_line", params, error_type)
    page = client.get("/publish", params=params)
    assert 'name="expected_release_id"' in page.text and a_release in page.text and b_release in page.text
    choice = _selection(client, next_sid, successor["object_id"], label="Productie", expected_release_id=a_release)
    assert choice["object_id"] != prior["object_id"]

    store = console.canonical_publication_store
    scopes = [CHECK_SCOPE, "knowledge:read"]
    documents = [a["document_id"], successor["document_id"]]
    access = PostgresApiAccessStore(store.config)
    credential = access.provision_consumer(
        actor_id=actor_id, tenant_name="Test", tenant_content_scope="RESOURCE_SET",
        tenant_document_ids=documents, tenant_scopes=scopes, tenant_requests_per_minute=30,
        tenant_max_top_k=5, application_name="Test", environment="TEST", application_content_scope="RESOURCE_SET",
        application_document_ids=documents, application_scopes=scopes,
        application_requests_per_minute=30, application_max_top_k=5,
    )
    headers = {"Authorization": f"Bearer {credential.credential}"}
    api = TestClient(create_product_app("real", paths=_paths(tmp_path), api_access_mode="postgres",
                      api_access_store=access, canonical_publication_store=store,
                      immutable_source_store=console.immutable_source_store))
    peer_url = "/v1/knowledge/" + b["object_id"]
    peer_before = api.get(peer_url, headers=headers)
    assert peer_before.status_code == 200
    response = _post(client, choice)
    assert response.status_code == 200 and "Kennisobject vervangen" in response.text, response.text
    release = re.search(r'data-ko-release="([^"]+)"', response.text).group(1)
    assert set(store.active_object_releases(sid, channel="production").values()) == {b_release}
    assert set(store.active_object_releases(next_sid, channel="production").values()) == {release}
    peer_after = api.get(peer_url, headers=headers)
    assert peer_after.status_code == 200
    before_payload, after_payload = peer_before.json(), peer_after.json()
    del before_payload["request_id"], after_payload["request_id"]
    assert before_payload == after_payload
    assert api.get("/v1/knowledge/" + a["object_id"], headers=headers).status_code == 404
    assert api.get("/v1/knowledge/" + successor["object_id"], headers=headers).status_code == 200
    references = [{"origin": "knowledge", "release_id": rid, "knowledge_object_id": item["object_id"],
                   "object_version": item["object_version"], "content_hash": item["content_hash"]}
                  for rid, item in [(a_release, prior), (release, choice), (b_release, peer)]]
    checked = api.post("/v1/publication-references/check", headers=headers, json={"references": references})
    assert checked.status_code == 200
    assert [row["state"] for row in checked.json()["results"]] == ["superseded", "active", "active"]


def test_replacement_and_withdrawal_compete_for_one_expected_release(case):
    console, sid, a, _, actor_id, reviewer, settings, _ = case
    client = _session(console, "publisher", "test-publisher-pass")
    prior = _selection(client, sid, a["object_id"])
    predecessor = pilot.publish(console, actor_id=actor_id, selection=prior)
    _approve_successor_version(console, sid, a["object_id"], reviewer)
    choice = _selection(client, sid, a["object_id"], expected_release_id=predecessor)
    other = production_application(
        console.root, console.workflow_document_store.config, environment=settings,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    console.create_account("publisher-two", "test-publisher-pass", roles=("publisher",))
    other_client = _session(other, "publisher-two", "test-publisher-pass")
    withdrawal = {"snapshot_id": sid, "object_id": a["object_id"], "object_version": prior["object_version"],
                  "release_id": predecessor, "reason": "Verouderd bronadvies", "confirmed": "yes"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replacing = pool.submit(_post, client, choice)
        withdrawing = pool.submit(other_client.post, "/publish/knowledge-object/withdraw", data=withdrawal)
        replacement, withdrawal_result = replacing.result(), withdrawing.result()
    assert sorted([replacement.status_code, withdrawal_result.status_code]) == [200, 409]
    active = console.canonical_publication_store.active_object_releases(sid, channel=choice["channel"])
    if replacement.status_code == 200:
        assert set(active) == {(a["object_id"], choice["object_version"])}
        assert other_client.post("/publish/knowledge-object/withdraw", data=withdrawal).status_code == 409
    else:
        assert active == {}
        assert _post(client, choice).status_code == 409


def test_replacement_refuses_a_dependency_registered_after_confirmation(case, monkeypatch):
    console, sid, a, b, actor_id, reviewer, _, _ = case
    client = _session(console, "publisher", "test-publisher-pass")
    prior = _selection(client, sid, a["object_id"])
    predecessor = pilot.publish(console, actor_id=actor_id, selection=prior)
    _approve_successor_version(console, sid, a["object_id"], reviewer)
    choice = _selection(client, sid, a["object_id"], expected_release_id=predecessor)

    approve(console, sid, b["object_id"], reviewer)
    store = console.canonical_publication_store
    dependencies = store.active_object_release_dependencies({(a["object_id"], prior["object_version"])})
    with monkeypatch.context() as native_package:
        # Seed the registered dependency of B on the exact historical A version.
        native_package.setattr(pilot, "_dependency_package", lambda *args, **kwargs: list(dependencies.values()))
        selection = _selection(client, sid, b["object_id"])
        dependent = pilot.publish(console, actor_id=actor_id, selection=selection)

    preview = client.get("/publish", params={
        "document": sid, "confirm_object": a["object_id"], "expected_release_id": predecessor,
    })
    assert "Vervanging is geblokkeerd" in preview.text and dependent in preview.text
    result = _post(client, choice)
    assert result.status_code == 409 and dependent in result.text
    assert set(store.active_object_releases(sid, channel=prior["channel"]).values()) == {predecessor, dependent}
