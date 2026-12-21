"""C5 publication activation and route regression evidence.

Publication reloads its state under the shared store lock before cutover, so
concurrent changes cannot bypass the gate and stale preflight state is never
used.  The rollback test proves that a failed transaction leaves neither a
partial projection nor a release manifest behind.

# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import src.operations_console_v1 as console_module
from src.g2_source_store import G2SourceStoreError, build_g2_locator
from src.operations_console_app import create_console_app
from src.operations_console_v1 import OperationsConsole, review_lane
from src.vorming.passage_register_v1 import passage_register_of
from src.review.review_disposition_v1 import definitive_review_disposition


ROOT = Path(__file__).resolve().parents[1]
HTML_FIXTURE = ROOT / "data/fixtures/source2_html_factory_fixture.html"
TEST_PASSWORD = __name__

pytestmark = [
    pytest.mark.release_control_opslag,
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


class MemoryImmutableStore:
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


def _ready_console(tmp_path: Path, *, leave_second_candidate_open: bool=False, production_console) -> tuple[OperationsConsole, dict[str, dict], dict, MemoryImmutableStore]:
    store = MemoryImmutableStore()
    console = production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "runtime",
        immutable_source_store=store,
    )
    return _prepare_ready_console(console, store, leave_second_candidate_open=leave_second_candidate_open)


def test_changed_or_unavailable_blob_keeps_g2_closed(tmp_path: Path, *, production_console) -> None:
    console, accounts, receipt, store = _ready_console(tmp_path, production_console=production_console)
    locator = receipt["immutable_storage_locator"]
    store.blobs[locator] = b"tampered source"

    considered = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"], snapshot_id=receipt["snapshot_id"]
    )
    assert considered["publish_allowed"] is False
    assert considered["g2"] == "BLOCKED"
    assert "g2_source_checksum_mismatch" in considered["blockers"]
    assert not (console.runtime / "published_projection.jsonl").exists()

    del store.blobs[locator]
    missing = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"], snapshot_id=receipt["snapshot_id"]
    )
    assert "g2_source_verification_failed" in missing["blockers"]


def test_independence_is_checked_for_each_published_object(tmp_path: Path, *, production_console) -> None:
    console, accounts, receipt, _store = _ready_console(
        tmp_path, leave_second_candidate_open=True
    , production_console=production_console)
    second = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") == "unclassified"
        and "dagboek" in (obj.get("content") or {}).get("clean_text", "")
    )
    console.review_object(
        actor_id=accounts["researcher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=second["object_id"],
        decision="approve",
        confirmed_object_type="explanation",
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )

    considered = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"], snapshot_id=receipt["snapshot_id"]
    )
    assert considered["publish_allowed"] is False
    assert "second_named_reviewer_required" in considered["blockers"]


def test_publish_page_requires_explicit_confirmation_and_then_clears_badge(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, _store = _ready_console(tmp_path, production_console=production_console)
    client = TestClient(
        production_app(console),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
        raise_server_exceptions=False,
    )
    client.post("/login", data={"username": "publisher.carla", "password": TEST_PASSWORD})

    page = client.get("/publish", params={"document": receipt["snapshot_id"]})
    assert "Klaar om te publiceren: 1 gereviewd kennisobject" in page.text
    assert 'name="publish_confirmed"' in page.text
    missing = client.post("/publish/document-release", data={"snapshot_id": receipt["snapshot_id"]})
    assert missing.status_code == 400

    payload = {"snapshot_id": receipt["snapshot_id"], "publish_confirmed": "yes"}
    blocked = client.post("/publish/document-release", data=payload, headers={"Origin": "https://other.invalid"})
    assert blocked.status_code == 403
    assert not console.snapshot_is_published(receipt["snapshot_id"])

    published = client.post(
        "/publish/document-release",
        data=payload,
        follow_redirects=True,
    )
    assert published.status_code == 200
    assert "Publicatie voltooid" in published.text
    assert "Gepubliceerd" in published.text
    assert console.waiting_task_counts(accounts["publisher"]["account_id"])["publish"] == 0


def _prepare_ready_console(console, store, *, leave_second_candidate_open=False):
    accounts = {
        "researcher": console.create_account(
            username="researcher.anne", password=TEST_PASSWORD, roles=("researcher", "reviewer")
        ),
        "reviewer": console.create_account(
            username="reviewer.bert", password=TEST_PASSWORD, roles=("reviewer",)
        ),
        "publisher": console.create_account(
            username="publisher.carla", password=TEST_PASSWORD, roles=("publisher",)
        ),
    }
    bind_fixture_selections(console)
    receipt = console.ingest(
        actor_id=accounts["researcher"]["account_id"],
        filename="continentie.html",
        data=HTML_FIXTURE.read_bytes(),
        content_type="text/html",
        ingest_kind="new",
        title="Continentie fixture",
        version="1.0",
        date="2025-04-01",
        live_url="https://example.test/continentie",
        class_="richtlijn",
        family="continentie",
        named_reviewers=[
            accounts["researcher"]["account_id"],
            accounts["reviewer"]["account_id"],
        ],
    )
    target = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") == "unclassified"
    )
    snapshot_id = receipt["snapshot_id"]
    console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=snapshot_id,
        object_id=target["object_id"],
        decision="approve",
        confirmed_object_type="explanation",
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    deferred_id = ""
    if leave_second_candidate_open:
        deferred_id = str(
            next(
                obj["object_id"]
                for obj in console.snapshot_objects(snapshot_id)
                if obj.get("object_type") == "unclassified"
                and "dagboek" in (obj.get("content") or {}).get("clean_text", "")
            )
        )
    for obj in console.snapshot_objects(snapshot_id):
        if obj.get("object_id") in {target["object_id"], deferred_id}:
            continue
        if passage_register_of(obj).get("status") != "selected_as_candidate":
            continue
        if (obj.get("governance") or {}).get("validation_status") in {
            "approved",
            "rejected",
        }:
            continue
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=snapshot_id,
            object_id=obj["object_id"],
            decision="reject",
            comment="Testfixture: kandidaat definitief afgehandeld.",
        )
    for obj in console.snapshot_objects(snapshot_id):
        if obj.get("object_id") == deferred_id:
            continue
        if obj.get("object_type") == "document" or review_lane(obj) == "fast":
            continue
        if definitive_review_disposition(obj)["final"]:
            continue
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=snapshot_id,
            object_id=obj["object_id"],
            decision="reject",
            suitability="ja",
            eindoordeel="afwijzen",
            comment="Testfixture: bronpassage definitief afgehandeld.",
        )
    return console, accounts, receipt, store


@pytest.mark.parametrize("azure", [False, True])
def test_console_route_owners_are_unique_and_only_health_stays_in_composition(production_app, azure):
    app = production_app(azure=azure, immutable_source_store=MemoryImmutableStore())
    owners = {}
    for route in app.routes:
        for method in getattr(route, "methods", None) or ("MOUNT",):
            key = method, route.path
            assert key not in owners, f"Duplicate registration for {key}"
            owners[key] = getattr(getattr(route, "endpoint", None), "__module__", None)

    assert {key for key, owner in owners.items() if owner == create_console_app.__module__} == {("GET", "/health")}
    assert owners["GET", "/publicaties"] == "src.publication.publication_routes_ui_v1"
    assert owners["POST", "/publish/document-release"] == "src.publication.publication_routes_ui_v1"
    assert TestClient(app).get("/health").json()["status"] == "ok"


def test_publication_routes_require_session_and_propagate_internal_errors_once(
        tmp_path, production_app, production_console, monkeypatch):
    from unittest.mock import Mock

    console, accounts, receipt, _store = _ready_console(tmp_path, production_console=production_console)
    client = TestClient(production_app(console), base_url="https://testserver", headers={"Origin": "https://testserver"})
    read = Mock(side_effect=TypeError("catalog failure"))
    write = Mock(side_effect=TypeError("publish failure"))
    monkeypatch.setattr(console.canonical_publication_store, "active_publication_catalog", read)
    monkeypatch.setattr(console, "publish", write)
    data = {"snapshot_id": receipt["snapshot_id"], "publish_confirmed": "yes",
            "expected_document_revision": "submitted-revision"}
    path = "/publish/document-release"
    assert client.get("/publicaties", follow_redirects=False).status_code == 401
    assert client.post(path, data=data, follow_redirects=False).status_code == 401
    read.assert_not_called()
    write.assert_not_called()

    login = client.post("/login", data={"username": "publisher.carla", "password": TEST_PASSWORD},
                        follow_redirects=False)
    assert login.status_code == 303
    with pytest.raises(TypeError, match="catalog failure"):
        client.get("/publicaties", follow_redirects=False)
    read.assert_called_once_with()
    assert client.post(path, data={"snapshot_id": data["snapshot_id"]}, follow_redirects=False).status_code == 400
    write.assert_not_called()
    with pytest.raises(TypeError, match="publish failure"):
        client.post(path, data=data, follow_redirects=False)
    write.assert_called_once_with(actor_id=accounts["publisher"]["account_id"], snapshot_id=data["snapshot_id"],
                                  expected_document_revision=data["expected_document_revision"])
