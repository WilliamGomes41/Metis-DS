"""The object-publication cutover retires stale HTTP mutation paths.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: releasebewijs
# release-control-evidence: slop
"""
from html.parser import HTMLParser
import json

import pytest

from src.console_error import ConsoleError
from src.publication import object_release_v1
from src.publication.publish_readiness_ui_v1 import dashboard_publication_actions
from tests.test_human_annotation_review_postgres import approve
from tests.test_publish_knowledge_object_postgres import AZURE_ORIGIN, _build_case, _selection, _session

pytestmark = [
    pytest.mark.release_control_scope_belofte, pytest.mark.release_control_opslag,
    pytest.mark.release_control_toegang, pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop, pytest.mark.release_control_releasebewijs,
]


def test_missing_document_cannot_start_a_release(production_console, tmp_path):
    console, _, _, _, publisher, *_ = _build_case(production_console, tmp_path, azure=True)
    assert console.object_release_sources
    with pytest.raises(ConsoleError) as caught:
        console.publish(actor_id=publisher, snapshot_id="missing-document")
    assert caught.value.code == "unknown_snapshot"
    assert console.canonical_publication_store.active_publication_rows() == []


def test_old_forms_cannot_publish_or_withdraw_even_for_a_publisher(production_console, tmp_path):
    console, sid, a, b, actor_id, reviewer, _, _ = _build_case(production_console, tmp_path, azure=True)
    client = _session(console, "publisher", "test-publisher-pass", origin=AZURE_ORIGIN)
    approve(console, sid, b["object_id"], reviewer)
    payload = {"snapshot_id": sid, "publish_confirmed": "yes"}
    store = console.canonical_publication_store
    view = client.get("/publish", params={"document": sid})
    assert view.status_code == 200 and 'data-publish-form' not in view.text
    assert "Documentbundel samenstellen" in view.text and "Controleer vrijgave" in view.text
    before = store.active_publication_rows()
    assert client.post("/publish", data=payload).status_code == 405
    assert client.post("/publish/document-release", data=payload).status_code >= 400
    assert store.active_publication_rows() == before

    selection = _selection(client, sid, a["object_id"], label="Productie")
    released = object_release_v1.publish(console, actor_id=actor_id, selection=selection)
    withdrawal = {"snapshot_id": sid, "expected_release_id": released, "withdraw_confirmed": "yes",
                  "reason": "Verouderd bronadvies"}
    before = store.active_publication_rows()
    assert client.post("/publish/withdraw", data=withdrawal).status_code == 404
    assert client.post("/publish/document-release/withdraw", data=withdrawal).status_code == 409
    assert store.active_publication_rows() == before


def test_publish_dashboard_and_evidence_bookmark_preserve_context(production_console, tmp_path):
    console, sid, a, _, actor_id, _, _, _ = _build_case(production_console, tmp_path, azure=True)
    client = _session(console, "publisher", "test-publisher-pass", origin=AZURE_ORIGIN)
    account = console._require_role(actor_id, "publisher")
    tasks, incomplete = dashboard_publication_actions(console, account, console.list_document_cards())
    assert not incomplete
    assert tasks[0]["label"] == "Bekijk goedgekeurde kennisobjecten"
    assert tasks[0]["href"] == f"/publish?document={sid}"
    selection = _selection(client, sid, a["object_id"], label="Productie")
    released = object_release_v1.publish(console, actor_id=actor_id, selection=selection)
    bookmark = client.get("/inzicht/document", params={"document": sid}, follow_redirects=False)
    assert bookmark.headers["location"] == f"/publish?document={sid}#bewijs"
    page = client.get(bookmark.headers["location"])
    assert 'id="bewijs"' in page.text and released in page.text
    assert client.post("/publish/knowledge-object/withdraw", data={
        "snapshot_id": sid, "release_id": released, "object_id": a["object_id"],
        "object_version": selection["object_version"], "confirmed": "yes", "reason": "Verouderd bronadvies",
    }).status_code == 200
    page = client.get(bookmark.headers["location"])
    assert 'id="bewijs"' in page.text and "Eerdere kennisobjectvrijgaven" in page.text and released in page.text
    proof = client.get("/inzicht/document/publicatiebewijs", params={"document": sid, "release": released})
    assert proof.json()["release"]["withdrawal"]["reason"] == "Verouderd bronadvies"


def test_decision_tree_document_action_binds_exact_graph(production_console, tmp_path):
    from tests.decision_tree_test_support import install_fragment_proposer
    from tests.test_decision_graph_chain import _accounts, finish, ingest
    from tests.semantic_fixture_support import bind_fixture_selections
    from tests.test_durable_publication_console_v1 import MemorySourceStore

    console = install_fragment_proposer(production_console(
        root=tmp_path, immutable_source_store=MemorySourceStore(), processing_binder=bind_fixture_selections,
    ))
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    finish(console, accounts, sid)
    env = console._envelope(sid)
    object_release_v1.configure_pilot(console, json.dumps({
        env["sha256"]: {"license": "Synthetic", "author": "Metis", "persistent_id": "urn:fixture:graph"},
    }), running_in_azure=False)
    client = _session(console, accounts["publisher"]["username"], "carla-secret")

    class GraphForm(HTMLParser):
        revision = None

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "input" and values.get("name") == "expected_document_revision":
                self.revision = values["value"]

    page = client.get("/publish", params={"document": sid})
    parser = GraphForm()
    parser.feed(page.text)
    assert parser.revision and "Publiceer beslisboom" in page.text, page.text
    payload = {"snapshot_id": sid, "publish_confirmed": "yes"}
    assert client.post("/publish", data=payload).status_code == 405
    command = "/publish/document-release"
    assert client.post(command, data=payload).status_code >= 400
    assert client.post(command, data={**payload, "expected_document_revision": "f" * 64}).status_code >= 400
    assert console.canonical_publication_store.release_for_snapshot(sid) is None
    outcome = client.post(command, data={**payload, "expected_document_revision": parser.revision},
                          follow_redirects=False)
    assert outcome.status_code == 303, outcome.text
    assert console.canonical_publication_store.release_for_snapshot(sid)["decision_graph_release"]


def test_existing_document_release_keeps_its_exact_proof_and_withdrawal(production_console, tmp_path, monkeypatch, production_app):
    from tests.test_console_withdrawal_v1 import _login, _system

    console, store, _, payload = _system(tmp_path, monkeypatch, production_app=production_app,
                                       production_console=production_console)
    snapshot_id = payload["snapshot_id"]
    digest = console._envelope(snapshot_id)["sha256"]
    object_release_v1.configure_pilot(console, json.dumps({
        digest: {"license": "Synthetic", "author": "Metis", "persistent_id": "urn:fixture:legacy-doc"},
    }), running_in_azure=False)
    from fastapi.testclient import TestClient
    client = TestClient(production_app(console, trusted_origin="https://testserver"),
                        base_url="https://testserver", headers={"Origin": "https://testserver"})
    _login(client)
    proof = lambda: client.get("/inzicht/document/publicatiebewijs", params={"document": snapshot_id}).json()["release"]
    before = proof()
    rows = store.active_publication_rows()
    assert client.post("/publish/withdraw", data=payload).status_code == 404
    assert store.active_publication_rows() == rows
    assert client.post("/publish/document-release/withdraw", data=payload).status_code == 200
    assert store.active_publication_rows() == []
    assert proof() == before


def test_rebuilt_review_selection_reaches_object_publication_only(production_console, tmp_path):
    from src.vorming import human_annotation_v1 as annotation
    from tests.test_human_annotation_review_postgres import correction_request, execute_build

    console, sid, a, b, actor_id, reviewer, _, original = _build_case(production_console, tmp_path, azure=True)
    client = _session(console, "publisher", "test-publisher-pass", origin=AZURE_ORIGIN)
    approve(console, sid, b["object_id"], reviewer)
    stale = _selection(client, sid, a["object_id"], label="Productie")
    peer = _selection(client, sid, b["object_id"], label="Productie")
    correction = correction_request(console, sid, original)
    next(row for row in correction["selection"]["ranges"] if row["role"] == "evidence")["evidence_function"] = "explains"
    annotation.save(console, actor_id=reviewer, **correction)
    execute_build(console, reviewer, sid)
    assert client.post("/publish/knowledge-object", data=stale).status_code == 409
    peer_after = _selection(client, sid, b["object_id"], label="Productie")
    assert peer_after["content_hash"] == peer["content_hash"]
    assert console.canonical_publication_store.active_publication_rows() == []
    approve(console, sid, a["object_id"], reviewer)
    current = _selection(client, sid, a["object_id"], label="Productie")
    assert current["object_version"] != stale["object_version"]
    assert client.post("/publish", data={"snapshot_id": sid, "publish_confirmed": "yes"}).status_code == 405
    release = object_release_v1.publish(console, actor_id=actor_id, selection=current)
    rows = console.canonical_publication_store.active_publication_rows()
    assert [(row["knowledge_object"]["object_id"], row["publication"]["release_id"]) for row in rows] == [(a["object_id"], release)]
