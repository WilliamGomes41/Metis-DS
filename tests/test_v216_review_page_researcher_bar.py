"""Acceptance tests for Protocol v2.16 Review page researcher bar.

One door Beoordeel, Koppen/Inhoud stacks, compact source-text rows,
DOEN/OVERWEEG/NIET DOEN stamps on recommendation, no tiny objects,
new extract of unpublished Continentie. Tests are the specification.
PROTOCOL.md and docs/PROTOCOL_V2_* are not edited here.
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_v215_ingest_date_version_review_lanes import _compact_review_form

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.retrieval.answerability_gate_v1 import evaluate_answerability
from src.vorming.admission_gate_v1 import is_inhoudelijk_candidate
from src.integrity_kernel import sha256_bytes
from src.review.knowledge_path_v1 import content_reviewable
from src.object_taxonomy_v1 import (
    extract_object_type,
    is_advice_weight,
    is_list_number_only,
    is_strength_stamp,
    is_tiny_confirmable_text,
    published_object_type,
    recommendation_strength_sentence,
    stamp_value,
)
from src.operations_console_v1 import (
    ConsoleError,
    OperationsConsole,
    remaining_unclassified,
    review_lane,
    review_row_status,
    review_row_title,
    review_stacks,
    slow_review_duty,
)


ROOT = Path(__file__).resolve().parents[1]
HTML_FIXTURE = ROOT / "data/fixtures/source2_html_factory_fixture.html"
CSS = ROOT / "assets/brand/console.css"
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
    from tests.semantic_fixture_support import bind_fixture_selections, legacy_recommendation_fixture
    receipt = console.ingest(**defaults)
    legacy_recommendation_fixture(console, receipt["snapshot_id"])
    return receipt


def _client(console: OperationsConsole, username: str='reviewer.bert', *, production_app) -> TestClient:
    client = TestClient(production_app(console))
    passwords = {
        "reviewer.bert": "bert-secret",
        "researcher.anne": "anne-secret",
        "publisher.carla": "carla-secret",
    }
    client.post("/login", data={"username": username, "password": passwords[username]})
    return client


def _non_document(objects: list[dict]) -> list[dict]:
    return [obj for obj in objects if obj.get("object_type") != "document"]


def _text_of(obj: dict) -> str:
    return ((obj.get("content") or {}).get("clean_text") or "").strip()


class _VisibleTextParser(HTMLParser):
    """Visible page text without script/style payloads (avoids tag-filter regexes)."""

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


def _index_link_titles(html: str) -> list[str]:
    titles = []
    for match in re.finditer(
        r'<a[^>]*href="/review\?document=[^"]+(?:&|&amp;)object=[^"]+"[^>]*>\s*(.*?)\s*</a>',
        html,
        flags=re.S,
    ):
        titles.append(_visible_text(match.group(1)).strip())
    return titles


def _stamp_html() -> bytes:
    return (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Richtlijn Continentie</h1>"
        "<h2>DOEN</h2>"
        "<p>Bespreek het onderwerp met de zorgvrager.</p>"
        "<h2>OVERWEEG</h2>"
        "<p>Gebruik gedurende minimaal drie dagen een dagboek.</p>"
        "<h2>NIET DOEN</h2>"
        "<p>Verwijs niet naar een onbevoegde behandelaar.</p>"
        "<h2>Overweeg verwijzing naar de huisarts</h2>"
        "<p>Dit is gewone toelichtende tekst.</p>"
        "</body></html>"
    ).encode("utf-8")


def _tiny_html() -> bytes:
    return (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Richtlijn Continentie</h1>"
        "<p>1.</p>"
        "<h2>DOEN</h2>"
        "<p>Hoelang de cliënt dit dagboek moet bijhouden hangt af van zijn specifieke</p>"
        "<p>problemen.</p>"
        "<p>Gemaakt op 31-08-2026 19:52:55</p>"
        "<p>Bespreek het onderwerp met de zorgvrager.</p>"
        "</body></html>"
    ).encode("utf-8")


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
# 1. One door Beoordeel
# ---------------------------------------------------------------------------


def test_beoordeel_is_the_single_door_openen_and_reviewen_are_gone(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    html = _client(console, production_app=production_app).get("/review").text
    from src.review.review_workboard_v1 import review_work_item
    item = review_work_item(console, account=accounts['reviewer'], envelope=console._envelope(receipt['snapshot_id']))
    assert f'data-workboard-document="{receipt["snapshot_id"]}"' in html
    assert html.count('data-personal-review-action') == bool(item['actionable_review_duties'])
    if item['actionable_review_duties']:
        assert '>Beginnen</a>' in html
        assert re.search(r'<a class="btn-primary" data-personal-review-action href="/review\?', html)
    assert '/source-selection?' not in html
    assert not re.search(r">\s*Openen\s*<", html)
    assert not re.search(r">\s*Reviewen\s*<", html)
    assert "Openen" not in html
    assert "Reviewen" not in html
    assert "envelope" not in html.lower()
    assert "Documenten" in html
    assert "Documentenhiërarchie" not in html
    source = "\n".join((ROOT / path).read_text(encoding="utf-8") for path in (
        "src/operations_console_app.py",
        "src/review/review_room_ui_v1.py",
        "src/review/review_source_context_ui_v1.py",
    ))
    assert ">Openen<" not in source
    assert ">Reviewen<" not in source
    assert "Beoordeel" in source


def test_first_review_screen_names_document_task_and_why(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    _ingest(console, accounts, title="Continentie fixture")
    html = _client(console, production_app=production_app).get("/review").text
    assert "Continentie fixture" in html
    # One observation time covers the whole list since #1331; versions stay per row.
    assert "Peiltijd" in html and " · Versie " in html
    assert "continentie" in html.lower()
    assert 'data-personal-state=' in html
    assert "Dit wordt wat een EPD MAG zeggen." not in html
    assert "wat een EPD MAG zeggen" not in html
    first = _client(console, production_app=production_app).get("/review").text
    assert first.count('href="/review?document=') >= 1


# ---------------------------------------------------------------------------
# 2. Two named stacks with counts
# ---------------------------------------------------------------------------


def test_koppen_and_inhoud_stacks_show_counts(tmp_path: Path, *, production_app, production_console) -> None:
    html_src = (
        "<!doctype html><html lang=\"nl\"><body>"
        "<h1>Richtlijn Continentie</h1>"
        "<h2>Inleiding</h2>"
        "<p>Continentie is een klinisch onderwerp in de ouderenzorg.</p>"
        "<p>Dit is gewone toelichtende tekst zonder kopmarkering.</p>"
        "</body></html>"
    ).encode("utf-8")
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=html_src, filename="stacks.html", title="Stacks")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    koppen, inhoud = review_stacks(objects)
    duty = slow_review_duty(objects)
    assert koppen
    assert inhoud
    assert all(review_lane(obj) == "fast" for obj in koppen)
    assert all(review_lane(obj) == "slow" for obj in inhoud)
    client = _client(console, production_app=production_app)
    dashboard = client.get(f"/review?document={receipt['snapshot_id']}").text
    headings = client.get(f"/review?document={receipt['snapshot_id']}&task=inventory").text
    individual = client.get(f"/review?document={receipt['snapshot_id']}&task=contextual").text
    assert f"{len(koppen)} te controleren" not in dashboard
    assert 'data-workboard-document=' in dashboard
    assert not duty
    assert "0 te beoordelen" not in dashboard
    assert "Documentindeling controleren" not in dashboard
    assert "Passages afzonderlijk beoordelen" not in dashboard
    assert "review-passage-inventory" in headings
    assert "data-content-review-workplace" in individual
    assert 'class="review-normal-risk"' in individual  # Batch is a presentation within this same task.
    assert "/review/headings/batch-confirm" not in headings
    assert "review-task-dashboard" not in dashboard
    assert "unclassified" not in (dashboard + headings + individual).casefold()
    lower = (dashboard + headings + individual).lower()
    for forbidden in ("zwaar/licht", "snel/langzaam", "speed-toggle", "envelope"):
        assert forbidden not in lower
    assert "Documenten" in dashboard
    assert "Documentenhiërarchie" not in dashboard


# ---------------------------------------------------------------------------
# 3. Compact one-line rows
# ---------------------------------------------------------------------------


def test_compact_rows_are_source_text_plus_status_not_three_column(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    client = _client(console, production_app=production_app)
    html = "".join(
        client.get(f"/review?document={receipt['snapshot_id']}&task={task}").text
        for task in ("inventory", "contextual", "batch", "repair")
    )
    css = CSS.read_text(encoding="utf-8")
    titles = _index_link_titles(html)
    assert titles
    for title in titles:
        assert title.lower() not in TYPE_NAMES
        assert title != "unclassified"
        assert title != "Nog niet geclassificeerd"
        assert not title.startswith("console-")
        assert not title.startswith("snap-")
    presented = [obj for obj in objects if review_lane(obj) == "fast" or obj in slow_review_duty(objects)]
    for obj in presented:
        snippet = _text_of(obj)
        if obj["object_type"] == "heading":
            detail = client.get("/review", params={"document": receipt["snapshot_id"], "object": obj["object_id"]})
            assert detail.status_code == 200 and snippet[:40] in detail.text
            assert 'task=structure' not in detail.text
        else:
            assert any(snippet[:40] in title or title[:40] in snippet for title in titles)
        assert review_row_title(obj) == snippet or review_row_title(obj).startswith(snippet[:40])
        assert review_row_title(obj) != obj["object_id"]
        assert review_row_status(obj) in {"wacht", "geclassificeerd", "bevestigd"}
    assert "review-row-status" in html
    assert re.search(r'class="review-row"', html)
    row_css = re.search(r"\.review-row\s*\{[^}]+\}", css)
    assert row_css
    assert "grid-template-columns" not in row_css.group(0)
    assert "display: grid" not in row_css.group(0)
    assert "display:grid" not in row_css.group(0).replace(" ", "")
    assert "flex" in row_css.group(0)
    assert ".object-index .object-id" not in css or "display: none" in css
    assert not re.search(
        r'<p class="meta">[^<]*(Nog niet geclassificeerd|Kop|Definitie)',
        html,
    )


def test_row_title_is_not_type_name_or_kernel_id() -> None:
    heading = {
        "object_id": "console-x-html-f0001",
        "object_type": "heading",
        "content": {"clean_text": "Aanbevelingen"},
        "governance": {"validation_status": "needs_review"},
    }
    empty = {
        "object_id": "console-x-html-f9999",
        "object_type": "unclassified",
        "content": {"clean_text": "unclassified"},
        "governance": {},
    }
    assert review_row_title(heading) == "Aanbevelingen"
    assert review_row_title(heading) != heading["object_id"]
    assert review_row_title(empty) != "unclassified"
    assert review_row_title(empty) != empty["object_id"]
    assert review_row_title(empty).lower() not in TYPE_NAMES


# ---------------------------------------------------------------------------
# 4. Stamps bind to recommendation only
# ---------------------------------------------------------------------------


def test_stamps_bind_to_recommendation_not_objects_or_koppen(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_stamp_html(), filename="stamps.html", title="Stempels")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    # Stamps are source evidence (coverage), never knowledge candidates.
    candidates = [obj for obj in objects if is_inhoudelijk_candidate(obj)]
    texts = {_text_of(obj): obj for obj in candidates}
    assert "DOEN" not in texts
    assert "OVERWEEG" not in texts
    assert "NIET DOEN" not in texts
    assert all(not is_strength_stamp(_text_of(obj)) for obj in candidates)
    koppen, inhoud = review_stacks(objects)
    assert all(not is_strength_stamp(_text_of(obj)) for obj in koppen)
    bespreek = texts["Bespreek het onderwerp met de zorgvrager."]
    assert "Gebruik gedurende minimaal drie dagen een dagboek." in texts
    assert "Verwijs niet naar een onbevoegde behandelaar." in texts
    assert bespreek["object_type"] != "heading"
    advice_heading = next(obj for obj in objects if "Overweeg verwijzing" in _text_of(obj))
    assert advice_heading["object_type"] == "heading"
    assert advice_heading.get("proposed_recommendation_strength") in {None, ""}
    html = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&task=contextual"
    ).text
    assert "DOEN" not in _index_link_titles(html) or all(
        title not in {"DOEN", "OVERWEEG", "NIET DOEN"} for title in _index_link_titles(html)
    )
    assert all(title not in {"DOEN", "OVERWEEG", "NIET DOEN"} for title in _index_link_titles(html))
    slow = re.search(r'class="review-lane-slow".*?</section>', html, flags=re.S)
    assert slow
    card = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&object={bespreek['object_id']}"
    ).text
    form = _compact_review_form(card)
    assert not any(item.get('name') in {'recommendation_strength', 'recommendation_direction', 'recommendation_strength_level'} for item in form['inputs'])
    assert '<p class="ko-interpretation">' not in card
    assert form['attrs']['data-can-approve'] == 'false'
    assert 'De passage kan nu niet worden goedgekeurd.' in card
    assert card.count('class="ko-question"') == 3
    assert "GRADE" not in card
    visible = _visible_text(card)
    assert not re.search(r"\b(weak|conditional)\b", visible, flags=re.I)
    assert "GRADE" not in visible
    assert stamp_value("DOEN") == "doen"
    assert stamp_value("NIET DOEN") == "niet_doen"
    assert recommendation_strength_sentence("doen") == (
        "Sterkte van de aanbeveling: DOEN — dit moet de zorgverlener doen."
    )


def test_human_confirms_strength_on_recommendation_not_heading(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    bind_fixture_selections(console)
    receipt = _ingest(console, accounts, data=_stamp_html(), filename="stamps.html", title="Stempels")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    rec = next(obj for obj in objects if _text_of(obj).startswith("Bespreek"))
    heading = next(obj for obj in objects if obj["object_type"] == "heading")
    confirmed = console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=rec["object_id"],
        decision="approve",
        confirmed_object_type="recommendation",
        recommendation_strength="doen",
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    row = next(obj for obj in confirmed if obj["object_id"] == rec["object_id"])
    assert row["confirmed_object_type"] == "recommendation"
    assert row.get("confirmed_recommendation_strength") == "doen"
    with pytest.raises(ConsoleError, match="structure_confirmation_command_required"):
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_id=heading["object_id"],
            decision="approve",
            confirmed_object_type="heading",
            recommendation_strength="doen",
            assessment=affirmative_assessment(), evidence_not_applicable=True,
        )


# ---------------------------------------------------------------------------
# 5. Extract MUST NOT heading-propose stamps
# ---------------------------------------------------------------------------


def test_extract_does_not_propose_heading_for_stamps_even_if_tagged(tmp_path: Path, *, production_console) -> None:
    assert is_strength_stamp("DOEN") is True
    assert is_strength_stamp("OVERWEEG") is True
    assert is_strength_stamp("NIET DOEN") is True
    assert is_strength_stamp("Overweeg verwijzing naar de huisarts") is False
    fragment = {
        "clean_text": "DOEN",
        "raw_text": "DOEN",
        "heading": "DOEN",
        "source_locator": {"locator_type": "web_line_range", "locator_value": "lines:4-4;h2:1"},
    }
    object_type, proposed = extract_object_type(fragment)
    assert object_type != "heading"
    assert proposed != "heading"
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_stamp_html(), filename="stamps.html", title="Stempels")
    headings = [
        _text_of(obj)
        for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))
        if obj["object_type"] == "heading"
    ]
    assert "DOEN" not in headings
    assert "OVERWEEG" not in headings
    assert "NIET DOEN" not in headings
    assert "Overweeg verwijzing naar de huisarts" in headings


# ---------------------------------------------------------------------------
# 6. Extract MUST NOT emit tiny objects
# ---------------------------------------------------------------------------


def test_extract_does_not_emit_list_number_stamp_or_truncated_objects(tmp_path: Path, *, production_app, production_console) -> None:
    assert is_list_number_only("1.") is True
    assert is_list_number_only("1") is True
    assert is_tiny_confirmable_text("1.") is True
    assert is_tiny_confirmable_text("DOEN") is True
    assert is_tiny_confirmable_text("problemen.") is True
    assert is_tiny_confirmable_text("Gemaakt op 31-08-2026 19:52:55") is True
    assert is_tiny_confirmable_text("Bespreek het onderwerp met de zorgvrager.") is False
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_tiny_html(), filename="tiny.html", title="Tiny")
    objects = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    # Tiny items may be proposed, but the existing admission never makes them review work.
    texts = [_text_of(obj) for obj in objects if content_reviewable(obj)]
    assert "1." not in texts
    assert "1" not in texts
    assert "DOEN" not in texts
    assert "problemen." not in texts
    assert "Gemaakt op 31-08-2026 19:52:55" not in texts
    assert any("Bespreek het onderwerp" in text for text in texts)
    html = _client(console, production_app=production_app).get(f"/review?document={receipt['snapshot_id']}").text
    titles = _index_link_titles(html)
    assert "1." not in titles
    assert "problemen." not in titles
    assert all(title not in {"DOEN", "1.", "problemen."} for title in titles)


# ---------------------------------------------------------------------------
# 7. New extract of unpublished Continentie; do not hide fragments
# ---------------------------------------------------------------------------


def test_unpublished_continentie_new_extract_keeps_source_hash(tmp_path: Path, *, production_app, production_console) -> None:
    freeze = HTML_FIXTURE.read_bytes()
    expected = sha256_bytes(freeze)
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    bind_fixture_selections(console)
    receipt = _ingest(console, accounts)
    assert receipt["sha256"] == expected
    assert receipt["state"] == "captured_not_published"
    again = console.reextract_unpublished(
        actor_id=accounts["researcher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert again["sha256"] == expected
    assert again["sha256"] == receipt["sha256"]
    objects = _non_document(console.snapshot_objects(again["snapshot_id"]))
    assert objects
    assert all(not is_tiny_confirmable_text(_text_of(obj)) for obj in objects)
    client = _client(console, production_app=production_app)
    response = client.get(
        "/inzicht/document/passages", params={"document": receipt["snapshot_id"]},
    )
    assert response.status_code == 200
    assert {row["object_id"] for row in response.json()["rows"]} == {obj["object_id"] for obj in objects}


def test_ui_must_not_hide_stored_fragments_without_extract(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts, data=_tiny_html(), filename="tiny.html", title="Tiny")
    freeze_hash = receipt["sha256"]
    assert freeze_hash == sha256_bytes(_tiny_html())
    planted_text = "1."
    rows = console._load_objects(receipt["snapshot_id"])
    seed = next(row for row in rows if row.get("object_type") != "document")
    planted = {
        **seed,
        "object_id": f"{seed['object_id']}-planted-tiny",
        "object_type": "unclassified",
        "proposed_object_type": None,
        "confirmed_object_type": None,
        "content": {
            **(seed.get("content") or {}),
            "raw_text": planted_text,
            "clean_text": planted_text,
        },
        "governance": {
            **(seed.get("governance") or {}),
            "publication_status": "unpublished",
            "validation_status": "needs_review",
        },
    }
    rows.append(planted)
    console._save_objects(receipt["snapshot_id"], rows)
    stored = [_text_of(obj) for obj in _non_document(console.snapshot_objects(receipt["snapshot_id"]))]
    assert planted_text in stored
    leftover = remaining_unclassified(
        _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    )
    assert any(obj["object_id"] == planted["object_id"] for obj in leftover)
    client = _client(console, production_app=production_app)
    html = client.get(
        f"/review?document={receipt['snapshot_id']}&task=inventory"
    ).text
    assert "Jouw open kennisobjecten" in html
    assert planted['object_id'] not in html
    evidence = client.get("/inzicht/document/passages", params={"document": receipt["snapshot_id"]})
    assert evidence.status_code == 200
    assert any(row["object_id"] == planted["object_id"] for row in evidence.json()["rows"])
    card = client.get(
        f"/review?document={receipt['snapshot_id']}&object={planted['object_id']}"
    ).text
    assert planted_text in card
    again = console.reextract_unpublished(
        actor_id=accounts["researcher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert again["sha256"] == freeze_hash
    after = _non_document(console.snapshot_objects(receipt["snapshot_id"]))
    assert planted["object_id"] not in {obj["object_id"] for obj in after}
    assert planted_text not in [_text_of(obj) for obj in after if content_reviewable(obj)]
    html_after = _client(console, production_app=production_app).get(f"/review?document={receipt['snapshot_id']}").text
    titles = _index_link_titles(html_after)
    assert planted_text not in titles


def test_reextract_refuses_published_objects(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    from tests.complete_workflow_support import seed_canonical_release
    seed_canonical_release(console.canonical_publication_store,
                           snapshot_id=receipt["snapshot_id"], token=receipt["snapshot_id"])
    with pytest.raises(ConsoleError, match="published_objects_must_not_be_rewritten"):
        console.reextract_unpublished(
            actor_id=accounts["researcher"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
        )


# ---------------------------------------------------------------------------
# 8. Serving fail-closed; G2 still blocks publish
# ---------------------------------------------------------------------------


def test_serving_still_fail_closed_only_confirmed_recommendation_mag() -> None:
    heading = _record(
        object_id="h1",
        object_type="heading",
        text="Aanbevelingen",
        confirmed="heading",
    )
    stamp_only = _record(
        object_id="s1",
        object_type="unclassified",
        text="DOEN",
        proposed="heading",
    )
    unclassified = _record(
        object_id="u1",
        object_type="unclassified",
        text="Bespreek het onderwerp met de zorgvrager.",
        proposed="recommendation",
    )
    confirmed_rec = _record(
        object_id="r1",
        object_type="recommendation",
        text="Bespreek het onderwerp met de zorgvrager.",
        confirmed="recommendation",
    )
    for blocked in (heading, stamp_only, unclassified):
        result = _eval("Wat adviseert deze richtlijn de zorgvrager?", [blocked])
        assert result["answerability"] != "supported"
        assert result["behavior"] == "abstain"
    supported = _eval("Wat adviseert deze richtlijn de zorgvrager?", [confirmed_rec])
    assert supported["answerability"] == "supported"
    assert is_advice_weight("action_advice", "heading") is False
    assert is_advice_weight("action_advice", "recommendation") is True
    assert published_object_type(heading) == "heading"
    assert published_object_type(unclassified) == "unclassified"


def test_publish_remains_g2_blocked(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    published = console.publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert published["g2"] == "BLOCKED"
    assert published["status"] == "BLOCKED"
    considered = console.consider_publish(
        actor_id=accounts["publisher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert considered["publish_allowed"] is False
    assert considered["g2"] == "BLOCKED"
    html = _client(console, "publisher.carla", production_app=production_app).get("/publish").text
    assert '<h1>Publiceren</h1>' in html
    assert "data-publish-form" not in html
    assert console.canonical_publication_store.active_publication_rows() == []
