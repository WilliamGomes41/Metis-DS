"""Bundle confirmation through Publiceren and the native publication register.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import json

import pytest
from fastapi.testclient import TestClient

from src.publication import object_bundle_v1, object_release_v1
from src.product_api_v1 import create_product_app
from src.settings.api_access_v1 import PostgresApiAccessStore
from tests.production_support import production_application
from tests.test_human_annotation_review_postgres import approve
from tests.test_product_api_postgres_authority_v1 import _paths
from tests.test_publish_knowledge_object_postgres import (
    assert_preview_unpublished, assert_published_evidence,
    AZURE_ORIGIN, ORIGIN, _approve_successor_version, _build_case, _session,
)

pytestmark = [
    pytest.mark.release_control_scope_belofte, pytest.mark.release_control_opslag,
    pytest.mark.release_control_toegang, pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop, pytest.mark.release_control_releasebewijs,
]
PATH = "/publish/knowledge-object/bundle"


def _form_selection(result):
    class SelectionParser(HTMLParser):
        selection = None

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "input" and values.get("name") == "confirmation":
                self.selection = json.loads(values["value"])

    parser = SelectionParser()
    parser.feed(result.text)
    assert result.status_code == 200 and parser.selection, result.text
    return parser.selection


def _case(production_console, tmp_path, *, azure=False):
    console, sid, a, b, actor_id, reviewer, settings, _ = _build_case(production_console, tmp_path, azure=azure)
    approve(console, sid, b["object_id"], reviewer)
    origin = AZURE_ORIGIN if azure else ORIGIN
    client = _session(console, "publisher", "test-publisher-pass", origin=origin)
    return console, client, sid, a, b, actor_id, reviewer, settings


def _preview(client, sid, *objects):
    return client.post(PATH, data={"snapshot_id": sid, "object_ids": [obj["object_id"] for obj in objects]})


def _publish(client, selection):
    return client.post(PATH, data={"confirmation": json.dumps(selection)})


@pytest.mark.parametrize("azure", [False, True])
def test_bundle_activates_exact_selection_atomically(production_console, tmp_path, monkeypatch, azure):
    console, client, sid, a, b, actor_id, _, _ = _case(production_console, tmp_path, azure=azure)
    view = client.get("/publish", params={"document": sid, "bundle": "1"})
    assert "Kies de kennisobjecten" in view.text and view.text.count('type="checkbox" name="object_ids"') == 2, view.text
    selection = _form_selection(_preview(client, sid, a, b))
    store = console.canonical_publication_store
    after_preview = assert_preview_unpublished(store)
    original = store._audit
    attempts = 0

    def stop_after_first(connection, **event):
        nonlocal attempts
        if event["event_type"] == "release_published":
            attempts += 1
            if attempts == 2:
                with store._connect() as independent:
                    assert independent.execute("SELECT COUNT(*) AS n FROM publication_registry").fetchone()["n"] == 0
                raise RuntimeError("interrupted inside bundle")
        return original(connection, **event)

    with monkeypatch.context() as failed:
        failed.setattr(store, "_audit", stop_after_first)
        assert _publish(client, selection).status_code == 503
        assert attempts == 2 and store.active_publication_rows() == []
    result = _publish(client, selection)
    assert result.status_code == 200 and "Documentbundel vrijgegeven" in result.text, result.text

    bundle_id = "bundle-ko-" + selection["confirmation_id"].replace("-", "")
    proof_url = "/inzicht/document/publicatiebewijs"
    proof = client.get(proof_url, params={"document": sid, "bundle": bundle_id})
    assert proof.status_code == 200, proof.text
    assert client.get(proof_url, params={"document": "another-snapshot", "bundle": bundle_id}).status_code == 404
    members = proof.json()["bundle"]["members"]
    assert [{key: member[key] for key in ("object_id", "object_version", "content_hash")}
            for member in members] == [
                {key: member[key] for key in ("object_id", "object_version", "content_hash")}
                for member in selection["members"]
            ]
    assert len({member["release_id"] for member in members}) == 2
    scopes = ["knowledge:read"]
    access = PostgresApiAccessStore(store.config)
    credential = access.provision_consumer(
        actor_id=actor_id, tenant_name="Test", tenant_content_scope="RESOURCE_SET",
        tenant_document_ids=[a["document_id"]], tenant_scopes=scopes, tenant_requests_per_minute=30,
        tenant_max_top_k=5, application_name="Test", environment="TEST", application_content_scope="RESOURCE_SET",
        application_document_ids=[a["document_id"]], application_scopes=scopes,
        application_requests_per_minute=30, application_max_top_k=5,
    )
    api = TestClient(create_product_app("real", paths=_paths(tmp_path), api_access_mode="postgres",
                     api_access_store=access, canonical_publication_store=store,
                     immutable_source_store=console.immutable_source_store))
    headers = {"Authorization": f"Bearer {credential.credential}"}
    for row in members:
        response = api.get("/v1/knowledge/" + row["object_id"], headers=headers)
        assert response.status_code == 200
        release = response.json()["release"]
        assert release["release_id"] == row["release_id"]
        assert_published_evidence(store, release, after_preview)

    withdrawn = members[0]
    assert client.post("/publish/knowledge-object/withdraw", data={
        "snapshot_id": sid, **{key: withdrawn[key] for key in ("object_id", "object_version", "release_id")},
        "confirmed": "yes", "reason": "Verouderd bronadvies",
    }).status_code == 200
    assert api.get("/v1/knowledge/" + withdrawn["object_id"], headers=headers).status_code == 404
    assert api.get("/v1/knowledge/" + members[1]["object_id"], headers=headers).status_code == 200
    assert _publish(client, selection).status_code == 200
    assert api.get("/v1/knowledge/" + withdrawn["object_id"], headers=headers).status_code == 404
    assert client.get(proof_url, params={"document": sid, "bundle": bundle_id}).json() == proof.json()


def test_repeated_bundle_confirmation_is_idempotent(production_console, tmp_path):
    console, client, sid, a, b, _, _, settings = _case(production_console, tmp_path)
    selection = _form_selection(_preview(client, sid, a, b))
    assert _publish(client, selection).status_code == 200
    resumed = production_application(
        console.root, console.workflow_document_store.config, environment=settings,
        processing_binder=console._metis_test_processing_binder, immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    replay = _session(resumed, "publisher", "test-publisher-pass")
    first = _publish(replay, selection)
    with ThreadPoolExecutor(max_workers=2) as pool:
        repeated = list(pool.map(lambda client: _publish(client, selection), [client, replay]))
    assert first.status_code == 200 and all(resp.text == first.text for resp in repeated)
    assert _publish(replay, {**selection, "snapshot_id": "changed"}).status_code == 409
    assert _publish(replay, {**selection, "members": selection["members"][:1]}).status_code == 409
    assert len(resumed.canonical_publication_store.active_publication_rows()) == 2


@pytest.mark.parametrize("failure", ["changed", "blocked", "dependency"])
def test_changed_member_refuses_whole_bundle(production_console, tmp_path, monkeypatch, failure):
    from src.operations_console_v1 import ConsoleError
    from src.publication.publication_readiness_v1 import PublicationReadinessMixin

    console, client, sid, a, b, _, reviewer, _ = _case(production_console, tmp_path)
    selection = _form_selection(_preview(client, sid, a, b))
    target = b["object_id"]
    if failure == "changed":
        _approve_successor_version(console, sid, target, reviewer)
    elif failure == "blocked":
        original = PublicationReadinessMixin._publication_readiness_inputs

        def blocked(console, snapshot_id):
            basis = original(console, snapshot_id)
            return {**basis, "bindings": [row for row in basis["bindings"] if row["object_id"] != target]}

        monkeypatch.setattr(PublicationReadinessMixin, "_publication_readiness_inputs", blocked)
    else:
        original = object_release_v1._dependency_package

        def dependency(store, obj, **kwargs):
            if obj["object_id"] == target:
                raise ConsoleError("object_release_dependency_unavailable")
            return original(store, obj, **kwargs)

        monkeypatch.setattr(object_release_v1, "_dependency_package", dependency)
    result = _publish(client, selection)
    assert result.status_code == 409, result.text
    assert f'data-bundle-blocked-object="{target}"' in result.text
    assert console.canonical_publication_store.active_publication_rows() == []


def test_single_and_bundle_share_kernel_validation(production_console, tmp_path):
    from src.operations_console_v1 import ConsoleError
    console, sid, a, b, actor, _, _, _ = _build_case(production_console, tmp_path)
    codes = []
    for prepare in (
        lambda: object_release_v1.preview(console, actor_id=actor, snapshot_id=sid, object_id=b["object_id"]),
        lambda: object_bundle_v1.preview(console, actor_id=actor, snapshot_id=sid, object_ids=[b["object_id"]]),
    ):
        with pytest.raises(ConsoleError) as err:
            prepare()
        codes.append(err.value.code)
    assert codes == ["object_release_readiness_failed"] * 2
    client = _session(console, "publisher", "test-publisher-pass")
    selection = _form_selection(_preview(client, sid, a))
    assert client.post(PATH, data={"confirmation": json.dumps(selection)},
                       headers={"Origin": "https://other.invalid"}).status_code == 403
    non_publisher = _session(console, "reviewer", "human-build-secret")
    assert _publish(non_publisher, selection).status_code >= 400
    assert _publish(client, {**selection, "working_revision_id": "changed"}).status_code == 409
    assert _publish(client, selection).status_code == 200
    assert b["object_id"] in console.consider_publish(
        actor_id=actor, snapshot_id=sid,
    )["unresolved_review_object_ids"]


@pytest.mark.parametrize("required", [False, True])
def test_member_replace_or_withdraw_respects_dependency_rules(production_console, tmp_path, monkeypatch, required):
    console, client, sid, a, b, _, reviewer, _ = _case(production_console, tmp_path)
    if required:
        # Supply the exact relation selector that a reviewed link would bind.
        target = next(row for row in console.snapshot_objects(sid) if row["object_id"] == a["object_id"])
        original = object_release_v1._dependency_selectors

        def selectors(obj):
            if obj["object_id"] == b["object_id"]:
                return {(target["object_id"], target["object_version"])}
            return original(obj)

        monkeypatch.setattr(object_release_v1, "_dependency_selectors", selectors)
        missing = _preview(client, sid, b)
        assert missing.status_code == 409 and b["object_id"] in missing.text

    selection = _form_selection(_preview(client, sid, a, b))
    actual = _publish(client, selection)
    assert actual.status_code == 200, actual.text
    store = console.canonical_publication_store
    active = store.active_object_releases(sid)
    version_a = next(version for oid, version in active if oid == a["object_id"])
    predecessor = active[(a["object_id"], version_a)]
    if not required:
        _approve_successor_version(console, sid, a["object_id"], reviewer)
    if required:
        withdrawal = {"snapshot_id": sid, "object_id": a["object_id"], "object_version": version_a,
                      "release_id": predecessor, "reason": "Verouderd bronadvies", "confirmed": "yes"}
        assert client.post("/publish/knowledge-object/withdraw", data=withdrawal).status_code == 409
        assert store.active_object_releases(sid) == active
    else:
        from tests.test_publish_knowledge_object_postgres import _selection
        exact = _selection(client, sid, a["object_id"], expected_release_id=predecessor)
        assert client.post("/publish/knowledge-object", data=exact).status_code == 200
        replacing = store.active_object_releases(sid)
        assert predecessor not in replacing.values()
        assert {k: v for k, v in replacing.items() if k[0] == b["object_id"]} == {
            k: v for k, v in active.items() if k[0] == b["object_id"]
        }
