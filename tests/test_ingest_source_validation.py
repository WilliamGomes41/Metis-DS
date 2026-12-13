"""Source admission before registration on both production compositions.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from src.console_error import ConsoleError
from tests.test_decision_graph_chain import source_pdf
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_source_rejections_precede_storage_and_allow_retry(production_console, tmp_path, azure):
    source = MemorySourceStore()

    def start():
        return production_console(root=tmp_path, azure=azure, immutable_source_store=source)

    console = start()
    uploader = console.create_account("uploader", "upload-fixture-only", roles=("researcher",))
    reviewer = console.create_account("reviewer", "review-fixture-only", roles=("reviewer",))
    command = dict(
        actor_id=uploader["account_id"], named_reviewers=[reviewer["account_id"]],
        ingest_kind="new", title="Bron", version="1.0", date="2026-10-15",
        live_url="", family="Broncontrole", class_="richtlijn", command_id="retry-source",
    )
    calls = []
    pdf = source_pdf()

    def fetch(url):
        calls.append(url)
        if url.endswith("/page"):
            return b"<html>live</html>", "text/html", "index.html"
        return pdf, "application/pdf", r"C:\fakepath\Café bron.pdf"

    console.url_fetcher = fetch
    url = "https://example.test/document"
    page = "https://example.test/page"
    rest = "https://kennisplatform.venvn.nl/wp-json/beslisboom/v1/outcomes"
    archive = BytesIO()
    with ZipFile(archive, "w") as word:
        word.writestr("word/document.xml", "<document/>")

    for fields, code in [
        (dict(actor_id=reviewer["account_id"], url=url), "researcher_role_required"),
        (dict(class_="beslisboom", url=rest), "live_rest_not_sole_source"),
        (dict(class_="beslisboom", data=b"<html/>", filename="story.html"), "story_html_alone_insufficient"),
        (dict(data=archive.getvalue(), filename="source.pdf"), "word_not_first_wave"),
        (dict(data=pdf, filename="../source.pdf"), "invalid_store_path"),
        (dict(data=b"text", filename="source.txt"), "unsupported_official_file"),
        ({}, "official_file_or_url_required"),
        (dict(url=page), "live_url_html_not_allowed"),
    ]:
        with pytest.raises(ConsoleError) as refused:
            console.receive_source(**{**command, **fields})
        assert refused.value.code == code
    assert calls == [page]
    assert source.blobs == {}
    assert console.list_document_cards() == []
    assert not any(path.is_file() for path in console.source_store.rglob("*"))

    sid = console.receive_source(**command, url=url)["snapshot_id"]
    assert calls == [page, url]
    stored = console._envelope(sid)
    assert stored["content_kind"] == "pdf"
    assert stored["sha256"] == sha256(pdf).hexdigest()
    assert Path(stored["binary_path"]).name == "Cafe-bron.pdf"
    assert list(source.blobs.values()) == [pdf]
    restarted = start()
    restarted.url_fetcher = fetch
    assert restarted.receive_source(**command, url=url)["snapshot_id"] == sid
    assert restarted._envelope(sid) == stored
    assert [row["snapshot_id"] for row in restarted.list_document_cards()] == [sid]
