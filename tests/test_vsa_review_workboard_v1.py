"""VSA Slice 8: reviewer workboard over existing review queues.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations
from tests.semantic_fixture_support import bind_fixture_selections

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.publication.durable_publication_console_v1 import DurablePublicationConsole
from src.g2_source_store import G2SourceStoreError, build_g2_locator
from src.operations_console_v1 import review_stacks
from src.publication.publish_authorization_v1 import current_review_bindings
from src.review.proportionate_review_v1 import ProportionateReviewConsole
from src.review.review_workboard_v1 import review_work_item

ROOT = Path(__file__).resolve().parents[1]
HTML_FIXTURE = ROOT / "data/fixtures/source2_html_factory_fixture.html"
TEST_PASSWORD = __name__

pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


class _QueueConsole(ProportionateReviewConsole):
    def __init__(self, objects: list[dict[str, Any]], status: str = "in_review") -> None:
        from tests.review_authority_fixture_support import NoPendingAnnotations
        self.workflow_document_store = NoPendingAnnotations()
        self._test_objects = objects
        self._test_status = status

    def snapshot_objects(self, _snapshot_id: str, *, envelope=None) -> list[dict[str, Any]]:
        return deepcopy(self._test_objects)

    def object_review_bindings(self, _snapshot_id: str, *, objects=None) -> list[dict[str, Any]]:
        from tests.review_authority_fixture_support import approved_bindings
        rows = self._test_objects if objects is None else objects
        return current_review_bindings(rows, approved_bindings(self._test_objects))

    def review_source_fragments(self, _snapshot_id, **kwargs):
        from test_t4_single_knowledge_path_invariants import _allowed_source
        return _allowed_source()

    def document_status(self, _snapshot_id: str) -> str:
        return self._test_status


def _obj(
    object_id: str,
    object_type: str,
    *,
    validation_status: str = "needs_review",
    gate_result: str | None = "allowed",
    section_path: list[str] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "passage_register": {
            "status": "not_yet_assessed" if gate_result == "blocked" else "selected_as_candidate",
            "source": "extract",
        }
    }
    if gate_result is not None or section_path is not None:
        metadata["admission"] = {
            "gate_result": gate_result,
            "section_path": section_path or ["Hoofdstuk"],
        }
    if gate_result == "allowed" and object_type != "heading":
        metadata["semantic_passage"] = {
            "selection_origin": "proposal_selected",
            "spans": [{
                "block_id": f"block-{object_id}",
                "start": 0,
                "end": max(len(object_id), 1),
            }],
        }
    row = {
        "object_id": object_id,
        "object_version": "1.0",
        "confirmed_object_type": object_type,
        "object_type": object_type,
        "proposed_object_type": object_type,
        "metadata": metadata,
        "governance": {"validation_status": validation_status},
        "content": {"clean_text": object_id},
    }

    if gate_result == "allowed" and object_type != "heading":
        from test_t4_single_knowledge_path_invariants import _allowed_candidate
        fixture = _allowed_candidate()
        for key in ("content", "source", "provenance"):
            row[key] = deepcopy(fixture[key])
        row["metadata"]["semantic_passage"] = deepcopy(fixture["metadata"]["semantic_passage"])
    from src.integrity_kernel import stamp_canonical_hashes
    stamp_canonical_hashes(row)
    return row


def _envelope(*, reviewer: str = "reviewer-1") -> dict[str, Any]:
    return {
        "snapshot_id": "snap-test",
        "title": "Testdocument",
        "version": "1.0",
        "family": "zorg",
        "class": "richtlijn",
        "state": "captured_not_published",
        "named_reviewers": [reviewer],
    }


def _account(account_id: str = "reviewer-1") -> dict[str, Any]:
    return {"account_id": account_id, "roles": ["reviewer"], "username": account_id}


def test_work_item_reuses_existing_queue_order_and_deep_links() -> None:
    heading = _obj("heading", "heading")
    individual = _obj("contextual", "recommendation")
    batch = _obj("batch", "explanation")
    blocked = _obj("blocked", "explanation", gate_result="blocked")
    console = _QueueConsole([heading, individual, batch, blocked])

    item = review_work_item(console, account=_account(), envelope=_envelope())
    assert item is not None
    assert item["next_task"] == "contextual"
    assert item["next_href"].endswith("task=contextual")

    heading["governance"]["validation_status"] = "approved"
    console._test_objects = [heading, individual, batch, blocked]
    item = review_work_item(console, account=_account(), envelope=_envelope())
    assert item is not None
    assert item["next_task"] == "contextual"
    assert item["next_href"].endswith("task=contextual")

    individual["governance"]["validation_status"] = "approved"
    console._test_objects = [heading, individual, batch, blocked]
    item = review_work_item(console, account=_account(), envelope=_envelope())
    assert item is not None
    assert item["next_task"] == "batch"
    assert item["normal_passages"] == 1
    assert item["next_href"].endswith("task=batch")

    batch["governance"]["validation_status"] = "approved"
    console._test_objects = [heading, individual, batch, blocked]
    item = review_work_item(console, account=_account(), envelope=_envelope())
    assert item is not None
    assert item["remaining_review_items"] == 0
    assert item["work_state"] == "technical_repair"
    assert item["next_task"] == ""
    assert item["next_href"] == ""


def test_unassigned_document_is_not_a_work_item() -> None:
    console = _QueueConsole([_obj("heading", "heading")])

    item = review_work_item(
        console,
        account=_account("reviewer-other"),
        envelope=_envelope(reviewer="reviewer-1"),
    )

    assert item is None


def test_review_complete_status_does_not_masquerade_as_open_work() -> None:
    objects = [
        _obj("heading", "heading", validation_status="approved"),
        _obj("content", "explanation", validation_status="approved"),
    ]
    console = _QueueConsole(objects, status="ready_for_publication")

    item = review_work_item(console, account=_account(), envelope=_envelope())

    assert item is not None
    assert item["remaining_review_items"] == 0
    assert item["blocked_count"] == 0
    assert item["work_state"] == "complete"
    assert item["next_task"] == ""


class MemorySourceStore:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def store_verified(self, *, data: bytes, sha256: str, filename: str) -> str:
        locator = build_g2_locator(sha256=sha256, filename=filename)
        self.blobs[locator] = bytes(data)
        return locator

    def load_verified(self, locator: str) -> bytes:
        try:
            return self.blobs[locator]
        except KeyError as exc:
            raise G2SourceStoreError("canonical_source_missing") from exc


def _system(tmp_path: Path, *, production_console) -> tuple[DurablePublicationConsole, dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    source = MemorySourceStore()
    console = production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "runtime",
        immutable_source_store=source,
    )
    accounts = {
        "researcher": console.create_account(
            username="researcher.anne",
            password=TEST_PASSWORD,
            roles=("researcher", "reviewer"),
        ),
        "reviewer_a": console.create_account(
            username="reviewer.a",
            password=TEST_PASSWORD,
            roles=("reviewer",),
        ),
        "reviewer_b": console.create_account(
            username="reviewer.b",
            password=TEST_PASSWORD,
            roles=("reviewer",),
        ),
        "publisher": console.create_account(
            username="publisher.carla",
            password=TEST_PASSWORD,
            roles=("publisher",),
        ),
    }
    common = {
        "actor_id": accounts["researcher"]["account_id"],
        "data": HTML_FIXTURE.read_bytes(),
        "content_type": "text/html",
        "ingest_kind": "new",
        "version": "1.0",
        "date": "2025-04-01",
        "live_url": "https://example.test/continentie",
        "class_": "richtlijn",
        "family": "continentie",
    }
    first = console.ingest(
        **common,
        filename="document-a.html",
        title="Document A",
        named_reviewers=[accounts["reviewer_a"]["account_id"]],
    )
    second = console.ingest(
        **common,
        filename="document-b.html",
        title="Document B",
        named_reviewers=[accounts["reviewer_b"]["account_id"]],
    )
    return console, accounts, first, second


def _client(console: DurablePublicationConsole, *, production_app) -> TestClient:
    app = production_app(console)
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


def _login(client: TestClient, username: str) -> None:
    response = client.post(
        "/login",
        data={"username": username, "password": TEST_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_review_landing_is_assignment_scoped_workboard(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, first, second = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    _login(client, "reviewer.a")

    page = client.get("/review")

    assert page.status_code == 200
    assert "data-review-workboard" not in page.text
    assert "Nu voor jou · 1 document" in page.text
    assert "Document A" in page.text
    assert str(first["snapshot_id"]) in page.text
    assert "Document B" not in page.text
    assert str(second["snapshot_id"]) not in page.text
    assert 'data-personal-review-action' in page.text
    assert "Beginnen" in page.text
    assert 'data-personal-open' in page.text
    assert 'data-open-work-ratio' not in page.text


def test_selected_document_keeps_existing_review_dashboard(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, first, _second = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    _login(client, "reviewer.a")

    page = client.get(f"/review?document={first['snapshot_id']}")

    assert page.status_code == 200
    assert "data-review-workboard" not in page.text
    assert "Jouw open beoordelingen" in page.text
    assert "Document A" in page.text


def test_retired_heading_batch_preserves_guideline_objects(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, first, _second = _system(tmp_path, production_console=production_console)
    snapshot_id = str(first["snapshot_id"])
    objects = console.snapshot_objects(snapshot_id)
    headings, _ = review_stacks(objects, review_path="richtlijn")
    heading_ids = [
        str(row["object_id"])
        for row in headings
        if (row.get("governance") or {}).get("validation_status")
        not in {"approved", "rejected", "superseded"}
    ]
    assert heading_ids

    client = _client(console, production_app=production_app)
    _login(client, "reviewer.a")
    response = client.post(
        "/review/headings/batch-confirm",
        data={
            "snapshot_id": snapshot_id,
            "snapshot_revision": console.objects_revision(snapshot_id),
            "object_ids": heading_ids,
        },
        follow_redirects=False,
    )

    assert response.status_code == 404
    assert console.snapshot_objects(snapshot_id) == objects



def test_workboard_read_does_not_persist_progress_or_change_objects(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, first, _second = _system(tmp_path, production_console=production_console)
    snapshot_id = str(first["snapshot_id"])
    before_envelopes = deepcopy(console.list_envelopes())
    before_revision = console.objects_revision(snapshot_id)
    client = _client(console, production_app=production_app)
    _login(client, "reviewer.a")

    page = client.get("/review")

    assert page.status_code == 200
    assert console.list_envelopes() == before_envelopes
    assert console.objects_revision(snapshot_id) == before_revision
    assert all("review_progress" not in row for row in console.list_envelopes())


def test_publisher_can_open_readonly_team_workboard(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, _first, _second = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    page = client.get("/review")

    assert page.status_code == 200
    assert "Alle reviewtrajecten" in page.text
    assert "Alleen lezen" in page.text
    assert "reviewer_role_required" not in page.text


def test_binding_failure_cannot_reopen_approved_work(monkeypatch):
    console = _QueueConsole([_obj("approved", "recommendation", validation_status="approved")])
    args = dict(account=_account(), envelope=_envelope())
    assert review_work_item(console, **args)["actionable_review_duties"] == 0

    def broken_reader(sid, *, objects):
        assert sid == args["envelope"]["snapshot_id"]
        assert objects == console.snapshot_objects(sid)
        raise AttributeError("broken binding projection")

    monkeypatch.setattr(console, "object_review_bindings", broken_reader)
    with pytest.raises(AttributeError, match="broken binding projection"):
        review_work_item(console, **args)


@pytest.mark.parametrize("route", ["workboard", "inventory", "batch"])
@pytest.mark.parametrize("failure", ["missing", "internal", "storage", "unknown_snapshot", "invalid_result"])
def test_required_review_bindings(monkeypatch, route, failure):
    from src.console_error import ConsoleError
    from src.review.review_room_ui_v1 import _review_document_source_inputs
    from src.review.proportionate_review_v1 import render_normal_risk_batch_panel
    from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError

    console = _QueueConsole([_obj("open", "explanation")])
    envelope = _envelope()
    sid = envelope["snapshot_id"]
    objects = console.snapshot_objects(sid)
    monkeypatch.setattr(console, "_envelope", lambda sid: envelope)

    def read():
        if route == "workboard":
            return review_work_item(console, account=_account(), envelope=envelope)["actionable_review_duties"]
        if route == "inventory":
            return _review_document_source_inputs(console, sid, objects, None)[0]
        return render_normal_risk_batch_panel(console, sid, snapshot=(objects, "rev"))

    monkeypatch.setattr(console, "object_review_bindings", lambda *args, **kwargs: [])
    result = read()
    if route == "workboard":
        assert result == 1
    elif route == "inventory":
        assert result == []
    else:
        assert result

    def unavailable(*args, **kwargs):
        if failure == "invalid_result":
            return None
        if failure == "storage":
            raise WorkflowReviewStoreError("read failed")
        if failure == "unknown_snapshot":
            raise ConsoleError("unknown_snapshot")
        raise AttributeError("object_review_bindings")

    if failure == "missing":
        monkeypatch.setattr(type(console), "object_review_bindings", property(unavailable))
    else:
        monkeypatch.setattr(console, "object_review_bindings", unavailable)
    if failure == "internal":
        with pytest.raises(AttributeError, match="object_review_bindings"):
            read()
        return
    expected = "unknown_snapshot" if failure == "unknown_snapshot" else "workflow_review_unavailable"
    with pytest.raises(ConsoleError) as error:
        read()
    assert error.value.code == expected
    if failure in ("missing", "storage"):
        cause = WorkflowReviewStoreError if failure == "storage" else AttributeError
        assert isinstance(error.value.__cause__, cause)
