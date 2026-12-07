"""Acceptance tests for Protocol v2.15 implementation on the existing kernel.

Ingest source date/version, heading proposal, review-list snippets, and
type-routed review lanes. Tests are the specification. PROTOCOL.md and
docs/PROTOCOL_V2_* are not edited here.
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

import json
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.retrieval.answerability_gate_v1 import evaluate_answerability
from src.review.four_eyes_v1 import content_requires_four_eyes, requires_four_eyes
from src.integrity_kernel import compute_canonical_object_hash
from src.object_taxonomy_v1 import is_advice_weight, published_object_type
from src.object_taxonomy_v1 import looks_like_structural_heading
from src.operations_console_v1 import (
    ConsoleError,
    OperationsConsole,
    review_lane,
    safe_path_under,
    safe_store_filename,
)


ROOT = Path(__file__).resolve().parents[1]
HTML_FIXTURE = ROOT / "data/fixtures/source2_html_factory_fixture.html"

# Locked hashes of the already-extracted Continentie factory fixture (main).
# New heading-proposal MUST NOT rewrite these objects.
# Semantic formation (Protocol 4.3.0) through the fixture model; earlier values
# recorded the removed deterministic splitter.
CONTINENTIE_FIXTURE_HASHES = {
    "Continentie fixture": "3c6526153d9d39bcd7a4257a37c19fde62c7203b11b4599f5a88d448e69646d2",
    "Voorbeeldrichtlijn bron 2": "65cf45e3597b4cf8191d3345a62f357a4ce90697ca4e1144d10910c4fef68e3e",
    "Samenvatting": "a0a8fd2cd625daed323330a5734b972eb9d1d011b2995cfae20d08a83c92a2ac",
    "Aanbevelingen": "9d73375991fc68d1f1a87d17f8f4fd21508997dd96ef03db6098750fe59ee1f6",
    "Bespreek het onderwerp met de zorgvrager.": "a059274c7163c9fbf8c42660067b2c3bff27f8fe25f9fd45cff12677e3c5def9",
    "Gebruik gedurende minimaal drie dagen een dagboek.": "8de8b6b47d1a034b950f2a816a28b266c9c2e1dbd4bceb094e274a3c3db83e9b",
    "Doorverwijzen": "b9502d0bf3f8a5111b09bc3707f34b596b4e8277ac4b90307f77e7eac5683a85",
    "Verwijs bij een alarmsignaal naar de bevoegde behandelaar.": "eebbd9ff23b72d6cc300d1a0ff560b3485aabd1223aeedfae1037ce5fce65579",
}

TYPE_NAMES = {
    "unclassified",
    "heading",
    "definition",
    "explanation",
    "condition",
    "exception",
    "recommendation",
    "document",
}


def _console(tmp_path: Path, *, production_console) -> OperationsConsole:
    return production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )


def _accounts(console: OperationsConsole) -> dict[str, dict]:
    researcher = console.create_account(
        username="researcher.anne",
        password="anne-secret",
        roles=("researcher", "reviewer"),
        display_name="Anne Onderzoeker",
    )
    reviewer = console.create_account(
        username="reviewer.bert",
        password="bert-secret",
        roles=("reviewer",),
        display_name="Bert Reviewer",
    )
    publisher = console.create_account(
        username="publisher.carla",
        password="carla-secret",
        roles=("publisher",),
        display_name="Carla Publisher",
    )
    return {"researcher": researcher, "reviewer": reviewer, "publisher": publisher}


def _ingest(
    console: OperationsConsole,
    accounts: dict,
    *,
    data: bytes | None = None,
    filename: str = "continentie.html",
    **kwargs,
) -> dict:
    defaults = dict(
        actor_id=accounts["researcher"]["account_id"],
        filename=filename,
        data=data if data is not None else HTML_FIXTURE.read_bytes(),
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
    defaults.update(kwargs)
    return console.ingest(**defaults)


def _toc_html() -> bytes:
    return (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Richtlijn Continentie</h1>"
        "<nav><h2>Inhoudsopgave</h2>"
        "<ul>"
        "<li>1. Inleiding</li>"
        "<li>2. Diagnostiek</li>"
        "<li>3. Aanbevelingen</li>"
        "</ul></nav>"
        "<p>Continentie is een klinisch onderwerp in de ouderenzorg.</p>"
        "<p>Dit is gewone toelichtende tekst zonder kopmarkering.</p>"
        "</body></html>"
    ).encode("utf-8")


def _client(console: OperationsConsole, username: str='reviewer.bert', *, production_app) -> TestClient:
    client = TestClient(production_app(console))
    password = "bert-secret" if username == "reviewer.bert" else "anne-secret"
    client.post("/login", data={"username": username, "password": password})
    return client


def _non_document(objects: list[dict]) -> list[dict]:
    return [obj for obj in objects if obj.get("object_type") != "document"]


def _text_of(obj: dict) -> str:
    return ((obj.get("content") or {}).get("clean_text") or "").strip()


def _index_link_titles(html: str) -> list[str]:
    titles = []
    for match in re.finditer(
        r'<a[^>]*href="/(?:review|source-selection)\?document=[^"]+(?:&|&amp;)object=[^"]+"[^>]*>\s*(.*?)\s*</a>',
        html,
        flags=re.S,
    ):
        titles.append(re.sub(r"<[^>]+>", "", match.group(1)).strip())
    return titles


def _record(
    *,
    object_id: str,
    object_type: str,
    text: str,
    confirmed: str | None = None,
    proposed: str | None = None,
) -> dict:
    md = {
        "object_id": object_id,
        "object_version": "1.0",
        "document_id": "doc-1",
        "object_type": object_type,
        "proposed_object_type": proposed,
        "confirmed_object_type": confirmed,
        "source_class": "richtlijn",
        "source_locator": {"locator_type": "web_line_range", "locator_value": "lines:4-4;p:1"},
        "content_hash": "a" * 64,
        "topic": ["continentie", "class:richtlijn"],
        "published_at": "2026-08-28T00:00:00Z",
        "release_id": "proj-1",
        "release_version": "1",
        "source_title": "Fixture",
        "source_version": "1.0",
    }
    return {
        "metadata": md,
        "retrieval_id": f"{object_id}@1.0",
        "retrieval_text": text,
        "structured_logic": None,
        "projection_hash": "b" * 64,
    }


def _eval(query: str, records: list[dict]) -> dict:
    raw = {
        "behavior": "retrieve",
        "results": [
            {
                "object_id": row["metadata"]["object_id"],
                "object_version": row["metadata"]["object_version"],
            }
            for row in records
        ],
    }
    by_id = {row["metadata"]["object_id"]: row for row in records}
    return evaluate_answerability(query, raw, by_id)


# ---------------------------------------------------------------------------
# 1. Ingest page 1 — source date
# ---------------------------------------------------------------------------


def test_empty_source_date_is_rejected(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    with pytest.raises(ConsoleError, match="source_date_required"):
        _ingest(console, accounts, date="")
    with pytest.raises(ConsoleError, match="source_date_required"):
        _ingest(console, accounts, date="   ")


def test_source_date_does_not_default_to_today(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    today = date.today().isoformat()
    with pytest.raises(ConsoleError, match="source_date_required"):
        _ingest(console, accounts, date="")
    receipt = _ingest(console, accounts, date="2025-04-01")
    assert receipt["date"] == "2025-04-01"
    assert receipt["date"] != today
    assert receipt.get("acquired_at")
    dumped = json.dumps(receipt)
    if today != "2025-04-01":
        assert f'"date": "{today}"' not in dumped
    client = _client(console, "researcher.anne", production_app=production_app)
    html = client.get("/ingest").text
    date_tags = [
        tag
        for tag in re.findall(r"<input\b[^>]*>", html, flags=re.I)
        if re.search(r'name=["\']date["\']', tag, flags=re.I)
    ]
    assert date_tags
    for tag in date_tags:
        assert not re.search(r'value=["\'][^"\']+', tag)
        assert today not in tag


def test_source_date_stored_iso_not_dd_mm_yyyy(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, date="01-02-2026")
    assert receipt["date"] == "2026-02-01"
    assert "01-02-2026" not in json.dumps(receipt)
    for obj in console.snapshot_objects(receipt["snapshot_id"]):
        pub = (obj.get("source") or {}).get("publication_date")
        if pub:
            assert pub == "2026-02-01"
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub)
    iso = _ingest(console, accounts, title="ISO datum", date="2026-03-15")
    assert iso["date"] == "2026-03-15"
    assert "valid_from" not in iso
    assert "valid_until" not in iso
    for obj in console.snapshot_objects(iso["snapshot_id"]):
        assert obj.get("object_version") != "2026-03-15"
        assert "valid_from" not in obj
        assert "valid_until" not in (obj.get("source") or {})


def test_ingest_form_is_calendar_picker_nl_display(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    html = _client(console, "researcher.anne", production_app=production_app).get("/ingest").text
    assert 'lang="nl"' in html
    date_tags = [
        tag
        for tag in re.findall(r"<input\b[^>]*>", html, flags=re.I)
        if re.search(r'name=["\']date["\']', tag, flags=re.I)
    ]
    assert date_tags
    assert any(re.search(r'type=["\']date["\']', tag, flags=re.I) for tag in date_tags)
    lower = html.lower()
    assert "colofon" in lower or "publicatiedatum" in lower
    assert "dd-mm-yyyy" in lower or "dd-mm-jjjj" in lower
    assert "envelope" not in lower


# ---------------------------------------------------------------------------
# 2. Ingest page 1 — source version
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["1", "1.0", "2.13", "1.2.3"])
def test_source_version_accepts_dotted_integers(tmp_path: Path, version: str, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, title=f"Versie {version}", version=version)
    assert receipt["version"] == version
    assert receipt.get("object_version") != version
    for obj in console.snapshot_objects(receipt["snapshot_id"]):
        assert (obj.get("source") or {}).get("version") == version
        assert obj.get("object_version") == "1.0"
        if version != "1.0":
            assert obj.get("object_version") != version


@pytest.mark.parametrize("version", ["", "v1", "2024", "1.", ".1", "1,2", "1-beta", "1-rc", " 1.0 ", "2.13 "])
def test_source_version_rejects_invalid(tmp_path: Path, version: str, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    with pytest.raises(ConsoleError, match="source_version_required|invalid_source_version"):
        _ingest(console, accounts, version=version)


def test_ingest_form_version_is_not_free_text(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    _accounts(console)
    html = _client(console, "researcher.anne", production_app=production_app).get("/ingest").text
    version_tags = [
        tag
        for tag in re.findall(r"<input\b[^>]*>", html, flags=re.I)
        if re.search(r'name=["\']version["\']', tag, flags=re.I)
    ]
    assert version_tags
    assert any(re.search(r'pattern=', tag, flags=re.I) for tag in version_tags)


def test_source_date_and_version_are_freeze_metadata_not_publish(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, version="2.13", date="2025-04-01")
    assert receipt["state"] == "captured_not_published"
    published = console.publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert published["g2"] == "BLOCKED"
    assert published["status"] == "BLOCKED"


# ---------------------------------------------------------------------------
# 3. Extract MUST propose heading; ordinary text not auto-recommendation
# ---------------------------------------------------------------------------


def test_new_extract_proposes_heading_for_real_headings_and_toc(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    by_text = {_text_of(obj): obj for obj in objects}
    assert "1. Inleiding" in by_text
    assert by_text["1. Inleiding"]["object_type"] == "heading"
    assert by_text["1. Inleiding"].get("proposed_object_type") == "heading"
    assert by_text["1. Inleiding"].get("confirmed_object_type") in {None, ""}
    assert "2. Diagnostiek" in by_text
    assert by_text["2. Diagnostiek"]["object_type"] == "heading"
    assert "Richtlijn Continentie" in by_text
    assert by_text["Richtlijn Continentie"]["object_type"] == "heading"
    assert "Inhoudsopgave" in by_text
    assert by_text["Inhoudsopgave"]["object_type"] == "heading"


def test_numbered_clinical_prose_is_not_a_heading(tmp_path: Path, *, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Richtlijn Continentie</h1>"
        "<p>1. Bespreek incontinentie met de patiënt.</p>"
        "<p>1. Bespreek incontinentie met de patiënt</p>"
        "<li>1. Inleiding</li>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=html_src, filename="list.html", title="Lijstproza")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    by_text = {_text_of(obj): obj for obj in objects}
    assert looks_like_structural_heading("1. Bespreek incontinentie met de patiënt.") is False
    assert looks_like_structural_heading("1. Bespreek incontinentie met de patiënt") is False
    assert looks_like_structural_heading("1. Inleiding") is True
    prose = [obj for obj in objects if "Bespreek incontinentie" in _text_of(obj)]
    assert prose
    assert all(obj["object_type"] != "heading" for obj in prose)
    assert by_text["1. Inleiding"]["object_type"] == "heading"


def test_ordinary_text_is_not_auto_promoted_to_recommendation(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    ordinary = next(obj for obj in objects if "gewone toelichtende tekst" in _text_of(obj))
    assert ordinary["object_type"] == "unclassified"
    assert ordinary.get("confirmed_object_type") in {None, ""}
    assert ordinary["object_type"] != "recommendation"
    clinical = next(obj for obj in objects if "klinisch onderwerp" in _text_of(obj))
    assert clinical["object_type"] != "recommendation"
    assert clinical.get("confirmed_object_type") in {None, ""}


def test_existing_continentie_fixture_hashes_unchanged(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    objects = console.snapshot_objects(receipt["snapshot_id"])
    found = {_text_of(obj): compute_canonical_object_hash(obj) for obj in objects}
    assert found == CONTINENTIE_FIXTURE_HASHES
    # Independent re-ingest of the same source reproduces every object exactly.
    again = production_console(processing_binder=bind_fixture_selections, root=tmp_path / "again", isolated=True,
                               source_store=tmp_path / "again" / "sources", runtime=tmp_path / "again" / "runtime")
    repeated = again.snapshot_objects(_ingest(again, _accounts(again))["snapshot_id"])
    assert {_text_of(obj): compute_canonical_object_hash(obj) for obj in repeated} == found
    paragraphs = [obj for obj in objects if obj["object_type"] == "unclassified"]
    assert any(_text_of(obj).startswith("Bespreek") for obj in paragraphs)
    assert all(obj["object_type"] != "recommendation" for obj in _non_document(objects))


# ---------------------------------------------------------------------------
# 4. Review list title is a source snippet, not the type name
# ---------------------------------------------------------------------------


def test_review_list_title_is_source_snippet_not_unclassified(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    bind_fixture_selections(console)
    receipt = _ingest(console, accounts)
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    client = _client(console, production_app=production_app)
    pages = [
        client.get(f"/review?document={receipt['snapshot_id']}&task={task}").text
        for task in ("inventory", "contextual", "repair")
    ]
    html = "".join(pages)
    titles = _index_link_titles(html)
    assert titles
    for title in titles:
        assert title.lower() not in TYPE_NAMES
        assert title != "unclassified"
        assert title != "Nog niet geclassificeerd"
    for obj in objects:
        snippet = _text_of(obj)
        if obj["object_type"] == "heading":
            detail = client.get("/review", params={"document": receipt["snapshot_id"], "object": obj["object_id"]})
            assert detail.status_code == 200 and snippet[:40] in detail.text
            assert 'task=structure' not in detail.text
        elif f"object={obj['object_id']}" in html.replace("&amp;", "&"):
            # Review lists only open work for this reviewer; every listed passage is titled by its source text.
            assert any(snippet[:40] in title or title[:40] in snippet for title in titles)
    unclassified = [obj for obj in objects if obj["object_type"] == "unclassified"]
    assert unclassified
    unclassified_titles = [
        title
        for title in titles
        if any(_text_of(obj)[:40] in title for obj in unclassified)
    ]
    assert unclassified_titles
    # Read-only inventory and Review may show the same source evidence.
    # A single rendered list must still distinguish its current proposals.
    for page in pages:
        page_titles = [title for title in _index_link_titles(page)
                       if any(_text_of(obj)[:40] in title for obj in unclassified)]
        assert len(set(page_titles)) == len(page_titles)


def test_four_thousand_identical_unclassified_titles_is_a_fail(tmp_path: Path, *, production_app, production_console) -> None:
    paragraphs = "".join(f"<p>Passage nummer {index} over continentie in de praktijk.</p>" for index in range(1, 13))
    html_src = f"<!doctype html><html lang=\"nl\"><body><h1>Richtlijn</h1>{paragraphs}</body></html>".encode(
        "utf-8"
    )
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    # The model proposes each passage as explanation, never as unclassified knowledge.
    bind_fixture_selections(console, [(f"Passage nummer {index} over continentie in de praktijk.", "explanation")
                                      for index in range(1, 13)])
    receipt = _ingest(console, accounts, data=html_src, filename="many.html", title="Veel passages")
    html = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&task=repair"
    ).text
    titles = _index_link_titles(html)
    assert "unclassified" not in {title.lower() for title in titles}
    duty_titles = _index_link_titles(html.split('class="review-blocked-audit"', 1)[0])
    passage_titles = [title for title in duty_titles if "Passage nummer" in title]
    # Protocol v2.19: leftover unclassified is not equal one-by-one duty cards.
    assert passage_titles == []
    visible = re.sub(r"\s+", " ", html)
    # The heading stays in the same not-yet-assessed coverage count as the 12 passages.
    management = _client(console, production_app=production_app).get(f"/inzicht/document?document={receipt['snapshot_id']}").text
    assert "Bewijs en downloads" in management
    assert "Diagnostiek (JSON)" in management
    assert "unclassified" not in visible.casefold()


# ---------------------------------------------------------------------------
# 5. Two-speed review from type, no researcher speed toggle
# ---------------------------------------------------------------------------


def test_review_lanes_from_type_without_speed_toggle(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    client = _client(console, production_app=production_app)
    dashboard = client.get(f"/review?document={receipt['snapshot_id']}").text
    headings = client.get(f"/review?document={receipt['snapshot_id']}&task=inventory").text
    individual = client.get(f"/review?document={receipt['snapshot_id']}&task=contextual").text
    lower = (dashboard + headings + individual).lower()
    assert 'data-workboard-document=' in dashboard
    assert "review-task-dashboard" not in dashboard
    assert "review-passage-inventory" in headings
    assert "data-content-review-workplace" in individual
    assert 'class="review-normal-risk"' in individual  # Batch is a presentation within this same task.
    assert "/review/headings/batch-confirm" not in headings
    assert "task=structure" not in headings
    for forbidden in (
        "zwaar/licht",
        "snel/langzaam",
        "snel-langzaam",
        "speed-toggle",
        'name="review_speed"',
        'id="review_speed"',
        "review-speed",
    ):
        assert forbidden not in lower
    assert "envelope" not in lower
    assert "Documenten" in dashboard
    assert "Documentenhiërarchie" not in dashboard


def test_fast_lane_batch_confirms_headings_as_structure(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    headings = [
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] == "heading"
    ]
    assert headings
    confirmed = console.batch_confirm_headings(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_ids=[obj["object_id"] for obj in headings],
    )
    assert confirmed
    refreshed = {
        obj["object_id"]: obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
    }
    for obj in headings:
        row = refreshed[obj["object_id"]]
        assert row["confirmed_object_type"] == "heading"
        assert row["object_type"] == "heading"
        assert (row.get("governance") or {}).get("validation_status") == "approved"


def _compact_review_form(page):
    from tests.test_source_context_review_ui_v1 import Forms
    forms = [form for form in Forms(page).forms if 'data-ko-assessment-form' in form['attrs']]
    assert len(forms) == 1
    return forms[0]


def test_slow_lane_stays_one_object_card(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    slow = next(
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] != "heading"
    )
    html = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&object={slow['object_id']}"
    ).text
    form = _compact_review_form(html)
    fields = {item.get('name') for item in form['inputs']}
    assert form['attrs']['action'] == '/review'
    assert {'applicable', 'complete', 'placed_correctly'} <= fields
    assert 'confirmed_object_type' not in fields
    assert next(item['value'] for item in form['inputs'] if item.get('name') == 'object_id') == slow['object_id']
    assert 'batch-confirm' not in html
    assert html.count('class="ko-question"') == 3


def test_batch_confirm_rejects_slow_lane_objects(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_toc_html(), filename="toc.html", title="TOC richtlijn")
    slow = next(
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] != "heading"
    )
    with pytest.raises(ConsoleError, match="fast_lane_heading_required"):
        console.batch_confirm_headings(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_ids=[slow["object_id"]],
        )


def test_human_can_reclassify_heading_that_is_advice_to_slow(tmp_path: Path, *, production_app, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Overweeg verwijzing naar de huisarts</h1>"
        "<p>Dit is gewone toelichtende tekst.</p>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=html_src, filename="advice.html", title="Advieskop")
    heading = next(
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] == "heading"
    )
    console.confirm_object_type(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=heading["object_id"],
        confirmed_object_type="recommendation",
    )
    refreshed = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == heading["object_id"]
    )
    assert refreshed["confirmed_object_type"] == "recommendation"
    assert refreshed.get("proposed_object_type") == "heading"
    assert review_lane(refreshed) == "slow"
    html = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&task=contextual"
    ).text
    assert heading["object_id"] not in html
    from src.review.knowledge_path_v1 import content_reviewable
    assert content_reviewable(refreshed) is False
    fast = re.search(r'class="review-lane-fast".*?</section>', html, flags=re.S)
    if fast:
        assert heading["object_id"] not in fast.group(0)
    with pytest.raises(ConsoleError, match="fast_lane_heading_required"):
        console.batch_confirm_headings(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_ids=[heading["object_id"]],
        )


# ---------------------------------------------------------------------------
# 6. Serving law unchanged
# ---------------------------------------------------------------------------


def test_heading_not_served_as_handelingsadvies() -> None:
    heading = _record(
        object_id="h1",
        object_type="heading",
        text="Aanbevelingen",
        confirmed="heading",
    )
    result = _eval("Wat adviseert deze richtlijn de zorgvrager?", [heading])
    assert result["answerability"] != "supported"
    assert result["behavior"] == "abstain"
    assert published_object_type(heading) == "heading"
    assert is_advice_weight("action_advice", "heading") is False


def test_unclassified_not_supported_only_confirmed_recommendation_may_be() -> None:
    unclassified = _record(
        object_id="u1",
        object_type="unclassified",
        text="Bespreek het onderwerp met de zorgvrager.",
        proposed="recommendation",
    )
    proposed_only = _record(
        object_id="p1",
        object_type="unclassified",
        text="Verwijs naar de huisarts.",
        proposed="recommendation",
    )
    confirmed_rec = _record(
        object_id="r1",
        object_type="recommendation",
        text="Bespreek het onderwerp met de zorgvrager. Geadviseerd wordt een gesprek.",
        confirmed="recommendation",
    )
    blocked = _eval("Wat adviseert deze richtlijn de zorgvrager?", [unclassified, proposed_only])
    assert blocked["answerability"] != "supported"
    assert blocked["results"] == []
    supported = _eval("Wat adviseert deze richtlijn de zorgvrager?", [confirmed_rec])
    assert supported["answerability"] == "supported"
    assert is_advice_weight("action_advice", "recommendation") is True
    assert is_advice_weight("action_advice", "unclassified") is False


# ---------------------------------------------------------------------------
# 7. Four-eyes unchanged; fast lane must not bypass
# ---------------------------------------------------------------------------


def test_four_eyes_advice_for_exception_and_high_risk(tmp_path: Path, *, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Voorbeeldrichtlijn</h1>"
        "<p>Continentie is een klinisch onderwerp in de ouderenzorg.</p>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    bind_fixture_selections(console)
    receipt = _ingest(console, accounts, data=html_src, filename="exc.html", title="Uitzondering")
    target = next(obj for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
                  if obj["object_type"] == "unclassified")
    from src.integrity_kernel import stamp_canonical_hashes
    rows = console._load_objects(receipt["snapshot_id"])
    for row in rows:
        if row["object_id"] == target["object_id"]:
            row.setdefault("risk", {})["risk_level"] = "high"
            row["risk"]["risk_fields"] = ["exception"]
            stamp_canonical_hashes(row)
    from tests.semantic_fixture_support import install_fixture_history
    install_fixture_history(console, receipt["snapshot_id"], rows)
    console.confirm_object_type(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=target["object_id"],
        confirmed_object_type="definition",
    )
    refreshed = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == target["object_id"]
    )
    assert content_requires_four_eyes({"confirmed_object_type": "exception"})
    assert not requires_four_eyes({"confirmed_object_type": "exception"})
    assert content_requires_four_eyes(refreshed, confirmed_type="definition")
    assert not requires_four_eyes(refreshed, confirmed_type="definition")
    console.review_object(
        actor_id=accounts["researcher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=target["object_id"],
        decision="approve",
        confirmed_object_type="definition",
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    considered = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert considered["publish_allowed"] is False
    assert considered["four_eyes_required"] is False
    assert considered["four_eyes_advice_count"] == 1
    assert "four_eyes_required" not in considered["blockers"]


def test_fast_lane_heading_accept_does_not_bypass_four_eyes(tmp_path: Path, *, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Uitzonderingen</h1>"
        "<p>Gewone toelichtende tekst.</p>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=html_src, filename="risk.html", title="Risicokop")
    heading = next(
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] == "heading"
    )
    rows = console._load_objects(receipt["snapshot_id"])
    for row in rows:
        if row["object_id"] == heading["object_id"]:
            row.setdefault("risk", {})["risk_level"] = "high"
            row["risk"]["risk_fields"] = ["exception"]
    console._save_objects(receipt["snapshot_id"], rows)
    console.batch_confirm_headings(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_ids=[heading["object_id"]],
    )
    refreshed = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == heading["object_id"]
    )
    assert refreshed["confirmed_object_type"] == "heading"
    assert content_requires_four_eyes(refreshed)
    assert not requires_four_eyes(refreshed)
    considered = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert considered["publish_allowed"] is False
    assert considered["publishable_object_count"] == 0
    assert considered["four_eyes_required"] is False
    assert considered["object_contracts"] == []
    assert considered["tuple_authorization"] is False


def test_reclassify_heading_as_exception_shows_four_eyes_advice(tmp_path: Path, *, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Tenzij samen met de cliënt hiervan wordt afgezien</h1>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=html_src, filename="reclass.html", title="Herclassificatie")
    heading = next(
        obj
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] == "heading"
    )
    console.batch_confirm_headings(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_ids=[heading["object_id"]],
    )
    before = next(obj for obj in console.snapshot_objects(receipt['snapshot_id'])
                  if obj['object_id'] == heading['object_id'])
    console.confirm_object_type(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=heading["object_id"],
        confirmed_object_type="exception",
    )
    refreshed = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == heading["object_id"]
    )
    assert refreshed["confirmed_object_type"] == "exception"
    assert content_requires_four_eyes(refreshed, confirmed_type="exception")
    assert not requires_four_eyes(refreshed, confirmed_type="exception")
    assert refreshed['object_version'] != before['object_version']
    assert refreshed['governance']['validation_status'] == 'needs_review'
    assert refreshed['governance']['publication_status'] == 'unpublished'
    assert refreshed['governance']['validated_by'] is None
    assert refreshed['governance']['review_snapshot_hash'] is None
    assert not any(row.get('valid') for row in console.object_review_bindings(receipt['snapshot_id'])
                   if row['object_id'] == heading['object_id'])
    history = console._load_objects(receipt['snapshot_id'])
    assert next(row for row in history if (row['object_id'], row['object_version']) ==
                (before['object_id'], before['object_version'])) == before


# ---------------------------------------------------------------------------
# Store path confinement — freeze metadata cannot escape the store
# ---------------------------------------------------------------------------


def _files_under(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


@pytest.mark.parametrize(
    "filename",
    [
        "../escape.html",
        "..\\escape.html",
        "foo/../../etc/passwd",
        "..",
        ".",
        "../..",
        "continentie/../escape.html",
    ],
)
def test_ingest_filename_cannot_escape_source_store(tmp_path: Path, filename: str, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    store = (tmp_path / "sources" / "private").resolve()
    with pytest.raises(ConsoleError, match="invalid_store_path"):
        _ingest(console, accounts, filename=filename)
    for path in _files_under(store):
        path.resolve().relative_to(store)
    assert list(tmp_path.rglob("escape.html")) == []
    assert list(tmp_path.rglob("passwd")) == []
    assert not (tmp_path / "escape.html").exists()


def test_safe_filename_still_accepts_plain_basenames() -> None:
    assert safe_store_filename("continentie.html") == "continentie.html"
    assert safe_store_filename("continentie-v2.html") == "continentie-v2.html"


def test_safe_path_under_rejects_traversal(tmp_path: Path) -> None:
    root = (tmp_path / "store").resolve()
    root.mkdir()
    inside = safe_path_under(root, "a" * 64, "source.html")
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("ok", encoding="utf-8")
    inside.resolve().relative_to(root)
    with pytest.raises(ConsoleError, match="invalid_store_path"):
        safe_path_under(root, "..", "escape.html")
    with pytest.raises(ConsoleError, match="invalid_store_path"):
        safe_path_under(root, "foo/bar")
    assert not (tmp_path / "escape.html").exists()


@pytest.mark.parametrize("date", ["../2025-04-01", "2025/04/01", "..\\2025-04-01", "2025-04-01/../x"])
def test_freeze_source_date_with_path_chars_is_rejected(tmp_path: Path, date: str, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    with pytest.raises(ConsoleError, match="invalid_source_date|source_date_required|invalid_store_path"):
        _ingest(console, accounts, date=date)
    store = (tmp_path / "sources" / "private").resolve()
    for path in _files_under(store):
        path.resolve().relative_to(store)


@pytest.mark.parametrize("version", ["../1.0", "1/0", "1\\0", "1.0/../2"])
def test_freeze_source_version_with_path_chars_is_rejected(tmp_path: Path, version: str, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    with pytest.raises(ConsoleError, match="invalid_source_version|invalid_store_path"):
        _ingest(console, accounts, version=version)
    store = (tmp_path / "sources" / "private").resolve()
    for path in _files_under(store):
        path.resolve().relative_to(store)


def _file_console(tmp_path: Path) -> OperationsConsole:
    return OperationsConsole(
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )
