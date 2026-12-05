"""Evidence destinations replacing the former Documentdiagnose screen.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations


from fastapi.testclient import TestClient

from src.integrity_kernel import stamp_canonical_hashes
from tests.semantic_fixture_support import bind_fixture_selections, install_fixture_history

PASSWORD = "docdiag-854-secret"
UNKNOWN = "docdiag_unknown_reason_854"
BLOCKED_CODES = (
    ["incomplete_sentence", "recommendation_evidence_missing", UNKNOWN],
    ["recommendation_evidence_missing", "type_contract_incomplete", UNKNOWN],
)


def _system(tmp_path, *, production_console):
    console = production_console(processing_binder=bind_fixture_selections, root=tmp_path,
                                 source_store=tmp_path / "sources" / "private", runtime=tmp_path / "runtime")
    uploader = console.create_account(username="uploader.854", password=PASSWORD, roles=("researcher", "publisher"))
    console.create_account(username="researcher.854", password=PASSWORD, roles=("researcher",))
    reviewer = console.create_account(username="reviewer.854", password=PASSWORD, roles=("reviewer",))
    console.create_account(username="publisher.854", password=PASSWORD, roles=("publisher",))
    receipt = console.ingest(
        actor_id=uploader["account_id"], filename="diagnose.html",
        data=(b"<html><body><h1>Richtlijn</h1><h2>Aanbevelingen</h2>"
              b"<p>Bespreek passende ondersteuning met de client.</p>"
              b"<p>Leg de gemaakte afspraken vast.</p>"
              b"<p>Evalueer de afspraken elke maand.</p></body></html>"),
        content_type="text/html", ingest_kind="new", title="Diagnose 854", version="1.0",
        date="2026-10-26", live_url="", class_="richtlijn", family="diagnose854",
        named_reviewers=[reviewer["account_id"]])
    sid = str(receipt["snapshot_id"])
    rows = console._load_objects(sid)
    units = [row for row in rows if row.get("object_type") not in {"document", "heading"}
             and row.get("proposed_object_type") != "heading"]
    assert len(units) >= len(BLOCKED_CODES)
    for index, row in enumerate(units):
        codes = BLOCKED_CODES[index] if index < len(BLOCKED_CODES) else []
        row.setdefault("metadata", {})["admission"] = {
            "gate_result": "blocked" if codes else "allowed", "reason_codes": list(codes),
            "proposed_type": "recommendation", "section_role": "primary",
            "section_path": ["Richtlijn", "Aanbevelingen"]}
        stamp_canonical_hashes(row)
    install_fixture_history(console, sid, rows)
    return console, sid


def _client(console, production_app, username):
    client = TestClient(production_app(console), base_url="https://testserver")
    assert client.post("/login", data={"username": username, "password": PASSWORD},
                       follow_redirects=False).status_code == 303
    return client


def test_old_diagnosis_address_redirects_to_evidence_without_a_second_screen(tmp_path, production_console, production_app):
    console, sid = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app, "reviewer.854")
    response = client.get("/inzicht/document", params={"document": sid}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/tree?document={sid}"
    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert 'id="bewijs"' in page.text and "Bewijs en downloads" in page.text
    assert 'id="verwerking"' not in page.text and "Geen blokkade vastgelegd" not in page.text
    for name in ("passages", "diagnostiek", "detaildiagnostiek", "verwerkingsbewijs", "verwerkingsspoor"):
        assert f"/inzicht/document/{name}?" in page.text
        assert client.get(f"/inzicht/document/{name}", params={"document": sid}).status_code == 200


def test_publisher_bookmark_opens_publication_and_keeps_processing_evidence_private(tmp_path, production_console, production_app):
    console, sid = _system(tmp_path, production_console=production_console)
    client = _client(console, production_app, "publisher.854")
    response = client.get("/inzicht/document", params={"document": sid}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/publish?document={sid}#bewijs"
    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert "/inzicht/document/publicatiebewijs?" in page.text
    assert "/inzicht/document/verwerkingsspoor?" not in page.text
    assert "/inzicht/document/passages?" not in page.text
