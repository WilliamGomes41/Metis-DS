"""MET-420. Identity outages must not look like stale or invalid annotations.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

import subprocess
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.vorming import annotation_editor_source_routes as routes
from tests.test_annotation_sharing_postgres import action
from tests.test_annotation_sharing_postgres import guideline as guideline  # noqa: PLC0414 - pytest fixture
from tests.test_browser_deploy_check import browser_server


@pytest.fixture
def editor(guideline, production_app):
    console, scope, view = guideline
    sid = scope["snapshot_id"]
    source = {
        "document": sid,
        "extraction_hash": view["extraction_hash"],
        "normalization": view["normalization"],
    }
    share = action(console, scope)
    basis = routes.context.read(console, **scope)["basis"]
    draft = {"snapshot_id": sid, "basis": basis, "role": "scope", "revision": 0}
    requests = {
        ("GET", "/annotations/document-context"): {"params": {"document": sid}},
        ("GET", "/annotations/source-window"): {"params": {**source, "position": 0}},
        ("GET", "/annotations/source-search"): {"params": {**source, "query": "huid"}},
        ("GET", "/annotations/section-coverage"): {"params": source},
        ("GET", "/annotations/card-basis"): {
            "params": {"document": sid, "annotation": share["source"]["annotation_id"]}
        },
        ("GET", "/annotations/saved-cards"): {"params": {"document": sid}},
        ("POST", "/annotations/share"): {"json": share},
        ("POST", "/annotations/document-context"): {
            "json": {**draft, "command_id": str(uuid4()), "ranges": [], "absent": True}
        },
        ("POST", "/annotations/document-context/confirm"): {
            "json": {
                "snapshot_id": sid,
                "basis": basis,
                "revisions": {"population": 1, "scope": 1, "exception": 1},
            }
        },
        ("POST", "/annotations/document-context/search"): {"json": draft},
    }
    with TestClient(
        production_app(console),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
        follow_redirects=False,
    ) as client:
        login = client.post("/login", data={"username": "reader", "password": "fixture-only"})
        assert login.status_code == 303
        yield client, console, requests


def assert_errors(client, requests, code, expected):
    statuses = {}
    for (method, path), options in requests.items():
        response = client.request(method, path, **options)
        assert response.json() == {"error": code}, path
        assert "no-store" in response.headers["cache-control"]
        statuses[method, path] = response.status_code
    assert statuses == dict.fromkeys(requests, expected)


def test_source_routes_reject_identity_outage_before_work(editor, monkeypatch):
    client, console, requests = editor
    cookie = client.cookies["console_session"]
    with monkeypatch.context() as patch:
        patch.setattr(
            console, "session_account", Mock(side_effect=ConsoleError("workflow_identity_unavailable"))
        )
        for module, names in [
            (routes.editor_read, ("window", "search", "coverage_view", "basis", "cards")),
            (routes.context, ("read", "save", "confirm")),
            (routes.search, ("suggest",)),
            (routes.annotations, ("share",)),
        ]:
            for name in names:
                patch.setattr(module, name, Mock(side_effect=AssertionError(name)))
        assert_errors(client, requests, "workflow_identity_unavailable", 503)
    assert client.cookies["console_session"] == cookie
    key = ("GET", "/annotations/saved-cards")
    assert client.request(*key, **requests[key]).status_code == 200


def test_source_routes_recheck_session_and_access(editor, monkeypatch):
    client, console, requests = editor
    cookie = client.cookies["console_session"]
    actor = console.session_account(cookie)
    with monkeypatch.context() as patch:
        patch.setattr(console, "session_account", lambda token: dict(actor, _view_document="other"))
        assert_errors(client, requests, "reviewer_not_named_on_snapshot", 403)
    key = ("GET", "/annotations/saved-cards")
    assert client.request(*key, **requests[key]).status_code == 200
    console.workflow_identity_store.update_roles(actor["account_id"], ["publisher"])
    assert_errors(client, requests, "researcher_role_required", 403)
    console.logout(cookie)
    assert_errors(client, requests, "not_authenticated", 401)


def test_source_routes_keep_specific_errors(editor, monkeypatch):
    client, _, requests = editor
    for module, name, key, cases in [
        (
            routes.editor_read,
            "window",
            ("GET", "/annotations/source-window"),
            [
                ("unknown_snapshot", 404),
                ("annotation_source_block_missing", 404),
                ("annotation_representation_stale", 409),
                ("other", 409),
            ],
        ),
        (routes.editor_read, "basis", ("GET", "/annotations/card-basis"), [("annotation_not_found", 404)]),
        (
            routes.annotations,
            "share",
            ("POST", "/annotations/share"),
            [
                ("unknown_snapshot", 404),
                ("annotation_write_conflict", 409),
                ("annotation_objects_stale", 409),
                ("annotation_command_invalid", 422),
                ("other", 422),
            ],
        ),
        (
            routes.context,
            "save",
            ("POST", "/annotations/document-context"),
            [
                ("unknown_snapshot", 404),
                ("annotation_anchor_invalid", 422),
                ("annotation_write_conflict", 409),
                ("other", 503),
            ],
        ),
    ]:
        for code, status in cases:
            monkeypatch.setattr(module, name, Mock(side_effect=ConsoleError(code)))
            assert_errors(client, {key: requests[key]}, code, status)


@pytest.mark.browser(requires="both")
def test_editor_retries_read_and_share_after_identity_outage(tmp_path):
    for root, env in browser_server(tmp_path, "tests.browser_annotation_identity_fixture:app"):
        subprocess.run(
            [
                env.get("METIS_BROWSER_NODE", "node"),
                "tests/browser_annotation_sharing_check.cjs",
                "--identity-outage",
            ],
            cwd=root,
            env=env,
            check=True,
            timeout=90,
        )
