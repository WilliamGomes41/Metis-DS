"""HTTP selection failure/success/restart proof against native PostgreSQL.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

from fastapi.testclient import TestClient

from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
import pytest

from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError
from src.console_read_operations_v1 import review_command_heads
from src.console_asgi import build_console_app
from src.console_error import ConsoleError
from src.review.proportionate_review_v1 import install_proportionate_review_routes, normal_risk_batch_queue
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401


from tests.complete_workflow_support import complete_console as _console


def _client(console):
    # Shared by restart and retry tests that construct their own console.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("METIS_DEPLOY_ENVIRONMENT", "test")
        patch.setenv("METIS_CONSOLE_AUTH", "local")
        app = build_console_app(console)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/login", data={"username": "bert", "password": "bert-secret"}, follow_redirects=False).status_code == 303
    return client


def test_http_batch_failure_retry_stale_and_restart(workflow_postgres, tmp_path, monkeypatch):
    console = _console(tmp_path, workflow_postgres)
    from tests.semantic_fixture_support import bind_fixture_selections
    bind_fixture_selections(console)
    researcher = console.create_account(username="anne", password="anne-secret", roles=("researcher",))
    reviewer = console.create_account(username="bert", password="bert-secret", roles=("reviewer",))
    receipt = console.ingest(
        actor_id=researcher["account_id"], filename="begrippen.html", content_type="text/html",
        data=b'<html><body><h1>Begrippen</h1><h2>1 Begrippen</h2>'
             b'<p>De Dutch Job Group is een meetinstrument voor werkbelasting.</p>'
             b'<p>Een observatie is een systematische waarneming van gedrag.</p></body></html>',
        ingest_kind="new", title="Begrippen", version="1.0", date="2026-09-20", live_url="",
        class_="richtlijn", family="begrippen", named_reviewers=[reviewer["account_id"]],
    )
    sid = receipt["snapshot_id"]
    ids = [obj["object_id"] for obj in normal_risk_batch_queue(console.snapshot_objects(sid), review_path="richtlijn", fragments=console.review_source_fragments(sid), bindings=console.object_review_bindings(sid))]
    assert len(ids) == 2
    client = _client(console)
    before = deepcopy(console.snapshot_objects(sid))
    reviews = console.workflow_review_store
    before_bindings, before_events = reviews.read_bindings(), reviews.read_events()
    data = {"snapshot_id": sid, "snapshot_revision": console.objects_revision(sid), "object_ids": ids,
            'applicable': 'yes', 'complete': 'yes', 'placed_correctly': 'yes', 'evidence_not_applicable': 'yes'}

    def unavailable_heads(*args, **kwargs):
        raise WorkflowDocumentStoreError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(console.workflow_document_store, "review_command_current_heads", unavailable_heads)
        failed = client.post("/review/normal-risk/batch-confirm", data=data, follow_redirects=False)
        assert failed.status_code == 400
        assert 'data-error-code="workflow_document_unavailable"' in failed.text
    assert console.workflow_document_store.list_document_objects(sid) == before
    assert reviews.read_bindings() == before_bindings
    assert reviews.read_events() == before_events
    outsider = console.create_account(username="onbenoemd", password="onbenoemd-secret", roles=("reviewer",))
    with pytest.raises(ConsoleError, match="reviewer_not_named_on_snapshot"):
        console.batch_review_normal_risk(
            actor_id=outsider["account_id"], snapshot_id=sid, object_ids=ids,
            expected_revision=data["snapshot_revision"],
        )
    assert console.workflow_document_store.list_document_objects(sid) == before
    assert reviews.read_bindings() == before_bindings
    assert reviews.read_events() == before_events

    def broken_heads(*args, **kwargs):
        raise AttributeError("broken heads")

    with monkeypatch.context() as patch:
        patch.setattr(console.workflow_document_store, "review_command_current_heads", broken_heads)
        with pytest.raises(AttributeError, match="broken heads"):
            review_command_heads(console.workflow_document_store, sid, ids)
        response = client.post("/review/normal-risk/batch-confirm", data=data)
        assert response.status_code == 500
        assert "broken heads" not in response.text

    def broken_reader(*args, **kwargs):
        raise AttributeError("broken binding projection")

    with monkeypatch.context() as patch:
        patch.setattr(console, "object_review_bindings", broken_reader)
        patch.setattr(console, "review_object", lambda **kwargs: pytest.fail("batch started before bindings were read"))
        with pytest.raises(AttributeError, match="broken binding projection"):
            console.batch_review_normal_risk(
                actor_id=reviewer["account_id"], snapshot_id=sid, object_ids=ids,
                expected_revision=data["snapshot_revision"],
            )
        response = client.post("/review/normal-risk/batch-confirm", data=data)
        assert response.status_code == 500
        assert "broken binding projection" not in response.text

        def unavailable_reader(*args, **kwargs):
            raise WorkflowReviewStoreError("offline")

        patch.setattr(console, "object_review_bindings", unavailable_reader)
        response = client.post("/review/normal-risk/batch-confirm", data=data)
        assert response.status_code == 400
        assert 'data-error-code="workflow_review_unavailable"' in response.text
        assert "offline" not in response.text
    assert console.objects_revision(sid) == data["snapshot_revision"]
    assert console.workflow_document_store.list_document_objects(sid) == before
    assert reviews.read_bindings() == before_bindings
    assert reviews.read_events() == before_events
    original = console.review_object

    def fail_second(**kwargs):
        if kwargs["object_id"] == ids[1]:
            raise RuntimeError("second_member_failure")
        return original(**kwargs)

    monkeypatch.setattr(console, "review_object", fail_second)
    assert client.post("/review/normal-risk/batch-confirm", data=data).status_code == 500
    assert console.workflow_document_store.list_document_objects(sid) == before
    assert reviews.read_bindings() == before_bindings
    assert reviews.read_events() == before_events

    restarted = _console(tmp_path, workflow_postgres)
    assert restarted.snapshot_objects(sid) == before
    client = _client(restarted)
    assert client.post("/review/normal-risk/batch-confirm", data=data, follow_redirects=False).status_code == 303
    committed = _console(tmp_path, workflow_postgres)
    selected = [obj for obj in committed.snapshot_objects(sid) if obj["object_id"] in ids]
    assert all(obj["governance"]["validation_status"] == "approved" for obj in selected)
    bindings = committed.object_review_bindings(sid)
    assert {b["object_id"] for b in bindings if b["decision"] == "approve" and b["valid"]} == set(ids)
    events = committed.workflow_review_store.read_events()
    assert len(events) > len(before_events)
    assert client.post("/review/normal-risk/batch-confirm", data=data, follow_redirects=False).status_code == 409
    assert committed.workflow_review_store.read_events() == events
    assert committed.object_review_bindings(sid) == bindings
