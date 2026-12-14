"""VSA Slice 7: conservative PG lists and full selected-publication readiness.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

import asyncio
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.review import review_room_ui_v1 as console_ui
from src.documents.document_status_ui_v1 import install_document_status_ui
from src.documents.document_status_v1 import (
    DocumentStatusReadinessMixin,
    derive_lifecycle_status,
)
from src.publication.durable_publication_console_v1 import DurablePublicationConsole
from src.publication import publish_readiness_ui_v1 as publish_ui
from src.g2_source_store import G2SourceStoreError, build_g2_locator
from src.operations_console_v1 import ConsoleError, review_lane
from src.vorming.passage_register_v1 import passage_register_of
from src.review.review_disposition_v1 import definitive_review_disposition
from src.workflows.workflow_badge_counts_postgres_v1 import (
    FastBadgePostgresCompleteWorkflowDurablePublicationConsole,
    FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole,
)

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


@pytest.mark.parametrize(('status_fields', 'label'), [
    ({'meaningful_status': 'blocked', 'status': 'published', 'state': 'in_review'}, 'vastgelopen'),
    ({'status': 'published', 'state': 'in_review'}, 'gepubliceerd'),
    ({'state': 'in_review'}, 'in review'),
])
def test_document_card_renders_status_without_installation(status_fields, label):
    row = {'title': 'Bron', 'version': '1', 'family': 'Onderwerp', 'class': 'Richtlijn', **status_fields}
    assert f'status <b>{label}</b>' in console_ui._document_card_heading(row)


def test_shared_card_renderer_keeps_concurrent_request_statuses_isolated():
    request_status = ContextVar('test_request_status')

    class Console:
        _tree_publication_batch = ContextVar('test_publication_batch', default=None)

        def session_account(self, token):
            assert token == request_status.get()

        def list_document_lifecycle_statuses(self):
            return {'shared': {'presentation_status': request_status.get()}}

    async def exercise():
        app = FastAPI()
        renderer = console_ui._document_card_heading
        assert publish_ui._document_card_heading is renderer
        install_document_status_ui(app, Console(), session_cookie_name='test_session')
        assert console_ui._document_card_heading is publish_ui._document_card_heading is renderer

        row = {'snapshot_id': 'shared', 'title': 'Bron', 'version': '1',
               'family': 'Onderwerp', 'class': 'Richtlijn', 'status': 'in_review'}
        overlap = asyncio.Barrier(2)

        @app.get('/tree')
        async def card():
            await asyncio.wait_for(overlap.wait(), timeout=5)
            return {
                'status': renderer(row),
                'explicit': renderer({**row, 'meaningful_status': 'ready_for_publication'}),
                'hidden': renderer({**row, 'status_shown_below': True}),
            }

        async def fetch(status):
            token = request_status.set(status)
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                             base_url='https://testserver',
                                             cookies={'test_session': status}) as client:
                    response = await client.get('/tree')
                response.raise_for_status()
                return response.json()
            finally:
                request_status.reset(token)

        blocked, published = await asyncio.gather(fetch('blocked'), fetch('published'))
        assert 'status <b>vastgelopen</b>' in blocked['status']
        assert 'status <b>gepubliceerd</b>' in published['status']
        for card_result in (blocked, published):
            assert 'status <b>klaar voor publicatie</b>' in card_result['explicit']
            assert 'status <b>' not in card_result['hidden']
        assert 'status <b>in review</b>' in renderer(row)

    asyncio.run(exercise())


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


def _system(tmp_path: Path, *, production_console) -> tuple[DurablePublicationConsole, dict[str, dict[str, Any]], dict[str, Any], MemorySourceStore]:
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
        "reviewer": console.create_account(
            username="reviewer.bert",
            password=TEST_PASSWORD,
            roles=("reviewer",),
        ),
        "publisher": console.create_account(
            username="publisher.carla",
            password=TEST_PASSWORD,
            roles=("publisher",),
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
    return console, accounts, receipt, source


def _complete_review(
    console: DurablePublicationConsole,
    accounts: dict[str, dict[str, Any]],
    receipt: dict[str, Any],
) -> None:
    snapshot_id = str(receipt["snapshot_id"])
    target = next(
        obj
        for obj in console.snapshot_objects(snapshot_id)
        if obj.get("object_type") == "unclassified"
    )
    console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=snapshot_id,
        object_id=target["object_id"],
        decision="approve",
        confirmed_object_type="explanation",
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    for obj in console.snapshot_objects(snapshot_id):
        if obj.get("object_id") == target["object_id"]:
            continue
        if passage_register_of(obj).get("status") != "selected_as_candidate":
            continue
        if (obj.get("governance") or {}).get("validation_status") in {
            "approved",
            "rejected",
            "superseded",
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


def _selected_publish(client):
    """Overzicht is compact (H1); de volledige status MOET via het gekozen document lopen."""
    import re
    overview = client.get("/publish")
    assert overview.status_code == 200
    snapshot_id = re.search(r'data-publish-document="([^"]+)"', overview.text).group(1)
    return client.get("/publish", params={"document": snapshot_id})


def _assert_room_statuses(
    client: TestClient,
    *,
    researcher_username: str,
    publisher_username: str,
    expected_label: str,
    expected_list_label: str | None = None,
) -> None:
    list_label = expected_list_label or expected_label
    _login(client, researcher_username)
    tree = client.get("/tree")
    review = client.get("/review")
    assert tree.status_code == 200
    assert review.status_code == 200
    assert f'<span class="visually-hidden">Status: </span>{list_label}</span>' in tree.text
    assert 'data-workboard-document=' in review.text
    assert 'data-personal-state=' in review.text
    assert f"status <b>{list_label}</b>" not in review.text

    _login(client, publisher_username)
    publish = _selected_publish(client)
    assert publish.status_code == 200
    assert f"status <b>{expected_label}</b>" in publish.text


def test_status_precedence_is_deterministic_and_fail_closed() -> None:
    assert derive_lifecycle_status(
        release_status="published", serving_status="active",
        readiness={"publication_ready": False},
    )["presentation_status"] == "published"
    assert derive_lifecycle_status(
        release_status="none", serving_status="inactive",
        readiness={"publication_ready": True},
    )["presentation_status"] == "ready_for_publication"
    assert derive_lifecycle_status(
        release_status="none", serving_status="inactive",
        readiness={"curation_ready": True, "technical_ready": False},
    )["presentation_status"] == "blocked"
    assert derive_lifecycle_status(
        release_status="none", serving_status="inactive",
        readiness={"curation_ready": False, "technical_ready": True},
    )["presentation_status"] == "in_review"
    assert derive_lifecycle_status(
        release_status="none", serving_status="inactive",
        readiness={},
    )["presentation_status"] == "processing"


def test_read_only_status_does_not_widen_publisher_authority(tmp_path: Path, *, production_console) -> None:
    console, accounts, receipt, _source = _system(tmp_path, production_console=production_console)
    snapshot_id = str(receipt["snapshot_id"])

    assert console.document_status(snapshot_id) == "in_review"
    with pytest.raises(ConsoleError, match="publisher_role_required"):
        console.consider_publish(
            actor_id=accounts["researcher"]["account_id"],
            snapshot_id=snapshot_id,
        )


def test_open_review_keeps_owner_statuses_and_personal_review_work_separate(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, _receipt, _source = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)

    _assert_room_statuses(
        client,
        researcher_username="researcher.anne",
        publisher_username="publisher.carla",
        expected_label="in review",
    )
    assert "captured_not_published" not in _selected_publish(client).text


def test_complete_review_moves_from_blocked_to_ready_without_persisting_status(tmp_path: Path, *, production_console) -> None:
    console, accounts, receipt, source = _system(tmp_path, production_console=production_console)
    snapshot_id = str(receipt["snapshot_id"])
    _complete_review(console, accounts, receipt)

    assert console.document_status(snapshot_id) == "ready_for_publication"
    stored = console._envelope(snapshot_id)
    assert stored["state"] == "captured_not_published"
    assert "meaningful_status" not in stored

    source.blobs.pop(str(receipt["immutable_storage_locator"]))
    assert console.document_status(snapshot_id) == "blocked"
    assert console._envelope(snapshot_id)["state"] == "captured_not_published"


def test_fast_lists_stay_conservative_while_publication_checks_current_readiness(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, source = _system(tmp_path, production_console=production_console)
    snapshot_id = str(receipt["snapshot_id"])
    _complete_review(console, accounts, receipt)
    client = _client(console, production_app=production_app)

    _assert_room_statuses(
        client,
        researcher_username="researcher.anne",
        publisher_username="publisher.carla",
        expected_label="klaar voor publicatie",
        expected_list_label="in review",
    )

    locator = str(receipt["immutable_storage_locator"])
    source.blobs.pop(locator)
    _assert_room_statuses(
        client,
        researcher_username="researcher.anne",
        publisher_username="publisher.carla",
        expected_label="vastgelopen",
        expected_list_label="in review",
    )

    source.blobs[locator] = HTML_FIXTURE.read_bytes()
    result = console.publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=snapshot_id,
    )
    assert result["status"] == "PASS"
    assert console.document_status(snapshot_id) == "published"
    _assert_room_statuses(
        client,
        researcher_username="researcher.anne",
        publisher_username="publisher.carla",
        expected_label="gepubliceerd",
    )


def test_postgres_workflow_console_inherits_same_derived_status_policy() -> None:
    assert issubclass(FastBadgePostgresCompleteWorkflowDurablePublicationConsole, DocumentStatusReadinessMixin)
    assert issubclass(FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole, DocumentStatusReadinessMixin)


def test_publish_evaluates_readiness_once_per_document_and_refreshes_next_request(tmp_path, monkeypatch, *, production_app, production_console):
    console, accounts, receipt, source = _system(tmp_path, production_console=production_console)
    _complete_review(console, accounts, receipt)
    original = console.publication_readiness
    calls = []
    def measured(snapshot_id):
        calls.append(snapshot_id)
        return original(snapshot_id)
    monkeypatch.setattr(console, "publication_readiness", measured)
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")
    calls.clear()
    first = client.get("/publish", params={"document": receipt["snapshot_id"]})
    assert first.status_code == 200
    assert "klaar voor publicatie" in first.text
    assert calls == [receipt["snapshot_id"]]
    source.blobs.pop(str(receipt["immutable_storage_locator"]))
    calls.clear()
    second = client.get("/publish", params={"document": receipt["snapshot_id"]})
    assert second.status_code == 200
    assert "vastgelopen" in second.text
    assert calls == [receipt["snapshot_id"]]
