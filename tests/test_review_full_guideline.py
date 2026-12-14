"""Issue #462: the full-guideline action reads the complete frozen source.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: opslag concurrent stale
# release-control-evidence: beschikbaarheid
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.semantic_fixture_support import install_fixture_history
from tests.semantic_fixture_support import bind_fixture_selections
from copy import deepcopy
from html import unescape
import re
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from src.review.open_original_v1 import document_visible_prose, parse_page_bbox

HTML = b'''<!doctype html><html><body><h1>Complete guideline</h1>
<p>Context before the selected recommendation.</p>
<p>Verwijs naar de huisarts.</p>
<p>Later appendix beyond the selected passage.</p>
<script>window.UPLOADED_SCRIPT=true</script><img src="https://evil.test/track" onerror="alert(1)">
</body></html>'''


def setup_source(tmp_path: Path, data: bytes=HTML, kind: str='html', *, production_app, production_console):
    console = production_console(processing_binder=bind_fixture_selections, root=tmp_path, source_store=tmp_path / "sources",
                                runtime=tmp_path / "runtime")
    reviewer = console.create_account(username="reviewer", password="secret", roles=("researcher", "reviewer"))
    uploader = console.create_account(username="uploader", password="secret", roles=("researcher",))
    receipt = console.ingest(actor_id=uploader["account_id"], filename=f"guideline.{kind}", data=data,
                             content_type=f"application/{kind}" if kind == "pdf" else "text/html",
                             ingest_kind="new", title="Guideline", version="1.0", date="2026-01-01",
                             live_url="https://example.test/guideline", class_="richtlijn", family="continentie",
                             named_reviewers=[reviewer["account_id"]])
    snapshot = receipt["snapshot_id"]
    objects = console.snapshot_objects(snapshot)
    target = next(row for row in objects if row["object_type"] != "document"
                  and "Verwijs" in (row.get("content") or {}).get("clean_text", ""))
    client = TestClient(production_app(console), base_url="https://testserver")
    assert client.post("/login", data={"username": "reviewer", "password": "secret"}).status_code == 200
    query = f'document={snapshot}&object={target["object_id"]}'
    return console, client, snapshot, target, query


def test_click_full_guideline_shows_all_frozen_html_and_returns_to_same_task(tmp_path, *, production_app, production_console):
    console, client, snapshot, target, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    objects_before = deepcopy(console.snapshot_objects(snapshot))
    source_before = console._verified_source_bytes(console._envelope(snapshot))[1]
    card = client.get(f"/review?{query}&task=contextual").text
    link = re.search(r'href="([^"]+)">Open volledige bron</a>', card)
    assert link, card
    response = client.get(unescape(link[1]))
    assert response.status_code == 200
    for text in ("Complete guideline", "Context before", "Later appendix", "Verwijs naar de huisarts."):
        assert text in response.text
    assert '<mark class="broncontext-marked">Verwijs naar de huisarts.</mark>' in response.text
    assert f'/review?{query.replace("&", "&amp;")}&amp;task=contextual' in response.text
    assert "window.UPLOADED_SCRIPT" not in response.text
    assert "evil.test" not in response.text
    assert "onerror" not in response.text
    download = client.get(f"/review/brondocument?{query}&download=true")
    assert download.content == HTML
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["x-content-type-options"] == "nosniff"
    # Repeated reads must not create review evidence or change source/object state.
    assert client.get(unescape(link[1])).status_code == 200
    assert console.snapshot_objects(snapshot) == objects_before
    assert console._verified_source_bytes(console._envelope(snapshot))[1] == source_before


def test_full_pdf_preserves_every_page_and_uses_located_page(tmp_path, *, production_app, production_console):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Verwijs naar de huisarts.")
    page.insert_text((72, 144), "Verwijs naar de huisarts.")
    doc.new_page().insert_text((72, 72), "Appendix on a second page.")
    data = doc.tobytes()
    doc.close()
    console, client, snapshot, target, query = setup_source(tmp_path, data, "pdf", production_app=production_app, production_console=production_console)
    response = client.get(f"/review/bronpassage?{query}&task=inventory")
    assert response.status_code == 200
    assert 'type="application/pdf"' in response.text
    assert "#page=1" in response.text
    assert "task=inventory" in response.text
    original = client.get(f"/review/brondocument?{query}")
    assert original.content != data  # Disposable marked display copy
    assert original.headers["content-type"] == "application/pdf"
    assert original.headers["cache-control"] == "no-store"
    with fitz.open(stream=original.content, filetype="pdf") as full:
        assert len(full) == 2
        assert "Appendix on a second page." in full[1].get_text()
        selected = console.open_source_passage(snapshot_id=snapshot, object_id=target["object_id"])
        _, bbox = parse_page_bbox(selected["locator_value"])
        marked_page = full[0]
        markers = marked_page.get_drawings()
        assert len(markers) == 1
        assert tuple(markers[0]["rect"]) == pytest.approx(tuple(fitz.Rect(bbox)), abs=0.01)
        assert full[1].get_drawings() == []
    download = client.get(f"/review/brondocument?{query}&download=true")
    assert download.content == data
    assert console._verified_source_bytes(console._envelope(snapshot))[1] == data
    assert client.get(f"/review/brondocument?{query}&download=true").headers["content-disposition"].startswith("attachment;")


@pytest.mark.parametrize("route", ["bronpassage", "brondocument"])
def test_full_source_requires_session_and_valid_object(tmp_path, route, *, production_app, production_console):
    _, client, _, _, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    assert client.get(f"/review/{route}?document=unknown&object=unknown").status_code == 400
    client.cookies.clear()
    assert client.get(f"/review/{route}?{query}").status_code == 401


@pytest.mark.parametrize("corrupt", [False, True])
def test_missing_or_corrupt_source_fails_closed(tmp_path, corrupt, *, production_app, production_console):
    console, client, snapshot, _, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    path, _ = console._verified_source_bytes(console._envelope(snapshot))
    if corrupt:
        path.write_bytes(b"unverified replacement")
    else:
        path.unlink()
    for route in ("bronpassage", "brondocument"):
        response = client.get(f"/review/{route}?{query}")
        assert response.status_code == 400
        assert "Het oorspronkelijke bronbestand is niet beschikbaar" in response.text
        assert "freeze_bytes_missing" in response.text
        assert "unverified replacement" not in response.text


def test_full_document_projection_keeps_blocks_and_json_literal():
    assert document_visible_prose(b"<p>First</p><p>Second</p><table><tr><td>A</td><td>B</td></tr></table>", "html") == "First\nSecond\nA\nB"
    assert document_visible_prose(b'{"text":"<not-a-tag>"}', "boom") == '{"text":"<not-a-tag>"}'


def test_full_source_does_not_bypass_missing_locator(tmp_path, *, production_app, production_console):
    console, client, snapshot, target, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    rows = console.snapshot_objects(snapshot)
    for row in rows:
        if row["object_id"] == target["object_id"]:
            row.pop("source_locator", None)
            for fragment in (row.get("provenance") or {}).get("source_fragments") or []:
                fragment.pop("source_locator", None)
    install_fixture_history(console, snapshot, rows)  # persisted corruption, not a T11 command
    for route in ("bronpassage", "brondocument"):
        response = client.get(f"/review/{route}?{query}")
        assert response.status_code == 400
        assert "De verwijzing naar de oorspronkelijke passage ontbreekt" in response.text
        assert "source_locator_missing" in response.text


def test_boom_projection_escapes_literal_markup_and_downloads_json(tmp_path, monkeypatch, *, production_app, production_console):
    console, client, _, _, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    original = b'{"text":"<script>alert(1)</script>"}'
    monkeypatch.setattr(console, "open_source_passage", lambda **kwargs: {
        "freeze_bytes": original, "content_kind": "boom", "passage": "a passage",
        "locator_type": "web_line_range", "locator_value": f"lines:1-1;bytes:0-{len(original)}",
    })
    response = client.get(f"/review/bronpassage?{query}")
    assert response.status_code == 200
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    assert "<script>alert(1)</script>" not in response.text
    download = client.get(f"/review/brondocument?{query}")
    assert download.content == original
    assert download.headers["content-disposition"] == 'attachment; filename="richtlijn.json"'


def test_duplicate_html_route_marks_the_located_second_occurrence(tmp_path, monkeypatch, *, production_app, production_console):
    console, client, _, _, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    paragraph = b'<p>Verwijs naar de huisarts.</p>'
    original = b'<h1>Richtlijn</h1>\n' + paragraph + b'\n<p>Tussenliggende tekst.</p>\n' + paragraph
    start = original.rfind(paragraph)
    monkeypatch.setattr(console, "open_source_passage", lambda **kwargs: {
        "freeze_bytes": original, "content_kind": "html", "passage": paragraph.decode(),
        "locator_type": "web_line_range",
        "locator_value": f"lines:4-4;bytes:{start}-{start + len(paragraph)}",
    })
    response = client.get(f"/review/bronpassage?{query}")
    assert response.status_code == 200
    full_text = re.search(r'<div class="full-source-text"[^>]*>(.*?)</div>', response.text, re.S)[1]
    assert full_text.count('<mark') == 1
    assert full_text.index('Tussenliggende tekst.') < full_text.index('<mark')
    assert full_text.count('Verwijs naar de huisarts.') == 2
    assert 'kon niet eenduidig' not in response.text


def test_multifragment_pdf_marks_both_pages_without_changing_original(tmp_path, *, production_app, production_console):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Verwijs naar de huisarts.")
    doc.new_page().insert_text((72, 144), "Aanvullende broncontext.")
    second_bbox = doc[1].get_text("blocks")[0][:4]
    data = doc.tobytes()
    doc.close()
    console, client, snapshot, target, query = setup_source(tmp_path, data, "pdf", production_app=production_app, production_console=production_console)
    second_locator = {"locator_type": "page_bbox", "locator_value": "page:2;bbox:" + ",".join(map(str, second_bbox))}
    rows = console.snapshot_objects(snapshot)
    row = next(row for row in rows if row["object_id"] == target["object_id"])
    row.setdefault("provenance", {}).setdefault("source_fragments", []).append({"source_locator": second_locator})
    install_fixture_history(console, snapshot, rows)  # persisted corruption, not a T11 command
    opened = console.open_source_passage(snapshot_id=snapshot, object_id=target["object_id"], include_document=True)
    assert len(opened["locators"]) == 2
    assert "Aanvullende broncontext." in opened["passage"]
    response = client.get(f"/review/brondocument?{query}")
    assert response.status_code == 200
    with fitz.open(stream=response.content, filetype="pdf") as marked:
        for locator in opened["locators"]:
            page, bbox = parse_page_bbox(locator["locator_value"])
            drawings = marked[page - 1].get_drawings()
            assert len(drawings) == 1
            assert tuple(drawings[0]["rect"]) == pytest.approx(bbox, abs=0.01)
    assert client.get(f"/review/brondocument?{query}&download=true").content == data
    assert console._verified_source_bytes(console._envelope(snapshot))[1] == data


def test_multifragment_html_marks_all_source_fragments(tmp_path, monkeypatch, *, production_app, production_console):
    console, client, _, _, query = setup_source(tmp_path, production_app=production_app, production_console=production_console)
    first, second = b'<p>Eerste bronzin.</p>', b'<p>Tweede bronzin.</p>'
    original = first + b'\n<p>Niet geselecteerd.</p>\n' + second
    spans = [(0, len(first)), (original.index(second), len(original))]
    locators = [{"locator_type": "web_line_range", "locator_value": f"lines:1-3;bytes:{start}-{end}"}
                for start, end in spans]
    monkeypatch.setattr(console, "open_source_passage", lambda **kwargs: {
        "freeze_bytes": original, "content_kind": "html", "passage": "Eerste bronzin. Tweede bronzin.",
        "locator_type": "web_line_range", "locator_value": locators[0]["locator_value"], "locators": locators,
    })
    response = client.get(f"/review/bronpassage?{query}")
    assert response.status_code == 200
    full_text = re.search(r'<div class="full-source-text"[^>]*>(.*?)</div>', response.text, re.S)[1]
    marked = re.findall(r'<mark[^>]*>(.*?)</mark>', full_text, re.S)
    assert marked == ['Eerste bronzin.', 'Tweede bronzin.']
    assert 'Niet geselecteerd.' in full_text


def test_review_source_routes_require_login_before_reading_and_propagate_read_errors(
    tmp_path, monkeypatch, *, production_app, production_console,
):
    console, client, _, _, query = setup_source(
        tmp_path, production_app=production_app, production_console=production_console,
    )
    anonymous = TestClient(client.app, base_url="https://testserver")
    calls = []

    def fail_read(*args, **kwargs):
        calls.append((args, kwargs))
        raise TypeError("source read failed")

    monkeypatch.setattr(console, "open_source_passage", fail_read)
    monkeypatch.setattr(console, "review_source_fragments", fail_read)
    for endpoint in ("context-section", "bronpassage", "brondocument"):
        url = f"/review/{endpoint}?{query}"
        calls.clear()
        assert anonymous.get(url, follow_redirects=False).status_code == 401
        assert not calls
        with pytest.raises(TypeError, match="source read failed"):
            client.get(url)
        assert len(calls) == 1
