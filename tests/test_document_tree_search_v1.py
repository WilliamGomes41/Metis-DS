"""MET-405 · Documents search, result line, empty card and bottom pagination.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from src.console_presentation_v1 import _document_list_page, _documents_search_chrome

pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]

CSS = (Path(__file__).resolve().parents[1] / "assets" / "brand" / "console.css").read_text(encoding="utf-8")


def _pdf(title: str) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), title, fontsize=14)
        return pdf.tobytes()


def _client(production_console, production_app, titles: tuple[str, ...] = ("Eenzaamheid bij ouderen",)):
    console = production_console()
    console.create_account("anne", "anne-secret-123456", roles=("researcher", "reviewer"), display_name="Anne")
    rob = console.create_account("rob", "rob-secret-1234567", roles=("reviewer",), display_name="Rob")
    client = TestClient(production_app(console), base_url="https://testserver")
    assert client.post("/login", data={"username": "anne", "password": "anne-secret-123456"}).status_code == 200
    for index, title in enumerate(titles, start=1):
        form = dict(
            ingest_kind="new", title=title, version="1.0", date="2026-09-05",
            class_="richtlijn", family="Zorg", named_reviewers=[rob["account_id"]],
            review_option="one_other", review_reviewers=[rob["account_id"]],
        )
        assert client.post("/ingest", data=form, files={"file": (f"{index}.pdf", _pdf(title), "application/pdf")}).status_code < 400
    return client


def test_tree_search_keeps_help_text_after_typing(production_console, production_app) -> None:
    client = _client(production_console, production_app)
    html = client.get("/tree", params={"q": "Eenzaamheid"}).text
    assert 'id="document-search-help">Zoekt op titel of onderwerp</p>' in html
    assert 'value="Eenzaamheid"' in html
    assert html.index("Zoekt op titel of onderwerp") < html.index('id="document-search-q"')


def test_tree_search_shows_clear_link_when_there_are_hits(production_console, production_app) -> None:
    client = _client(production_console, production_app)
    html = client.get("/tree", params={"q": "Eenzaamheid"}).text
    assert "Eenzaamheid bij ouderen" in html
    search = re.search(r'<form method="get" action="/tree" class="document-search">(.*?)</form>', html, re.S)
    assert search
    assert 'class="btn-primary"' in search.group(1) and "Zoeken" in search.group(1)
    assert 'class="document-search-clear" href="/tree">Wis zoekopdracht</a>' in search.group(1)
    assert "Wis zoekopdracht" not in client.get("/tree").text


def test_tree_search_result_line_names_count_and_query(production_console, production_app) -> None:
    client = _client(production_console, production_app, ("Diabeteszorg", "Valpreventie"))
    found = client.get("/tree", params={"q": "Diabeteszorg"}).text
    assert "1 van 2 documenten voor ‘Diabeteszorg’" in found
    listed = client.get("/tree").text
    assert "Toont 1–2 van 2 documenten" in listed


def test_tree_pagination_bar_sits_under_the_list_with_large_targets() -> None:
    rows = [{"title": f"Document {i}", "family": "zorg", "snapshot_id": str(i)} for i in range(30)]
    visible, chrome, pager, empty = _documents_search_chrome(rows, q="", page=1, path="/tree")
    assert len(visible) == 25 and empty == ""
    assert "document-pagination-bar" not in chrome
    assert 'aria-label="Documentpagina’s"' in pager
    assert "Vorige" in pager and "Pagina 1 van 2" in pager and "Volgende" in pager
    assert 'href="/tree?q=&amp;page=2"' in pager or 'href="/tree?q=&page=2"' in pager
    assert "#documents .document-pagination-bar a" in CSS
    assert "min-height: 44px" in CSS[CSS.index("#documents .document-pagination-bar a"):]
    _, _, single, _ = _documents_search_chrome(rows[:3], q="", page=1, path="/tree")
    assert single == ""
    # Review keeps the shared pager above its own list.
    _, review = _document_list_page(rows, q="", page=2, path="/review", quiet_single_page=True, show_search=False)
    assert "pagina 2 van 2" in review
    assert "document-pagination-bar" not in review


def test_tree_empty_search_uses_one_card_instead_of_duplicate_notice(production_console, production_app) -> None:
    client = _client(production_console, production_app)
    html = client.get("/tree", params={"q": "onbekend"}).text
    assert 'class="document-empty-card"' in html
    assert "Geen documenten voor ‘onbekend’" in html
    assert "We zoeken op titel en onderwerp." in html
    assert "Toont weer 1 document" in html
    assert "0 documenten" not in html
    assert "Geen documenten gevonden" not in html
    assert html.count("Wis zoekopdracht") == 2


def test_tree_search_and_pagination_remain_usable_on_narrow_width(production_console, production_app) -> None:
    client = _client(production_console, production_app)
    html = client.get("/tree").text
    assert "Zoekt op titel of onderwerp" in html
    assert "Toont 1–1 van 1 document" in html
    narrow = CSS[CSS.index("@media (max-width: 640px)"):]
    assert "#documents .document-search .btn-primary" in narrow
    assert "width: 100%" in narrow
    assert "grid-template-columns: minmax(44px, 1fr) auto minmax(44px, 1fr)" in CSS
