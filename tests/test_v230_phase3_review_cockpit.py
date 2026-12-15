"""Protocol v2.30 Forge Phase 3: review cockpit (Block B).

Review UI + open-bron real context + collapsed documentpositie.
Richtlijn inhoudelijke candidates. Phase 1+2 admission / deep context stay.
Passage register / gold / metrics are Phase 4 and MUST NOT appear here.
PROTOCOL.md and docs/PROTOCOL_V2_* are not edited here. publish() stays
G2-BLOCKED.
"""
from __future__ import annotations
from tests.semantic_fixture_support import bind_fixture_selections

import json
from copy import deepcopy
from html.parser import HTMLParser
from xml.etree import ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.vorming.admission_gate_v1 import GATE_ALLOWED, GATE_BLOCKED, admission_of, blocked_audit_lane
from src.review.review_duty_v1 import ordinary_review_queue
from src.integrity_kernel import compute_canonical_object_hash
from src.operations_console_app import create_console_app
from src.operations_console_v1 import ConsoleError, OperationsConsole, is_slow_review_duty


ROOT = Path(__file__).resolve().parents[1]
PHASE2_FIXTURE = ROOT / "data/fixtures/v230_phase2_deep_context_regression.html"
DJG = "De dJG wordt in Nederland vaker gebruikt."
ADVISEERT = (
    "De werkgroep adviseert de verpleegkundige de risicofactoren "
    "scorelijst te gebruiken bij iedere intake."
)
PREV_CONDITION = (
    "Bij een cliënt van 60 jaar of ouder zonder recente fractuur "
    "geldt extra aandacht voor botgezondheid."
)
NEXT_OVERLEG = (
    "Overleg bij een vastgesteld verhoogd fractuurrisico met de cliënt over verwijzing."
)
CURRENT_HEADING = "2 Aanbevelingen"
ANCESTOR_HEADING = "Richtlijn Fractuurpreventie"

REVIEWER_COPY = (
    "Is dit toepasbaar?",
    "Is dit compleet?",
    "Staat dit op de juiste plek?",
)
PROTOCOL_JARGON = (
    "Relatie bevestigen",
    "gate_result",
    "reason_codes",
    "type_contract",
    "admission_gate",
    "source_locator",
    "confirmed relation",
    "Voorgestelde relatie",
    "Ouder kiezen",
    "ouder/kind",
)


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
    return {"researcher": researcher, "reviewer": reviewer}


def _ingest(console: OperationsConsole, accounts: dict, fixture: Path = PHASE2_FIXTURE, **overrides) -> dict:
    kwargs = {
        "actor_id": accounts["researcher"]["account_id"],
        "filename": fixture.name,
        "data": fixture.read_bytes(),
        "content_type": "text/html",
        "ingest_kind": "new",
        "title": "Phase 3 review cockpit",
        "version": "1.0",
        "date": "2025-04-01",
        "live_url": "",
        "class_": "richtlijn",
        "family": "fractuurpreventie",
        "named_reviewers": [accounts["reviewer"]["account_id"]],
    }
    kwargs.update(overrides)
    bind_fixture_selections(console, [
        (ADVISEERT, "recommendation"),
        ("De werkgroep adviseert calcium te geven.", "recommendation"),
        ("De werkgroep adviseert calcium te geven tenzij er hypercalciëmie bestaat.", "recommendation"),
        ("De werkgroep adviseert de verpleegkundige calciumsuppletie te starten bij iedere intake.", "recommendation"),
        ("Tenzij er een recente fractuur is vastgesteld.", "exception"),
        ("Overleg bij een vastgesteld verhoogd fractuurrisico met de cliënt over verwijzing.", "recommendation"),
        ("De Dutch Job Group (dJG) is een meetinstrument voor werkbelasting.", "definition"),
    ])
    receipt = console.ingest(**kwargs)
    from tests.context_test_support import bind_detected_context
    bind_detected_context(console, receipt["snapshot_id"], accounts["reviewer"]["account_id"])
    from tests.semantic_fixture_support import legacy_recommendation_fixture
    legacy_recommendation_fixture(console, receipt["snapshot_id"])
    return receipt


def _boom_freeze_bytes() -> bytes:
    payload = {
        "kind": "beslisboom-freeze",
        "paths": [{"id": "path-screening", "text": "Screening op valrisico"}],
        "nodes": [
            {
                "id": "node-vraag",
                "text": "Is er een verhoogd valrisico?",
                "scorelist": False,
            }
        ],
        "outcomes": [
            {
                "id": "out-verwijs",
                "text": "Verwijs naar de valpoli.",
                "applies_if": ["node-vraag"],
            }
        ],
    }
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _text_of(obj: dict) -> str:
    return ((obj.get("content") or {}).get("clean_text") or obj.get("candidate_text") or "").strip()


def _admission(obj: dict) -> dict:
    return admission_of(obj)


def _scan_of(obj: dict) -> dict:
    admission = _admission(obj)
    scan = admission.get("context_scan") or {}
    return scan if isinstance(scan, dict) else {}


def _find_by_text(objects: list[dict], snippet: str) -> dict:
    for obj in objects:
        if snippet in _text_of(obj):
            return obj
    raise AssertionError(f"no object contains {snippet!r}")


def _client(console: OperationsConsole, *, production_app) -> TestClient:
    client = TestClient(production_app(console))
    client.post("/login", data={"username": "reviewer.bert", "password": "bert-secret"})
    return client


class _ReviewPage(HTMLParser):
    """Read the server-rendered review fixture, independent of CSS and quoting."""

    def __init__(self, html):
        super().__init__()
        self.tree = ET.TreeBuilder()
        self.tree.start("root", {})
        self.feed(html)
        self.close()
        self.tree.end("root")
        self.root = self.tree.close()

    def handle_starttag(self, tag, attrs):
        self.tree.start(tag, {key: value or "" for key, value in attrs})
        if tag in {"area", "base", "br", "col", "embed", "hr", "img", "input",
                   "link", "meta", "param", "source", "track", "wbr"}:
            self.tree.end(tag)

    def handle_endtag(self, tag):
        self.tree.end(tag)

    def handle_startendtag(self, tag, attrs):
        self.tree.start(tag, dict(attrs))
        self.tree.end(tag)

    def handle_data(self, data):
        self.tree.data(data)


def _text(node):
    return " ".join(" ".join(node.itertext()).split())


def _primary(node):
    """Only for what is initially visible. Hidden controls can still be submitted."""
    primary = deepcopy(node)
    for parent in primary.iter():
        if parent.tag == "details" and "open" not in parent.attrib:
            parent.text = None
            parent[:] = parent.findall("summary")[:1]
            for summary in parent:
                summary.tail = None
        previous = None
        for child in list(parent):
            if (child.tag in {"script", "style", "template"}
                    or "hidden" in child.attrib or child.get("aria-hidden") == "true"):
                if previous is None:
                    parent.text = (parent.text or "") + (child.tail or "")
                else:
                    previous.tail = (previous.tail or "") + (child.tail or "")
                parent.remove(child)
            else:
                previous = child
    return primary


def _form(card):
    form, = card.findall(".//form[@action='/review']")
    assert form.get("method", "").lower() == "post"
    return form


def _card(html, object_id):
    main, = _ReviewPage(html).root.iter("main")
    identity, = _form(main).findall(".//input[@name='object_id']")
    assert identity.get("value") == object_id
    assert "disabled" not in identity.attrib
    _form(_primary(main))
    return main


def _source(card):
    source, = [d for d in card.iter("details") if _text(d.find("summary")) == "Bekijk in documentcontext"]
    return source


def _object_panel(card):
    heading, = [h for h in card.iter("h2") if _text(h) == "Te beoordelen kennisobject"]
    panel, = [s for s in card.iter("section") if heading.get("id") and s.get("aria-labelledby") == heading.get("id")]
    return panel


def _action(form, value, label, *, disabled=False):
    buttons = form.findall(f".//button[@name='review_action'][@value='{value}']")
    assert len(buttons) == 1, value
    button = buttons[0]
    assert "hidden" not in button.attrib
    assert button.get("type", "submit") == "submit"
    assert _text(button) == label
    assert ("disabled" in button.attrib) == disabled


def _assert_actions(form):
    primary = _primary(form)
    _action(primary, "approve", "Goedkeuren en opslaan", disabled=True)
    _action(primary, "later", "Later beoordelen")
    rejection, = [d for d in form.iter("details") if _text(d.find("summary")) == "Afwijzen"]
    assert any(_text(d.find("summary")) == "Afwijzen" for d in primary.iter("details"))
    _action(rejection, "reject", "Afwijzen met toelichting")
    label, = [label for label in rejection.iter("label") if label.find(".//textarea[@name='comment']") is not None]
    assert _text(label) == "Toelichting bij afwijzing"


def _strip_locator(console: OperationsConsole, snapshot_id: str, object_id: str) -> None:
    from src.integrity_kernel import stamp_canonical_hashes
    from tests.semantic_fixture_support import install_fixture_history
    current = next(row for row in console.snapshot_objects(snapshot_id) if row["object_id"] == object_id)
    rows = console._load_objects(snapshot_id)
    for row in rows:
        if row["object_id"] != object_id or row["object_version"] != current["object_version"]:
            continue
        provenance = row.setdefault("provenance", {})
        for frag in provenance.get("source_fragments") or []:
            frag.pop("source_locator", None)
        row.pop("source_locator", None)
        stamp_canonical_hashes(row)
    install_fixture_history(console, snapshot_id, rows)


def _heading_id(objects: list[dict], current_id: str) -> str:
    for obj in objects:
        if obj["object_id"] == current_id:
            continue
        if (obj.get("object_type") == "heading" or obj.get("proposed_object_type") == "heading") and obj.get("object_id"):
            return str(obj["object_id"])
    raise AssertionError("no heading available as parent")


def _setup_adviseert(tmp_path: Path, *, production_app, production_console) -> tuple[OperationsConsole, dict, dict, dict, str]:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    adviseert = _find_by_text(objects, "adviseert de verpleegkundige de risicofactoren")
    response = _client(console, production_app=production_app).get(
        f"/review?document={receipt['snapshot_id']}&object={adviseert['object_id']}"
    )
    assert response.status_code == 200
    return console, accounts, receipt, adviseert, response.text


# ---------------------------------------------------------------------------
# Reviewer copy + visibility (no protocol jargon on the cockpit)
# ---------------------------------------------------------------------------


def test_review_cockpit_uses_fixed_ordinary_dutch_copy(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    visible = _text(_primary(card))
    for sentence in REVIEWER_COPY:
        assert sentence in visible, sentence
    assert "Full guideline remains unchanged" not in visible
    assert "ignore this" not in visible.casefold()
    assert "chrome" not in visible.casefold()
    assert "pas ze alleen aan als ze inhoudelijk niet kloppen" not in visible
    assert "Controleer de gemarkeerde brontekst, de voorgestelde kop en het informatietype" not in visible


def test_primary_surface_has_no_protocol_jargon_or_relation_chrome(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    visible = _text(_primary(card))
    for token in PROTOCOL_JARGON:
        assert token not in visible, token
    assert "Relatie bevestigen" not in html
    assert not any("data-parent-choice-list" in element.attrib for element in card.iter())
    assert not any(element.get("aria-label") == "Inhoudsopgave" for element in card.iter())
    assert "Koppen uit de hoofdtekst" not in visible


def test_review_has_source_then_object_and_one_compact_confirmation(tmp_path: Path, *, production_app, production_console) -> None:
    console, _, receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    url = f"/review?document={receipt['snapshot_id']}&object={adviseert['object_id']}"
    credentials = {"username": "researcher.rita", "password": "rita-secret"}
    console.create_account(**credentials, roles=("researcher",))
    with TestClient(production_app(console), follow_redirects=False) as client:
        assert client.get(url).status_code == 401
        assert client.post("/login", data=credentials).status_code == 303
        denied = client.get(url)
        assert denied.status_code == 403
        assert "adviseert de verpleegkundige" not in denied.text
    card = _card(html, adviseert['object_id'])
    nodes = list(card.iter())
    assert nodes.index(_source(card)) < nodes.index(_object_panel(card))
    form = _form(card)
    _assert_actions(form)
    for field in ("applicable", "complete", "placed_correctly"):
        assert len(form.findall(f".//input[@name='{field}']")) == 2
    for field in ("suitability", "type_action", "eindoordeel", "documentpositie_action"):
        assert form.find(f".//*[@name='{field}']") is None


# ---------------------------------------------------------------------------
# (A) selected passage + why selected
# ---------------------------------------------------------------------------


def test_step_a_shows_selected_passage_without_selection_explanation(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    panel = _text(_object_panel(_primary(card)))
    assert "adviseert de verpleegkundige" in panel
    assert "Aanbeveling" in panel
    assert "Geselecteerd omdat dit een volledige aanbeveling is." not in _text(card)


# ---------------------------------------------------------------------------
# (B) broncontext is real surrounding freeze context
# ---------------------------------------------------------------------------


def test_step_b_broncontext_is_surrounding_freeze_not_card_enlarge(tmp_path: Path, *, production_app, production_console) -> None:
    console, _accounts, receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    step = _source(card)
    visible = _text(step)
    assert PREV_CONDITION in visible
    assert NEXT_OVERLEG in visible
    assert CURRENT_HEADING in visible
    assert ANCESTOR_HEADING in visible
    source_exact = _admission(adviseert)["source_text_exact"]
    assert source_exact and "adviseert de verpleegkundige" in source_exact
    assert any(source_exact in _text(mark) for mark in step.iter("mark"))
    assert PREV_CONDITION != ADVISEERT
    admission = _admission(adviseert)
    scan = _scan_of(adviseert)
    assert PREV_CONDITION in str(admission.get("context_before") or scan.get("previous_paragraph") or "")
    opened = console.open_source_passage(
        snapshot_id=receipt["snapshot_id"],
        object_id=adviseert["object_id"],
    )
    assert opened.get("reserialized") is False


def test_broncontext_is_not_a_css_zoom_of_the_card_snippet(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    step = _source(card)
    for element in step.iter():
        style = "".join(element.get("style", "").casefold().split())
        assert "transform:scale" not in style
        assert "font-size:2" not in style
    assert PREV_CONDITION in _text(step)
    assert "adviseert de verpleegkundige" in _text(step)


# ---------------------------------------------------------------------------
# (C) suitability
# ---------------------------------------------------------------------------


def test_step_c_suitability_options_are_ordinary_dutch(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    questions = list(_form(_primary(card)).iter("fieldset"))
    assert len(questions) == 3
    for field, copy in zip(("applicable", "complete", "placed_correctly"), REVIEWER_COPY, strict=True):
        question, = [q for q in questions if _text(q.find("legend")) == copy]
        for value, text in (("yes", "Ja"), ("adjust", "Aanpassen")):
            label, = [label for label in question.iter("label") if _text(label) == text]
            option, = label.iter("input")
            assert option.get("type") == "radio" and option.get("name") == field
            assert option.get("value") == value and "required" in option.attrib
            assert "checked" not in option.attrib and "disabled" not in option.attrib


# ---------------------------------------------------------------------------
# (D) documentpositie collapsed; hierarchy only after Andere kop
# ---------------------------------------------------------------------------


def test_source_position_does_not_invent_a_missing_current_parent(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    question, = [q for q in _form(card).iter("fieldset") if _text(q.find("legend")) == REVIEWER_COPY[2]]
    assert adviseert.get("parent_object_id") is None
    assert "Geen bovenliggende kop vastgelegd." in _text(question)
    assert not any("data-current-parent" in node.attrib for node in question.iter())
    assert CURRENT_HEADING in _text(_source(card))
    assert "Andere plek kiezen" not in _text(question)
    assert not any("/source-selection?" in link.get("href", "") for link in question.iter("a"))
    assert not any("data-parent-choice-list" in node.attrib for node in card.iter())
    assert card.find(".//*[@name='parent_choice']") is None


def test_heading_chooser_browse_does_not_silently_select(tmp_path: Path, *, production_app, production_console) -> None:
    from tests.test_formation_repair_workplace import classification_system
    console, client, _, _, sid, objects = classification_system(tmp_path, production_app=production_app, production_console=production_console)
    obj = objects[0]
    before = deepcopy(console.snapshot_objects(sid))
    owner = client.get('/source-selection', params=dict(document=sid, object=obj['object_id'], task='repair', repair_kind='classification'))
    assert owner.status_code == 404
    heading = next(row for row in before if row['object_type'] == 'heading')
    assert client.get('/review', params=dict(document=sid, object=heading['object_id'])).status_code == 200
    assert console.snapshot_objects(sid) == before


# ---------------------------------------------------------------------------
# (E) type proposal + Dit klopt / Type wijzigen
# ---------------------------------------------------------------------------


def test_step_e_starts_from_metis_proposal_not_only_unconfirmed(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    assert any(_text(node) == "Aanbeveling" for node in _object_panel(_primary(card)).iter())
    assert card.find(".//*[@name='confirmed_object_type']") is None
    assert not any("task=repair" in node.get("href", "") for node in card.iter())
    assert adviseert.get('confirmed_object_type') != 'recommendation'


def test_unknown_strength_blocks_compact_confirmation_without_a_default(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    from src.review.review_assessment_v1 import displayed_review_descriptor
    descriptor = displayed_review_descriptor(adviseert, [adviseert], 'richtlijn')
    assert not descriptor.can_confirm
    assert 'recommendation_semantics_required' in descriptor.issues
    _action(_form(card), "approve", "Goedkeuren en opslaan", disabled=True)
    assert "Sterkte niet vermeld" not in _text(card)
    assert card.find(".//*[@name='recommendation_strength']") is None
    assert card.find(".//input[@checked]") is None


# ---------------------------------------------------------------------------
# (F) eindoordeel + ONE save persistence
# ---------------------------------------------------------------------------


def test_step_f_eindoordeel_options(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    _assert_actions(_form(card))
    assert not any("task=repair" in node.get("href", "") for node in card.iter())
    assert "Revisie vragen" not in _text(card)


def test_review_action_contract_survives_formatting_but_requires_rejection(tmp_path, *, production_app, production_console):
    _, _, _, obj, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    form = _form(_card(html, obj["object_id"]))
    for button in form.iter("button"):
        attrs = dict(reversed(button.items()))
        button.attrib.clear()
        button.attrib.update(attrs)
        button.attrib.pop("class", None)
        button.text = "  " + button.text + "  "
    updated, = _ReviewPage(ET.tostring(form, encoding="unicode", method="html")).root.iter("form")
    _assert_actions(updated)
    rejection, = [d for d in updated.iter("details") if _text(d.find("summary")) == "Afwijzen"]
    rejection.set("hidden", "")
    with pytest.raises(AssertionError):
        _assert_actions(updated)
    del rejection.attrib["hidden"]
    updated.find(".//button[@value='reject']").set("type", "button")
    with pytest.raises(AssertionError):
        _assert_actions(updated)


def test_one_save_stores_suitability_documentpositie_type_and_eindoordeel(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    parent_id = adviseert.get("parent_object_id") or ""
    client = _client(console, production_app=production_app)
    posted = client.post(
        "/review",
        data={
            "snapshot_id": receipt["snapshot_id"],
            "object_id": adviseert["object_id"],
            "snapshot_revision": console.objects_revision(receipt["snapshot_id"]),
            "suitability": "ja",
            "documentpositie_action": "dit_klopt",
            "parent_choice": parent_id,
            "found_under": CURRENT_HEADING,
            "type_action": "dit_klopt",
            "confirmed_object_type": "recommendation",
            "eindoordeel": "goedkeuren",
            "decision": "approve",
            "applicable": "yes", "complete": "yes", "placed_correctly": "yes",
            "evidence_not_applicable": "yes",
            "recommendation_strength": "doen",
        },
        follow_redirects=False,
    )
    assert posted.status_code in {303, 200}
    location = posted.headers.get("location") or ""
    assert "/review" in location
    live = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    review = (live.get("metadata") or {}).get("review_passage") or {}
    assert review.get("suitability") == "ja"
    assert review.get("eindoordeel") == "goedkeuren"
    assert review.get("type_action") == "dit_klopt"
    assert review.get("documentpositie_action") == "dit_klopt"
    path = (review.get("documentpositie") or {}).get("path") or review.get("found_under") or ""
    assert CURRENT_HEADING in str(path)
    assert live.get("confirmed_object_type") == "recommendation"
    bindings = console.object_review_bindings(receipt["snapshot_id"])
    mine = [row for row in bindings if row.get("object_id") == adviseert["object_id"]]
    assert mine
    assert mine[-1].get("suitability") == "ja" or review.get("suitability") == "ja"
    assert mine[-1].get("eindoordeel") == "goedkeuren" or review.get("eindoordeel") == "goedkeuren"


def test_later_beoordelen_preserves_pending_state_without_writes(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, _html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    before = console.snapshot_objects(receipt["snapshot_id"], include_blocked=True)
    client = _client(console, production_app=production_app)
    from src.review.review_ledger import read_events
    before_events = read_events(console._ledger_path)
    before_bindings = console.object_review_bindings(receipt["snapshot_id"])
    posted = client.post(
        "/review",
        data={
            "snapshot_id": receipt["snapshot_id"],
            "object_id": adviseert["object_id"],
            "snapshot_revision": console.objects_revision(receipt["snapshot_id"]),
            "suitability": "mist_context",
            "documentpositie_action": "dit_klopt",
            "found_under": CURRENT_HEADING,
            "type_action": "dit_klopt",
            "confirmed_object_type": "recommendation",
            "eindoordeel": "later_beoordelen",
        },
        follow_redirects=False,
    )
    assert posted.status_code in {303, 200}
    live = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    review = (live.get("metadata") or {}).get("review_passage") or {}
    assert console.snapshot_objects(receipt["snapshot_id"], include_blocked=True) == before
    assert review == ((adviseert.get("metadata") or {}).get("review_passage") or {})
    assert (live.get("governance") or {}).get("validation_status") != "approved"
    bindings = [
        row
        for row in console.object_review_bindings(receipt["snapshot_id"])
        if row.get("object_id") == adviseert["object_id"] and row.get("valid") and row.get("decision") == "approve"
    ]
    assert bindings == []
    assert read_events(console._ledger_path) == before_events
    assert console.object_review_bindings(receipt["snapshot_id"]) == before_bindings


def test_save_redirects_to_next_ordinary_object(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, _html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    ordinary = [obj for obj in ordinary_review_queue(objects, fragments=console.review_source_fragments(receipt["snapshot_id"]), bindings=console.object_review_bindings(receipt["snapshot_id"])) if is_slow_review_duty(obj, fragments=console.review_source_fragments(receipt["snapshot_id"]), bindings=console.object_review_bindings(receipt["snapshot_id"]))]
    assert len(ordinary) >= 2
    current_index = next(i for i, obj in enumerate(ordinary) if obj["object_id"] == adviseert["object_id"])
    nxt = ordinary[current_index + 1]
    client = _client(console, production_app=production_app)
    posted = client.post(
        "/review",
        data={
            "snapshot_id": receipt["snapshot_id"],
            "object_id": adviseert["object_id"],
            "snapshot_revision": console.objects_revision(receipt["snapshot_id"]),
            "suitability": "ja",
            "documentpositie_action": "dit_klopt",
            "found_under": CURRENT_HEADING,
            "type_action": "dit_klopt",
            "confirmed_object_type": "recommendation",
            "eindoordeel": "afwijzen", "comment": "Niet publiceren in deze fixture.", "return_task": "contextual",
        },
        follow_redirects=False,
    )
    assert posted.status_code == 303
    location = posted.headers.get("location") or ""
    # The write commits only its passage; the authorized GET selects the next
    # task using fresh state rather than scanning the document in the POST.
    opened = client.get(location)
    assert opened.status_code == 200
    card = _card(opened.text, nxt["object_id"])
    assert not any(node.get("value") == adviseert["object_id"] for node in card.findall(".//input[@name='object_id']"))


# ---------------------------------------------------------------------------
# Phase 1+2 gates remain
# ---------------------------------------------------------------------------


def test_ineligible_source_passage_stays_out_of_candidate_lanes(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    objects = console.snapshot_objects(receipt["snapshot_id"])
    djg = _find_by_text(objects, DJG)
    assert _admission(djg) == {}
    eligibility = (djg.get("metadata") or {}).get("candidate_eligibility") or {}
    assert eligibility.get("eligible") is False
    assert djg not in ordinary_review_queue(objects, fragments=console.review_source_fragments(receipt["snapshot_id"]), bindings=console.object_review_bindings(receipt["snapshot_id"]))
    assert djg not in blocked_audit_lane(objects)

def test_ordinary_queue_and_index_remain_allowed_only(tmp_path: Path, *, production_app, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    ordinary = ordinary_review_queue(objects, fragments=console.review_source_fragments(receipt["snapshot_id"]), bindings=console.object_review_bindings(receipt["snapshot_id"]))
    assert all(_admission(obj).get("gate_result") == GATE_ALLOWED for obj in ordinary)
    assert not any(obj in ordinary for obj in blocked_audit_lane(objects))
    client = _client(console, production_app=production_app)
    index = client.get(
        f"/review?document={receipt['snapshot_id']}&task=contextual"
    ).text
    control = client.get(
        f"/review?document={receipt['snapshot_id']}&task=inventory"
    ).text
    slow = _text(_ReviewPage(index).root.find(".//main"))
    assert DJG not in slow
    assert "adviseert de verpleegkundige" in slow
    assert any(_text(title) == "Jouw open kennisobjecten" for title in _ReviewPage(control).root.iter("h2"))


def test_boom_path_is_unchanged_and_publish_stays_blocked(tmp_path: Path, *, production_console) -> None:
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    receipt = console.ingest(
        actor_id=accounts["researcher"]["account_id"],
        filename="valrisico-boom.json",
        data=_boom_freeze_bytes(),
        content_type="application/json",
        ingest_kind="new",
        title="Valrisico boom",
        version="1.0",
        date="2025-04-01",
        live_url="",
        class_="beslisboom",
        family="valrisico",
        named_reviewers=[accounts["reviewer"]["account_id"]],
    )
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    kinds = {obj.get("proposed_object_type") or obj.get("object_type") for obj in objects}
    assert "path" in kinds and "node" in kinds and "outcome" in kinds
    assert not (ROOT / "HANDOFF.md").exists()
    publisher = console.create_account(
        username="publisher.carla",
        password="carla-secret",
        roles=("publisher",),
        display_name="Carla Publisher",
    )
    considered = console.consider_publish(
        actor_id=publisher["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert considered["publish_allowed"] is False
    assert considered["g2"] == "BLOCKED"
    published = console.publish(
        actor_id=publisher["account_id"],
        snapshot_id=receipt["snapshot_id"],
    )
    assert published["status"] == "BLOCKED"
    assert published["g2"] == "BLOCKED"
    assert published["cutover"] is False
    assert not console.snapshot_is_published(receipt["snapshot_id"])


def test_review_and_correction_do_not_change_sibling_canonical_hash(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, _html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    sibling = next(obj for obj in objects if obj["object_id"] != adviseert["object_id"])
    sibling_hash = compute_canonical_object_hash(sibling)
    sibling_json = json.dumps(sibling, sort_keys=True)
    adviseert_hash = compute_canonical_object_hash(adviseert)

    console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=adviseert["object_id"],
        decision="reject",
        comment="Onjuiste weergave van de bron.",
    )
    after_reject = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == sibling["object_id"]
    )
    assert compute_canonical_object_hash(after_reject) == sibling_hash
    assert json.dumps(after_reject, sort_keys=True) == sibling_json

    other = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] != adviseert["object_id"] and obj["object_id"] != sibling["object_id"]
        and obj.get("object_type") != "document"
    )
    other_hash = compute_canonical_object_hash(other)
    sealed = console._current_object(receipt["snapshot_id"], other["object_id"])
    other_hash = compute_canonical_object_hash(sealed)
    console.correct_object(
        actor_id=accounts["researcher"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=other["object_id"],
        patch={
            "reason": "reviewer correction",
            "operations": [
                {
                    "op": "set",
                    "path": "content.clean_text",
                    "value": other["content"]["clean_text"],
                }
            ],
        },
    )
    still_other_old = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"], include_blocked=True)
        if obj["object_id"] == other["object_id"] and obj["object_version"] == sealed["object_version"]
    )
    assert compute_canonical_object_hash(still_other_old) == other_hash
    untouched = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == sibling["object_id"]
    )
    assert compute_canonical_object_hash(untouched) == sibling_hash
    live_adviseert = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    with pytest.raises(ConsoleError, match="content_duty_required"):
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_id=live_adviseert["object_id"],
            decision="later",
            suitability="ja",
            eindoordeel="later_beoordelen",
            documentpositie_action="dit_klopt",
            type_action="dit_klopt",
            found_under="2 Aanbevelingen",
        )
    still_sibling = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == sibling["object_id"]
    )
    assert compute_canonical_object_hash(still_sibling) == sibling_hash
    assert compute_canonical_object_hash(adviseert) == adviseert_hash


def test_merge_heading_parent_relations_keeps_semantic_edges() -> None:
    from src.review.review_cockpit_v1 import merge_heading_parent_relations

    merged = merge_heading_parent_relations(
        [
            {"relation_type": "applies_if", "target_object_id": "cond-1"},
            {"relation_type": "except_if", "target_object_id": "exc-1"},
            {"relation_type": "child", "target_object_id": "old-heading"},
            {"relation_type": "parent", "target_object_id": "old-child"},
        ],
        "new-heading",
    )
    assert {"relation_type": "applies_if", "target_object_id": "cond-1"} in merged
    assert {"relation_type": "except_if", "target_object_id": "exc-1"} in merged
    assert {"relation_type": "child", "target_object_id": "new-heading"} in merged
    assert not any(row.get("relation_type") in {"parent", "child"} and row.get("target_object_id") != "new-heading" for row in merged)


def test_documentpositie_save_preserves_confirmed_semantic_relations(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, _html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    condition = _find_by_text(objects, PREV_CONDITION)
    heading_id = _heading_id(objects, adviseert["object_id"])
    console.confirm_relations(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=adviseert["object_id"],
        relations=[{"relation_type": "applies_if", "target_object_id": condition["object_id"]}],
    )
    after_bind = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    assert any(
        row.get("relation_type") == "applies_if" and row.get("target_object_id") == condition["object_id"]
        for row in (after_bind.get("confirmed_relations") or [])
    )
    console.review_object(
        actor_id=accounts["reviewer"]["account_id"],
        snapshot_id=receipt["snapshot_id"],
        object_id=adviseert["object_id"],
        decision="later",
        suitability="ja",
        eindoordeel="later_beoordelen",
        documentpositie_action="andere_kop",
        parent_choice=heading_id,
        type_action="dit_klopt",
        found_under=CURRENT_HEADING,
    )
    live = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    rels = live.get("confirmed_relations") or []
    assert any(
        row.get("relation_type") == "applies_if" and row.get("target_object_id") == condition["object_id"]
        for row in rels
    ), "applies_if must survive heading/parent assignment"
    assert rels == (after_bind.get("confirmed_relations") or []), "deferring review must not apply a heading change"


def test_failed_review_does_not_persist_parent_relation(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, _html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    objects = [
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj.get("object_type") != "document"
    ]
    heading_id = _heading_id(objects, adviseert["object_id"])
    before = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    before_rels = list(before.get("confirmed_relations") or [])
    before_parent = before.get("parent_object_id")
    before_version = before.get("object_version")
    _strip_locator(console, receipt["snapshot_id"], adviseert["object_id"])
    with pytest.raises(ConsoleError, match="source_lineage_incomplete"):
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_id=adviseert["object_id"],
            decision="approve",
            confirmed_object_type="recommendation",
            suitability="ja",
            eindoordeel="goedkeuren",
            documentpositie_action="andere_kop",
            parent_choice=heading_id,
            type_action="dit_klopt",
        )
    live = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    assert live.get("parent_object_id") == before_parent
    assert live.get("object_version") == before_version
    assert (live.get("confirmed_relations") or []) == before_rels
    assert not [
        row for row in console.object_review_bindings(receipt["snapshot_id"])
        if row.get("object_id") == adviseert["object_id"] and row.get("decision") == "approve"
    ]


def test_empty_suitability_is_rejected_and_creates_no_approval_binding(tmp_path: Path, *, production_app, production_console) -> None:
    console, accounts, receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert["object_id"])
    assert _form(card).find(".//input[@name='applicable']") is not None
    assert card.find(".//input[@name='suitability']") is None
    client = _client(console, production_app=production_app)
    posted = client.post(
        "/review",
        data={
            "snapshot_id": receipt["snapshot_id"],
            "object_id": adviseert["object_id"],
            "snapshot_revision": console.objects_revision(receipt["snapshot_id"]),
            "suitability": "",
            "documentpositie_action": "dit_klopt",
            "type_action": "dit_klopt",
            "confirmed_object_type": "recommendation",
            "eindoordeel": "goedkeuren",
            "decision": "approve",
            "recommendation_strength": "doen",
        },
    )
    assert posted.status_code == 400
    assert "geschikt" in posted.text.casefold()
    live = next(
        obj
        for obj in console.snapshot_objects(receipt["snapshot_id"])
        if obj["object_id"] == adviseert["object_id"]
    )
    assert live.get("confirmed_object_type") != "recommendation"
    bindings = [
        row
        for row in console.object_review_bindings(receipt["snapshot_id"])
        if row.get("object_id") == adviseert["object_id"] and row.get("decision") == "approve"
    ]
    assert bindings == []
    with pytest.raises(ConsoleError, match="suitability_required"):
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"],
            snapshot_id=receipt["snapshot_id"],
            object_id=adviseert["object_id"],
            decision="approve",
            confirmed_object_type="recommendation",
            eindoordeel="goedkeuren",
            recommendation_strength="doen",
        )


def test_compact_answers_do_not_silently_confirm_unknown_semantics(tmp_path: Path, *, production_app, production_console) -> None:
    _console, _accounts, _receipt, adviseert, html = _setup_adviseert(tmp_path, production_app=production_app, production_console=production_console)
    card = _card(html, adviseert['object_id'])
    _action(_form(card), "approve", "Goedkeuren en opslaan", disabled=True)
    assert card.find(".//input[@checked]") is None
    for field in ("type_action", "recommendation_strength"):
        assert card.find(f".//*[@name='{field}']") is None


def test_phase3_does_not_mutate_passage_register_or_add_gold_metrics() -> None:
    cockpit = (ROOT / "src/review/review_cockpit_v1.py").read_text(encoding="utf-8")
    app = (ROOT / "src/operations_console_app.py").read_text(encoding="utf-8")
    for blob in (cockpit, app):
        assert "selected_as_candidate" not in blob
        assert "coverage vs gold" not in blob
        # Interaction measurements are now under technical management (#454).
        if blob == cockpit:
            assert "review_burden" not in blob
        # Inventory may read the existing register, but must not recompute/write it.
        assert "apply_passage_register(" not in blob
