"""VSA Slice 5: actionable Publish room over the existing readiness contract.

# release-control-evidence: toegang
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
# release-control-evidence: concurrent stale
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.publication.durable_publication_console_v1 import DurablePublicationConsole
from src.g2_source_store import G2SourceStoreError, build_g2_locator
from src.operations_console_v1 import review_lane
from src.vorming.passage_register_v1 import passage_register_of
from src.publication.publication_readiness_v1 import source_passage_closure
from src.publication.publish_readiness_ui_v1 import publish_readiness_view
from src.review.review_disposition_v1 import definitive_review_disposition

ROOT = Path(__file__).resolve().parents[1]
HTML_FIXTURE = ROOT / "data/fixtures/source2_html_factory_fixture.html"
TEST_PASSWORD = __name__

pytestmark = [
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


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


def _console_with_document(tmp_path: Path, *, production_console) -> tuple[DurablePublicationConsole, dict[str, dict[str, Any]], dict[str, Any], MemorySourceStore]:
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
    from src.vorming.human_annotation_projection_v1 import has_literal_support
    literal_support = has_literal_support(target, console.review_source_fragments(snapshot_id))
    console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=snapshot_id,
        object_id=target["object_id"],
        decision="approve",
        assessment=affirmative_assessment(), evidence_not_applicable=not literal_support,
        confirmed_object_type="explanation",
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
    return TestClient(
        app,
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
        raise_server_exceptions=False,
    )


def _only_snapshot(console) -> str:
    (envelope,) = console.list_envelopes()
    return str(envelope["snapshot_id"])


def _login(client: TestClient, username: str) -> None:
    response = client.post(
        "/login",
        data={"username": username, "password": TEST_PASSWORD},
    )
    assert response.status_code in {200, 302, 303}


def test_view_model_preserves_codes_order_categories_and_recovery() -> None:
    considered = {
        "state": "captured_not_published",
        "publication_ready": False,
        "publish_allowed": False,
        "publishable_object_count": 1,
        "curation_ready": False,
        "curation_blockers": [
            "review_work_incomplete",
            "source_passage_review_incomplete",
        ],
        "unresolved_review_object_count": 2,
        "unresolved_source_passage_count": 3,
        "technical_ready": False,
        "technical_blockers": [
            "four_eyes_required",
            "g2_source_store_unavailable",
        ],
        "blockers": [
            "four_eyes_required",
            "review_work_incomplete",
            "source_passage_review_incomplete",
            "g2_source_store_unavailable",
        ],
    }

    view = publish_readiness_view(
        snapshot_id="snap-test",
        envelope_state="captured_not_published",
        considered=considered,
    )

    assert view["overall_state"] == "blocked"
    assert view["blocker_codes"] == considered["blockers"]
    assert view["curation_blocker_codes"] == considered["curation_blockers"]
    assert view["technical_blocker_codes"] == considered["technical_blockers"]
    assert view["unresolved_review_object_count"] == 2
    assert view["unresolved_source_passage_count"] == 3
    assert view["curation_blockers"][0]["recovery_href"] == "/review?document=snap-test"
    assert view["technical_blockers"][0]["recovery_href"] == "/review?document=snap-test"
    assert view["technical_blockers"][1]["recovery_href"] is None


@pytest.mark.parametrize("source_action,path", [
    # Source work opens the document evidence on Documenten (Slice 1); the retired
    # repair task is never linked from Publiceren.
    ("source_disposition", "/tree?document=snap-test"),
    ("technical_repair", "/tree?document=snap-test"),
    ("none", "/tree?document=snap-test"),
])
def test_open_source_action_keeps_the_existing_recovery_destination(source_action, path):
    code = "source_passage_review_incomplete"
    raw = {"curation_blockers": [code], "blockers": [code], "object_readiness": [
        {"object_id": "waiting", "source_action": "none", "blockers": [code]},
        {"object_id": "source", "source_action": source_action, "blockers": [code]},
    ]}
    view = publish_readiness_view(snapshot_id="snap-test", envelope_state="in_review", considered=raw)
    assert view["curation_blockers"][0]["recovery_href"] == path
    assert view["approved_objects"] == []


def test_open_graph_review_keeps_the_graph_in_its_review_workplace():
    code = "decision_graph_review_incomplete"
    row = {"state": "Goedgekeurd", "invalid": [], "blockers": []}
    raw = {"curation_blockers": [code], "blockers": [code], "object_readiness": [row]}
    view = publish_readiness_view(snapshot_id="snap-test", envelope_state="in_review",
                                  decision_tree=True, considered=raw)
    assert view["approved_objects"] == []
    assert view["curation_blockers"][0]["recovery_href"] == "/review/decision-graph?document=snap-test"


def test_publisher_keeps_review_policy_recovery_but_not_assigned_review_work():
    from src.publication.publish_readiness_ui_v1 import _render_publish_state

    codes = ["archived_required_review_unfilled", "decision_graph_review_incomplete"]
    raw = {"curation_blockers": codes, "blockers": codes, "object_readiness": []}
    view = publish_readiness_view(snapshot_id="snap-test", envelope_state="in_review",
                                  decision_tree=True, considered=raw)
    html = _render_publish_state(view, can_review=False)
    # The policy route sends a publisher to reviewer replacement, which only a publisher may do.
    assert 'href="/review/policy?document=snap-test"' in html
    assert "/review/decision-graph?" not in html
    assert "Taak voor een toegewezen reviewer." in html


def test_invalid_approval_does_not_enter_the_publication_workspace():
    valid = {"state": "Goedgekeurd", "invalid": [], "blockers": []}
    stale = {**valid, "invalid": ["approved_without_current_binding"]}
    raw = {"object_readiness": [valid, stale]}
    view = publish_readiness_view(snapshot_id="snap-test", envelope_state="in_review", considered=raw)
    assert view["approved_objects"] == [valid]


def test_publish_page_separates_curation_and_technical_blockers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, production_app, production_console) -> None:
    console, _accounts, receipt, _source = _console_with_document(tmp_path, production_console=production_console)
    curation_blockers = ["source_passage_review_incomplete", "review_repair_incomplete", "review_disposition_inconsistent"]
    considered = {
        "state": "captured_not_published",
        "publication_ready": False,
        "publish_allowed": False,
        "publishable_object_count": 1,
        "curation_ready": False,
        "curation_blockers": curation_blockers,
        "unresolved_review_object_count": 0,
        "unresolved_source_passage_count": 4,
        "technical_ready": False,
        "technical_blockers": ["four_eyes_required"],
        "blockers": ["four_eyes_required", *curation_blockers],
    }
    monkeypatch.setattr(
        console,
        "consider_publish",
        lambda *, actor_id, snapshot_id: dict(considered),
    )
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    page = client.get("/publish", params={"document": _only_snapshot(console)})

    assert page.status_code == 200
    assert 'data-publication-state="blocked"' in page.text
    assert 'data-readiness-category="curation"' in page.text
    assert 'data-readiness-category="technical"' in page.text
    assert 'data-blocker-code="source_passage_review_incomplete"' in page.text
    assert 'data-blocker-code="four_eyes_required"' in page.text
    assert "Nog 4 inhoudelijke bronpassage(s)" in page.text
    assert "Er staat nog een inhoudelijke correctie open." in page.text
    assert "De reviewuitkomst en de vastgelegde passage-afhandeling zijn niet consistent." in page.text
    assert "task=repair" not in page.text
    assert 'data-publish-form' not in page.text
    assert str(receipt["snapshot_id"]) in page.text


def test_publish_form_is_only_rendered_for_publication_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, production_app, production_console) -> None:
    console, _accounts, _receipt, _source = _console_with_document(tmp_path, production_console=production_console)
    monkeypatch.setattr(
        console,
        "consider_publish",
        lambda *, actor_id, snapshot_id: {
            "state": "captured_not_published",
            "publication_ready": True,
            "publish_allowed": True,
            "publishable_object_count": 2,
            "curation_ready": True,
            "curation_blockers": [],
            "technical_ready": True,
            "technical_blockers": [],
            "blockers": [],
        },
    )
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    page = client.get("/publish", params={"document": _only_snapshot(console)})

    assert page.status_code == 200
    assert 'data-publication-state="ready"' in page.text
    assert "Klaar om te publiceren: 2 gereviewde kennisobjecten" in page.text
    assert 'data-publish-form' in page.text
    assert 'name="publish_confirmed"' in page.text


def test_published_document_has_no_publish_form(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, production_app, production_console) -> None:
    console, _accounts, _receipt, _source = _console_with_document(tmp_path, production_console=production_console)
    monkeypatch.setattr(
        console,
        "consider_publish",
        lambda *, actor_id, snapshot_id: {
            "state": "published",
            "publication_ready": False,
            "publish_allowed": False,
            "publishable_object_count": 0,
            "curation_ready": True,
            "curation_blockers": [],
            "technical_ready": False,
            "technical_blockers": ["already_published"],
            "blockers": ["already_published"],
        },
    )
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    page = client.get("/publish", params={"document": _only_snapshot(console)})

    assert page.status_code == 200
    assert 'data-publication-state="published"' in page.text
    assert "Gepubliceerd" in page.text
    assert 'data-publish-form' not in page.text


def test_publish_room_requires_publisher_role(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, _receipt, _source = _console_with_document(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    _login(client, "researcher.anne")

    page = client.get("/publish")

    assert page.status_code == 403
    assert 'data-error-code="publisher_role_required"' in page.text
    assert "Je account heeft geen rechten om te publiceren." in page.text


def test_direct_post_cannot_bypass_backend_readiness(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, receipt, _source = _console_with_document(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    blocked = client.post(
        "/publish/document-release",
        data={"snapshot_id": receipt["snapshot_id"], "publish_confirmed": "yes"},
    )

    assert blocked.status_code == 400
    assert console.snapshot_is_published(receipt["snapshot_id"]) is False


def test_stale_ready_page_is_rechecked_on_publish_post(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, source = _console_with_document(tmp_path, production_console=production_console)
    _complete_review(console, accounts, receipt)
    client = _client(console, production_app=production_app)
    _login(client, "publisher.carla")

    ready = client.get("/publish", params={"document": receipt["snapshot_id"]})
    assert ready.status_code == 200
    assert 'data-publication-state="ready"' in ready.text
    assert 'data-publish-form' in ready.text

    locator = str(receipt["immutable_storage_locator"])
    source.blobs[locator] = b"changed after readiness screen"

    blocked = client.post(
        "/publish/document-release",
        data={"snapshot_id": receipt["snapshot_id"], "publish_confirmed": "yes"},
    )

    assert blocked.status_code == 400
    assert 'data-error-code="g2_source_checksum_mismatch"' in blocked.text
    assert "Het opgeslagen bronbestand wijkt af" in blocked.text
    assert console.snapshot_is_published(receipt["snapshot_id"]) is False


def test_superseded_review_passage_is_terminal_for_source_closure() -> None:
    retired = {
        "object_id": "retired-context",
        "object_type": "explanation",
        "proposed_object_type": "explanation",
        "metadata": {
            "passage_register": {
                "status": "used_as_context",
                "source": "review",
            }
        },
        "governance": {
            "validation_status": "superseded",
            "publication_status": "unpublished",
            "superseded_by": "merged-object",
        },
    }

    disposition = definitive_review_disposition(retired)
    closure = source_passage_closure([retired])

    assert disposition["state"] == "final"
    assert disposition["final"] is True
    assert disposition["outcome"] == "superseded"
    assert closure["source_passage_review_complete"] is True
    assert closure["unresolved_source_passage_ids"] == []


def test_dashboard_publication_follows_active_releases_and_current_readiness(
    tmp_path, monkeypatch, production_app, production_console,
):
    from urllib.parse import urlencode

    from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError
    from tests.test_live_v1_working_v2_v1 import _complete_review as complete_successor

    console, accounts, receipt, _ = _console_with_document(tmp_path, production_console=production_console)
    snapshot = receipt["snapshot_id"]
    publisher_id = accounts["publisher"]["account_id"]
    store = console.canonical_publication_store
    watcher = _client(console, production_app=production_app)
    publisher = _client(console, production_app=production_app)
    assert watcher.get("/publicaties").status_code == 401
    _login(watcher, "reviewer.bert")
    _login(publisher, "publisher.carla")

    def get(client):
        return client.get("/mijn-werk/status").json()

    def task(snapshot_id):
        return "/publish?" + urlencode({"document": snapshot_id})

    def publish(snapshot_id):
        return publisher.post("/publish/document-release", data={"snapshot_id": snapshot_id, "publish_confirmed": "yes"},
                              follow_redirects=False)

    assert get(watcher)["published"] == 0
    assert "Er zijn geen actieve publicaties." in watcher.get("/publicaties").text
    assert task(snapshot) not in get(publisher)["actions_html"]
    assert publish(snapshot).status_code == 400
    assert get(watcher)["published"] == 0

    _complete_review(console, accounts, receipt)
    assert task(snapshot) in get(publisher)["actions_html"]
    assert task(snapshot) not in get(watcher)["actions_html"]
    assert 'data-publish-form' in publisher.get(task(snapshot)).text
    assert watcher.get(task(snapshot)).status_code == 403
    assert publisher.post("/publish/document-release", data={"snapshot_id": snapshot}).status_code == 400

    def refuse_write(**_payload):
        raise CanonicalPublicationStoreError("test_registry_write_failed")

    with monkeypatch.context() as patch:
        patch.setattr(store, "persist_published_release", refuse_write)
        assert publish(snapshot).status_code >= 400
        assert get(watcher)["published"] == 0
        assert task(snapshot) in get(publisher)["actions_html"]

    assert publish(snapshot).status_code == 303
    v1 = store.release_for_snapshot(snapshot)
    assert get(watcher)["published"] == len(v1["objects"]) > 0
    assert task(snapshot) not in get(publisher)["actions_html"]
    assert 'data-my-work-metric="published"' in watcher.get("/").text
    active = watcher.get("/publicaties")
    assert active.status_code == 200 and "Continentie fixture" in active.text
    assert task(snapshot) not in active.text
    assert task(snapshot) in publisher.get("/publicaties").text

    successor = console.create_review_successor(
        actor_id=accounts["researcher"]["account_id"], snapshot_id=snapshot,
        command_id="dashboard-successor", reason="Nieuwe beoordeling",
        expected_revision=console.objects_revision(snapshot),
        policy={"contract": "explicit-review-v1", "revision": 1,
                "primary": accounts["reviewer"]["account_id"], "assignments": []},
    )["snapshot_id"]
    assert get(watcher)["published"] == len(v1["objects"])
    assert task(successor) not in get(publisher)["actions_html"]
    complete_successor(console, reviewer_id=accounts["reviewer"]["account_id"], snapshot_id=successor)
    assert task(successor) in get(publisher)["actions_html"]

    def refuse_read(*_args, **_kwargs):
        raise CanonicalPublicationStoreError("test_registry_unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(store, "active_publication_catalog", refuse_read)
        assert get(watcher)["published"] is None
        assert watcher.get("/publicaties").status_code == 503
    with monkeypatch.context() as patch:
        patch.setattr(console, "_canonical_list_release_rows", refuse_read)
        assert task(successor) not in get(publisher)["actions_html"]
        assert 'data-my-work-retry="publication"' in get(publisher)["actions_html"]

    assert publish(successor).status_code == 303
    v2 = store.release_for_snapshot(successor)
    assert get(watcher)["published"] == len(v2["objects"])
    assert [row["release_id"] for row in store.active_publication_catalog()] == [v2["release_id"]]
    active = publisher.get("/publicaties").text
    assert task(successor) in active and task(snapshot) not in active
    assert task(successor) not in get(publisher)["actions_html"]

    console.withdraw_document(actor_id=publisher_id, snapshot_id=successor, expected_release_id=v2["release_id"],
                              reason="Testintrekking")
    assert get(watcher)["published"] == 0
    assert "Er zijn geen actieve publicaties." in watcher.get("/publicaties").text
