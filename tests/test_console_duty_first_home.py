"""Dashboard landing and shared navigation.

# release-control-evidence: toegang
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations
from tests.semantic_fixture_support import bind_fixture_selections

import re
from html.parser import HTMLParser
from pathlib import Path
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from src.operations_console_v1 import OperationsConsole


pytestmark = [
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


ROOT = Path(__file__).resolve().parents[1]
APP_SOURCE = ROOT / "src/operations_console_app.py"
CSS_SOURCE = ROOT / "assets/brand/console.css"
FORBIDDEN_LIVE_LABELS = (
    "Documentenhiërarchie",
    "Documentenhierarchie",
    "Familieboom",
)
TEST_PASSWORD = token_urlsafe(24)


def _console(tmp_path: Path, *, production_console) -> OperationsConsole:
    return production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )


def _accounts(console: OperationsConsole) -> dict[str, dict]:
    researcher = console.create_account(
        username="researcher.anne",
        password=TEST_PASSWORD,
        roles=("researcher", "reviewer"),
        display_name="Anne Onderzoeker",
    )
    reviewer = console.create_account(
        username="reviewer.bert",
        password=TEST_PASSWORD,
        roles=("reviewer",),
        display_name="Bert Reviewer",
    )
    return {"researcher": researcher, "reviewer": reviewer}


def _fresh_client(console: OperationsConsole, *, production_app) -> TestClient:
    return TestClient(production_app(console))


def _client(console: OperationsConsole, username: str='researcher.anne', *, production_app) -> TestClient:
    client = _fresh_client(console, production_app=production_app)
    client.post("/login", data={"username": username, "password": TEST_PASSWORD})
    return client


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _visible_text(html: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(html)
    return " ".join(parser.parts)


def _h1s(html: str) -> list[str]:
    return [
        re.sub(r"<[^>]+>", "", block).strip()
        for block in re.findall(r"<h1[^>]*>.*?</h1>", html, flags=re.I | re.S)
    ]


def _nav_html(html: str) -> str:
    match = re.search(r'<nav class="rooms"[^>]*>(.*?)</nav>', html, flags=re.S)
    assert match, "page must render room nav"
    return match.group(1)


def _nav_links(html: str) -> list[tuple[str, str, str]]:
    nav = _nav_html(html)
    found: list[tuple[str, str, str]] = []
    for match in re.finditer(r'<a\s+([^>]+)>(.*?)</a>', nav, flags=re.S):
        attrs = match.group(1)
        href_m = re.search(r'href="([^"]*)"', attrs)
        if not href_m:
            continue
        href = href_m.group(1)
        current = "page" if "aria-current" in attrs else ""
        label = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        found.append((href, label, current))
    return found


def _nav_hrefs(html: str) -> list[str]:
    return [href for href, _label, _current in _nav_links(html)]


def _nav_entry(html: str, href: str) -> tuple[str, str]:
    for link_href, label, current in _nav_links(html):
        if link_href == href:
            return label, current
    raise AssertionError(f"nav must include {href}")


def _media_560(css: str) -> str:
    match = re.search(r"@media\s*\(max-width:\s*560px\)\s*\{", css)
    assert match, "console.css must keep a 560px mobile breakpoint"
    start = match.end()
    depth = 1
    i = start
    while i < len(css) and depth:
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
        i += 1
    return css[start : i - 1]


def _rule(css: str, selector: str) -> str:
    match = re.search(rf"{re.escape(selector)}\s*\{{([^}}]+)\}}", css)
    assert match, f"CSS must define {selector}"
    return match.group(1)


@pytest.mark.parametrize("roles", [
    ("researcher",),
    ("reviewer",),
    ("publisher",),
    ("researcher", "reviewer"),
    ("publisher", "researcher"),
    ("publisher", "reviewer"),
    ("reviewer", "publisher", "researcher"),
])
def test_authenticated_start_opens_my_work(tmp_path, roles, production_app, production_console):
    console = _console(tmp_path, production_console=production_console)
    console.create_account(username="start.user", password=TEST_PASSWORD, roles=roles)
    client = _fresh_client(console, production_app=production_app)
    login = client.post("/login", data={"username": "start.user", "password": TEST_PASSWORD})
    assert login.status_code == 200 and login.url.path == "/"
    assert login.headers["cache-control"] == "no-store"
    assert _h1s(login.text) == ["Mijn werk"]
    assert re.search(r'data-my-work-count[^>]*>0<', login.text)
    assert "Er zijn geen taken die jouw aandacht vragen." in login.text
    assert (
        login.text.index('<h1 id="my-work-title"')
        < login.text.index('aria-label="Overzichten"')
        < login.text.index('data-my-work-actions')
    )
    assert _nav_entry(login.text, "/") == ("Mijn werk", "page")
    assert 'class="brand metis-brand" href="/" aria-current' not in login.text
    assert 'class="my-work-document-card" href="/tree"' in login.text
    assert _h1s(client.get("/tree").text) == ["Documenten"]


def test_catalog_count_groups_versions_and_refreshes_for_both_roles(tmp_path, production_app, production_console):
    from tests.test_test_document_deletion_postgres import receive

    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    client = _client(console, production_app=production_app)
    reviewer = _client(console, "reviewer.bert", production_app=production_app)
    assert client.get("/mijn-werk/status").json()["documents"] == 0
    assert reviewer.get("/mijn-werk/status").json()["documents"] == 0

    first = receive(console, accounts, version="1.0", title="Eerste bron")
    receive(console, accounts, prior=first, version="2.0", title="Eerste bron")
    assert re.search(r'data-my-work-count[^>]*>1<', reviewer.get("/").text)
    assert client.get("/mijn-werk/status").json()["documents"] == 1

    other_reviewer = console.create_account(username="reviewer.other", password=TEST_PASSWORD, roles=("reviewer",))
    second = receive(console, {**accounts, "reviewer": other_reviewer}, title="Andere bron")
    for session in (client, reviewer):
        assert session.get("/mijn-werk/status").json()["documents"] == 2
        assert "Andere bron" in session.get("/tree").text
    denied = reviewer.get("/source-selection", params={"document": second})
    assert denied.status_code == 400
    assert 'data-error-code="reviewer_not_named_on_snapshot"' in denied.text
    assert client.get("/source-selection", params={"document": second}).status_code == 200


def test_refresh_reports_read_failure_and_denies_an_ended_session(tmp_path, monkeypatch, production_app, production_console):
    from src.operations_console_v1 import ConsoleError

    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    client = _client(console, production_app=production_app)
    other_browser = _fresh_client(console, production_app=production_app)
    assert other_browser.get("/mijn-werk/status").status_code == 401
    assert client.get("/mijn-werk/status").headers["cache-control"] == "no-store"

    def unavailable():
        raise ConsoleError("workflow_document_unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(console, "list_document_cards", unavailable)
        assert "Tijdelijk niet beschikbaar" in client.get("/").text
        failed = client.get("/mijn-werk/status")
        assert failed.status_code == 503 and failed.json()["documents"] is None
    assert client.get("/mijn-werk/status").json()["documents"] == 0
    console.logout(client.cookies.get("console_session"))
    expired = client.get("/mijn-werk/status", follow_redirects=False)
    assert expired.status_code == 401 and "documents" not in expired.json()


def test_tree_documenten_unchanged_v232(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    client = _client(console, production_app=production_app)
    tree = client.get("/tree").text
    headings = _h1s(tree)
    assert headings, "/tree must render an h1"
    assert headings[0] == "Documenten"
    tree_label, tree_current = _nav_entry(tree, "/tree")
    assert tree_label == "Documenten" or tree_label.startswith("Documenten")
    assert tree_current == "page"
    assert _nav_hrefs(tree)[0] == "/"
    assert _nav_entry(tree, "/")[0] == "Mijn werk"
    assert _nav_entry(tree, "/")[1] != "page"
    assert re.search(r'<a class="brand metis-brand" href="/"', tree)
    for label in FORBIDDEN_LIVE_LABELS:
        assert label not in tree
    title = re.search(r"<title[^>]*>(.*?)</title>", tree, flags=re.I | re.S)
    assert title and "Documenten" in re.sub(r"<[^>]+>", "", title.group(1))


def test_mobile_nav_does_not_clip_publiceren_to_pub(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    html = _client(console, production_app=production_app).get("/tree").text
    nav = _nav_html(html)
    publish_label, _current = _nav_entry(html, "/publish")
    assert "Publicatie" in publish_label
    assert publish_label.strip() != "Pub"
    assert re.search(r">\s*Pub\s*<", nav) is None
    css = CSS_SOURCE.read_text(encoding="utf-8")
    source = APP_SOURCE.read_text(encoding="utf-8")
    assert '"Publicatie"' in source or ">Publicatie<" in source
    assert re.search(r'["\']Pub["\']', source) is None
    mobile = _media_560(css)
    rooms = _rule(mobile, ".rooms")
    rooms_a = _rule(mobile, ".rooms a")
    assert "flex-wrap: wrap" in rooms
    assert "nowrap" not in rooms
    assert "overflow: hidden" not in rooms
    assert "text-overflow" not in rooms
    assert "ellipsis" not in rooms
    assert "overflow: hidden" not in rooms_a
    assert "text-overflow" not in rooms_a
    assert "ellipsis" not in rooms_a


@pytest.mark.parametrize("mode", ["legacy", "compact"])
def test_dashboard_review_duty_handoff_and_rebuild(tmp_path, monkeypatch, mode, production_app, production_console):
    from urllib.parse import urlencode

    from src.vorming import human_annotation_v1 as annotation
    from tests.ko_review_fixture_support import affirmative_assessment
    from tests.test_human_annotation_build_postgres import saved_source
    from tests.test_human_annotation_review_postgres import approve, candidate, correction_request, execute_build

    monkeypatch.setenv("CONSOLE_REVIEW_CARD_READS", mode)
    console, actor, snapshot, original = saved_source(
        production_console, tmp_path, review_option="two_others", four_eyes=True,
        context_function="supported_by",
    )
    app = production_app(console)

    def signed_in(username):
        client = TestClient(app, base_url="https://testserver")
        assert client.post("/login", data={"username": username, "password": "human-build-secret"}).status_code == 200
        return client

    owner, primary, secondary = map(signed_in, ("builder", "reviewer", "reviewer2"))
    document_query = urlencode({"document": snapshot})
    assert f"/annotations?{document_query}" in owner.get("/mijn-werk/status").json()["actions_html"]
    execute_build(console, actor, snapshot)
    policy = console._envelope(snapshot)["review_policy"]
    primary_id, secondary_id = policy["primary"], policy["assignments"][0]["reviewer_id"]
    obj = candidate(console, snapshot)
    assert obj["object_id"]

    def dashboard(client, *, count, linked):
        payload = client.get("/mijn-werk/status").json()
        assert payload["review"] == count
        assert (f'/review?{document_query}' in payload["actions_html"]) is linked
        return payload["actions_html"]

    dashboard(primary, count=1, linked=True)
    dashboard(secondary, count=1, linked=False)
    assert dashboard(owner, count=0, linked=False) == ""
    first = primary.get(f"/review?{document_query}")
    assert first.status_code == 200 and snapshot in first.text

    approve(console, snapshot, obj["object_id"], primary_id)
    assert dashboard(primary, count=1, linked=False) == ""
    assert "Tweede beoordeling" in dashboard(secondary, count=1, linked=True)
    stale = primary.get(f"/review?{document_query}&task=contextual")
    assert stale.status_code == 200 and 'data-ko-assessment-form' not in stale.text

    console.approve_second_review(
        actor_id=secondary_id, snapshot_id=snapshot, object_id=obj["object_id"], assessment=affirmative_assessment(),
    )
    assert dashboard(secondary, count=0, linked=False) == ""

    correction = correction_request(console, snapshot, original)
    next(row for row in correction["selection"]["ranges"] if row["role"] == "evidence")["evidence_function"] = "explains"
    annotation.save(console, actor_id=actor, **correction)
    assert f"/annotations?{document_query}&amp;overview=true" in owner.get("/mijn-werk/status").json()["actions_html"]
    execute_build(console, actor, snapshot)
    dashboard(primary, count=1, linked=True)
    console.logout(primary.cookies["console_session"])
    signed_out = primary.get("/mijn-werk/status")
    assert signed_out.status_code == 401 and "actions_html" not in signed_out.json()


def test_dashboard_formation_links_only_visible_decision_tree(tmp_path, production_app, production_console):
    from src.vorming import human_annotation_v1 as annotation
    from tests.test_v225_beslisboom_path import _boom_freeze_bytes

    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    actor = accounts["researcher"]["account_id"]
    console.create_account(username="reviewer.outside", password=TEST_PASSWORD, roles=("reviewer",))
    snapshot = console.receive_source(
        actor_id=actor, filename="tree.json", data=_boom_freeze_bytes(), content_type="application/json",
        ingest_kind="new", title="Beslisboom persoonlijke taak", version="1", date="2026-11-10", live_url="",
        class_="beslisboom", family="test", named_reviewers=[accounts["reviewer"]["account_id"]],
    )["snapshot_id"]
    assigned = _client(console, "reviewer.bert", production_app=production_app)
    outsider = _client(console, "reviewer.outside", production_app=production_app)
    path = "/annotations?document=" + snapshot
    assert path in assigned.get("/mijn-werk/status").json()["actions_html"]
    assert assigned.get(path).status_code == 200
    assert outsider.get("/mijn-werk/status").json()["actions_html"] == ""
    assert outsider.get(path).status_code in {400, 403}
    annotation.prepare(console, actor_id=actor, snapshot_id=snapshot, expected_revision=console.objects_revision(snapshot))
    projected = assigned.get("/mijn-werk/status").json()["actions_html"]
    assert path in projected and ">Annoteren" in projected


@pytest.mark.parametrize(("expires_at", "expected"), [
    ("2000-01-01T00:00:00+00:00", ["Vorming hervatten"]),
    ("2999-01-01T00:00:00+00:00", []),
])
def test_dashboard_offers_recovery_for_an_expired_running_attempt(expires_at, expected):
    # A worker can die with its attempt still stored as running. Once the
    # attempt has expired, processing_status treats it as retryable, so the
    # dashboard must offer recovery instead of hiding it as work in progress.
    from src.vorming.source_selection_v1 import dashboard_formation_actions

    envelope = {"snapshot_id": "snap-1", "title": "Beslisboom", "version": "1", "class": "beslisboom",
                "received_source": True, "annotation_has_formed_work": False,
                "processing_attempts": [{"state": "running", "expires_at": expires_at}]}

    class Console:
        def source_selection_documents(self, *, actor_id):
            return [envelope]

        def processing_status(self, snapshot_id, *, actor_id):
            return {"retry_allowed": True, "resume_allowed": False, "formation_checked": True}

    actions = dashboard_formation_actions(Console(), {"account_id": "researcher"})
    assert [action["label"] for action in actions] == expected


def test_review_store_failure_keeps_the_rest_of_my_work(tmp_path, monkeypatch, production_app, production_console):
    # A transient PostgreSQL failure in the Review summary must not take down
    # the start page: Review becomes unknown and the other parts stay visible.
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    client = _client(console, production_app=production_app)

    def unavailable(*args, **kwargs):
        raise WorkflowDocumentStoreError("workflow_review_workboard_read_failed")

    monkeypatch.setattr(console, "review_workboard_summaries", unavailable, raising=False)
    home = client.get("/")
    assert home.status_code == 200
    assert re.search(r'<h3>Review</h3>.*?Niet geladen.*?Opnieuw proberen', home.text, re.S)
    assert home.text.count("Niet geladen") == 1
    status = client.get("/mijn-werk/status").json()
    assert status["review"] is None and status["documents"] == 0
    assert status["actions_html"].count("Niet geladen") == 1
    assert 'data-my-work-retry="review"' in status["actions_html"]
