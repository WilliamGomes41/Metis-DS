"""Publisher-facing presentation of the existing publication-readiness contract.

The readiness decision remains in the domain/backend layers. This module only
turns that decision into a server-side view model and replaces the legacy GET
``/publish`` presentation. The existing POST route remains untouched and
therefore re-checks all publication gates through ``publish()``.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse

from src.publication.canonical_publication_postgres_v1 import (
    PRODUCTION_OBJECT_CHANNEL, CanonicalPublicationStoreError, PostgresCanonicalPublicationStore,
)
from src.publication.document_publication_v1 import document_release_confirmation
from src.publication.durable_publication_console_v1 import DurablePublicationConsole
from src.publication.publication_readiness_v1 import READINESS_AUTHORITY_UNAVAILABLE
from src.review.knowledge_object_state_v1 import is_definitively_approved
from src.documents.document_status_v1 import derive_lifecycle_status
from src.request_diagnostics_v1 import diagnostic_phase, note_handled_error

from src.console_presentation_v1 import (
    BLOCKER_LABELS,
    COOKIE,
    ERROR_COPY,
    _document_card_heading,
    _esc,
    _nav,
    _object_type_label,
    _page,
    _task_links,
)
from src.operations_console_v1 import ConsoleError, OperationsConsole, PRE_REVIEW_BLOCKED
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError

CURATION_BLOCKER_LABELS = {
    "review_work_incomplete": (
        "Nog niet alle voorgestelde passages hebben een definitief reviewbesluit."
    ),
    "source_passage_review_incomplete": (
        "Nog niet alle inhoudelijke bronpassages zijn definitief afgehandeld."
    ),
    "review_disposition_inconsistent": (
        "De reviewuitkomst en de vastgelegde passage-afhandeling zijn niet consistent."
    ),
    "review_repair_incomplete": "Er staat nog een inhoudelijke correctie open.",
    "decision_graph_review_incomplete": "De beslisboom wacht op een definitieve graafbeoordeling.",
    "decision_graph_missing": "De beslisboom moet nog worden opgebouwd.",
    "required_policy_review_missing": "Een volgens het reviewbeleid vereiste beoordeling ontbreekt.",
    "archived_required_review_unfilled": "De beoordeling van een gearchiveerde reviewer moet opnieuw worden toegewezen.",
}
REVIEW_RECOVERY_BLOCKERS = frozenset(
    {
        "review_work_incomplete",
        "object_tuple_required",
        "second_named_reviewer_required",
        "four_eyes_required",
        "prepublication_schema_invalid",
    }
)


def _blocker_message(code: str) -> str:
    return (
        CURATION_BLOCKER_LABELS.get(code)
        or BLOCKER_LABELS.get(code)
        or ERROR_COPY.get(code)
        or "Publiceren is nog niet beschikbaar. De verantwoordelijke beheerder moet deze blokkade onderzoeken."
    )


def _blocker_view(code: str, snapshot_id: str, *, rows=(), decision_tree: bool = False) -> dict[str, Any]:
    """Name the blocker and open its existing owner; retired repair links stay absent."""
    params = {"document": snapshot_id}
    path, label = None, None
    message = _blocker_message(code)
    source_blocker = code in {"source_passage_review_incomplete", "source_formation_incomplete"}
    if source_blocker and not decision_tree:
        path, label = "/tree", "Bekijk bewijs en downloads"
    elif source_blocker or code in {"pre_review_processing_incomplete", "decision_graph_missing"}:
        path, label = "/source-selection", "Open Vorming"
    elif code == "decision_graph_review_incomplete":
        path, label = "/review/decision-graph", "Open graafbeoordeling"
    elif code in {"required_policy_review_missing", "archived_required_review_unfilled"}:
        path, label = "/review/policy", "Open reviewbeleid"
    elif code in REVIEW_RECOVERY_BLOCKERS:
        path, label = "/review", "Open Review"
        row = next((row for row in rows if code in row.get("blockers", ())), {})
        if row.get("review_stage") == "second_review":
            message = "Een onafhankelijke tweede beoordeling staat nog open."
            params.update(object=row["object_id"], task="second_review")
        elif row.get("review_stage") == "first_review":
            message = "De eerste beoordeling staat nog open."
            params["object"] = row["object_id"]
    return {
        "code": code,
        "message": message,
        "recovery_href": f"{path}?{urlencode(params)}" if path else None,
        "recovery_label": label,
    }


def publish_readiness_view(
    *,
    snapshot_id: str,
    envelope_state: str,
    decision_tree: bool = False,
    considered: dict[str, Any],
) -> dict[str, Any]:
    """Build one auditable server-side model from the Slice 4 readiness result."""
    blocker_codes = list(considered.get("blockers") or [])
    curation_codes = list(considered.get("curation_blockers") or [])
    technical_codes = list(considered.get("technical_blockers") or [])
    rows = considered.get("object_readiness")
    graph_open = decision_tree and any(code.startswith("decision_graph_") for code in blocker_codes)
    approved = None if rows is None else [
        row for row in rows if not graph_open and is_definitively_approved(row) and not row.get("blockers")
    ]

    # Graceful fail-closed fallback for an older/error result. Normal production
    # flow carries all Slice 4 fields and therefore never needs this fallback.
    if "technical_ready" not in considered:
        technical_codes = technical_codes or blocker_codes
    technical_ready = bool(considered.get("technical_ready", False))
    curation_ready = bool(considered.get("curation_ready", not curation_codes))
    publication_ready = bool(
        considered.get("publication_ready", considered.get("publish_allowed", False))
    )

    published = (
        str(considered.get("state") or envelope_state) == "published"
        or "already_published" in technical_codes
        or "already_published" in blocker_codes
    )
    if published:
        overall_state = "published"
    elif publication_ready:
        overall_state = "ready"
    else:
        overall_state = "blocked"

    return {
        "snapshot_id": snapshot_id,
        "overall_state": overall_state,
        "publication_ready": publication_ready and not published,
        "publish_form_allowed": publication_ready and not published,
        "publishable_object_count": int(considered.get("publishable_object_count") or 0),
        "four_eyes_advice_count": int(considered.get("four_eyes_advice_count") or 0),
        "blocker_codes": blocker_codes,
        "curation_ready": curation_ready,
        "curation_blocker_codes": curation_codes,
        "curation_blockers": [_blocker_view(code, snapshot_id, rows=rows or (), decision_tree=decision_tree) for code in curation_codes],
        "unresolved_review_object_count": int(
            considered.get("unresolved_review_object_count") or 0
        ),
        "unresolved_source_passage_count": int(
            considered.get("unresolved_source_passage_count") or 0
        ),
        "technical_ready": technical_ready,
        "technical_blocker_codes": technical_codes,
        "technical_blockers": [_blocker_view(code, snapshot_id, rows=rows or (), decision_tree=decision_tree) for code in technical_codes],
        "approved_objects": approved,
        "object_readiness": [
            _object_readiness_view(row, snapshot_id, decision_tree=decision_tree)
            for row in rows or [] if row.get("blockers")
        ],
    }


def _object_readiness_view(row: dict[str, Any], snapshot_id: str, *, decision_tree: bool) -> dict[str, Any]:
    priority = ("review_disposition_inconsistent", "review_repair_incomplete",
                "review_work_incomplete", "source_passage_review_incomplete")
    code = next((code for code in priority if code in row["blockers"]), row["blockers"][0])
    reason = _blocker_view(code, snapshot_id, rows=(row,), decision_tree=decision_tree)
    if code == "source_passage_review_incomplete" and row.get("source_closure") == "waiting_on_target":
        reason["message"] = "Deze bronpassage wacht op een definitief beoordeeld kennisobject."
    return {**row, "reason": reason}


def _assigned_review_href(href: str) -> bool:
    """Review routes for a named reviewer; the policy route redirects publishers to reviewer replacement."""
    return href.startswith(("/review?", "/review/")) and not href.startswith("/review/policy?")


def _object_readiness_list(view: dict[str, Any], *, can_review: bool) -> str:
    rows: list[str] = []
    for row in view.get("object_readiness") or []:
        reason = row["reason"]
        href = reason.get("recovery_href")
        recovery = (f' <a class="btn-secondary" href="{_esc(href)}">{_esc(reason["recovery_label"])}</a>'
                    if href and (can_review or not _assigned_review_href(href)) else "")
        state = row.get("state") or "Bronpassage"
        text = row.get("text") or "Passage zonder afzonderlijke tekst"
        rows.append(f'<li data-readiness-object="{_esc(row["object_id"])}" '
            f'data-ko-state="{_esc(row.get("state") or "")}" data-blocker-code="{_esc(reason["code"])}">'
            f'<p class="publication-passage-text"><strong>{_esc(text)}</strong></p>'
            f'<p class="publication-passage-state">{_esc(state)}</p>'
            f'<div class="publication-next-step"><p>{_esc(reason["message"])}</p>{recovery}</div></li>')
    if not rows:
        return ""
    return ('<section class="section" data-object-readiness><h3>Wat staat nog open per passage?</h3>'
            '<ul class="stack">' + "".join(rows) + '</ul></section>')


_OBJECT_RELEASE_ERRORS = {
    "object_replacement_lineage_missing": "De gekozen versie is geen vastgelegde opvolger van de actieve versie.",
    "object_replacement_depends_on_predecessor": "De opvolger heeft de actieve voorganger nog nodig als context.",
    "canonical_expected_release_changed": "De verwachte voorganger is niet meer actief. Open Publiceren opnieuw.",
    "object_release_selection_changed": "De versie of het vrijgavepakket is veranderd. Open de bevestiging opnieuw.",
    "object_release_readiness_failed": "De actuele review is nog niet rond. Laat de toegewezen reviewer het kennisobject controleren.",
    "object_release_source_integrity_failed": "Metis kon de originele bron niet verifiëren. Controleer de bronopslag in Inzicht.",
    "object_release_source_package_missing": "De bron mist herkomst of gebruiksrechten. Laat de beheerder de bronregistratie aanvullen.",
    "object_release_reviewed_context_missing": "Er ontbreekt beoordeelde context of een vastgelegde keuze over onderbouwing. Ga terug naar Review.",
    "object_release_dependency_unavailable": "Een gekoppelde kennisobjectversie is niet actief in het gekozen kanaal.",
    "object_release_package_incomplete": "Voor deze passage ontbreekt een zelfstandig vrijgavepakket.",
    "canonical_active_release_scope_conflict": "Dit document heeft al een actieve publicatie in de andere publicatievorm.",
    "canonical_object_release_already_exists": "Dit kennisobject is al vrijgegeven. Bekijk de actuele stand in Publiceren.",
    "canonical_confirmation_conflict": "Deze bevestiging is al gebruikt voor een andere selectie.",
}


def _object_release_error(code: str, fallback: str) -> str:
    error, _, dependent = code.partition(":")
    if error == "canonical_object_replacement_dependency":
        return f"Vrijgave {dependent} heeft deze versie nodig. Vervanging is geblokkeerd."
    return _OBJECT_RELEASE_ERRORS.get(code, fallback)


def _object_release_href(snapshot_id: str, object_id: str = "", expected_release_id: str = "") -> str:
    query = {"document": snapshot_id}
    if object_id:
        query["confirm_object"] = object_id
    if expected_release_id:
        query["expected_release_id"] = expected_release_id
    return "/publish?" + urlencode(query, quote_via=quote)


def _object_release_form(selection: dict[str, str], label: str) -> str:
    fields = "".join(
        f'<input type="hidden" name="{_esc(name)}" value="{_esc(value)}">'
        for name, value in selection.items()
    )
    return (f'<form method="post" action="/publish/knowledge-object">{fields}'
            f'<button type="submit" class="btn-primary">{_esc(label)}</button></form>')


def _replacement_picker(view: dict[str, Any], selection: dict[str, str]) -> str:
    candidates = view.get("replacement_candidates") or []
    if not candidates or selection.get("expected_release_id"):
        return ""
    options = "".join(
        f'<option value="{_esc(row["release_id"])}">{_esc(row["label"])}</option>'
        for row in candidates
    )
    return (
        '<details class="section"><summary>Een actieve versie vervangen</summary>'
        '<form method="get" action="/publish" class="stack">'
        f'<input type="hidden" name="document" value="{_esc(selection["snapshot_id"])}">'
        f'<input type="hidden" name="confirm_object" value="{_esc(selection["object_id"])}">'
        '<label>Actieve versie uit een eerdere bronversie'
        '<select name="expected_release_id" required><option value="">Kies de voorganger</option>'
        f'{options}</select></label>'
        '<button class="btn-secondary" type="submit">Controleer vervanging</button>'
        '</form></details>'
    )


def _object_release_confirmation(view: dict[str, Any]) -> str:
    preview = view.get("object_release_preview")
    if preview is None:
        return ""
    if preview.get("error"):
        message = _object_release_error(
            preview["error"], "Controleer de actuele review, gekoppelde context en herkomstgegevens."
        )
        return ('<section id="ko-publicatie" class="section"><h3>Vrijgave niet beschikbaar</h3>'
                f'<p role="status">{_esc(message)}</p></section>')
    selection, source = preview["selection"], preview["source"]
    context = preview["release_context"]
    evidence = ("Onderbouwing is tijdens Review als niet van toepassing vastgelegd."
                if context["supporting_evidence_not_applicable"]
                else "De vrijgave bevat de beoordeelde context en onderbouwing.")
    cancel = _object_release_href(selection["snapshot_id"])
    excerpts = [*context["literal"], *context["source_bound"].get("entries", [])]
    excerpts_html = "".join(f'<li>{_esc(entry["text"])}</li>' for entry in excerpts if entry.get("text"))
    details = (
        '<details class="section"><summary>Bron en context</summary>'
        f'<p>Bronhash <span style="overflow-wrap:anywhere">{_esc(source["source_sha256"])}</span></p>'
        + (f"<ul>{excerpts_html}</ul>" if excerpts_html else "")
        + '</details>'
    )
    predecessor = preview.get("predecessor")
    heading = "Vervanging bevestigen" if predecessor else "Vrijgave bevestigen"
    current = ""
    if predecessor:
        current = (
            f'<h4>Actieve voorganger · KO-versie {_esc(predecessor["object_version"])}</h4>'
            f'<p>{_esc(_object_type_label(predecessor["object_type"]))} · '
            f'Bronversie {_esc(predecessor["source_version"])}</p>'
            f'<p class="publication-passage-text">{_esc(predecessor["text"])}</p>'
            '<h4>Goedgekeurde opvolger</h4>'
            f'<p>{_esc(_object_type_label(preview["object_type"]))} · '
            f'Bronversie {_esc(preview["source_version"])}</p>'
        )
    return (
        f'<section id="ko-publicatie" class="section"><h3>{heading}</h3>{current}'
        f'<p class="publication-passage-text">{_esc(preview["text"])}</p>'
        f'<p>KO-versie {_esc(selection["object_version"])} · {_channel_label(selection["channel"])}</p>'
        f'<p>Bronregistratie {_esc(source["persistent_id"])} · {_esc(source["author"])}'
        f' · {_esc(source["license"])}</p><p>{evidence}</p>{details}'
        + _object_release_form(selection, "Vervang dit kennisobject" if predecessor else "Geef dit kennisobject vrij")
        + _replacement_picker(view, selection)
        + f'<p><a href="{_esc(cancel)}">Annuleren</a></p></section>'
    )


def _channel_label(channel: str) -> str:
    return "Productie" if channel == PRODUCTION_OBJECT_CHANNEL else "Intern testkanaal"


def _bundle_setup(view: dict[str, Any]) -> str:
    if not view.get("object_release_enabled"):
        return ""
    snapshot_id = view["snapshot_id"]
    active_ids = {row["object_id"] for row in view.get("active_object_cards", [])}
    blocked_ids = {row["object_id"] for row in view.get("object_readiness", [])}
    unavailable = active_ids | blocked_ids | view.get("bundle_conflicts", set())
    candidates = [row for row in view.get("approved_objects") or [] if row["object_id"] not in unavailable]
    if not view.get("bundle_setup"):
        if not candidates or view.get("object_release_preview"):
            return ""
        href = "/publish?" + urlencode({"document": snapshot_id, "bundle": "1"})
        return f'<p><a class="btn-secondary" href="{_esc(href)}">Documentbundel samenstellen</a></p>'
    options = "".join(
        '<li><label class="check">'
        f'<input type="checkbox" name="object_ids" value="{_esc(row["object_id"])}">'
        f'<span>{_esc(row["text"] or row["object_id"])}<br>'
        f'<small>KO-versie {_esc(row["object_version"])}</small></span></label></li>'
        for row in candidates
    )
    form = (
        '<form method="post" action="/publish/knowledge-object/bundle" class="stack">'
        f'<input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">'
        '<fieldset class="publication-bundle-selection"><legend>Kies de kennisobjecten</legend><ul class="stack">'
        f'{options}</ul></fieldset>'
        '<button type="submit" class="btn-primary">Controleer de bundel</button></form>'
        if options else '<p>Er zijn geen kennisobjecten beschikbaar voor deze bundel.</p>'
    )
    return ('<section class="section"><h3>Documentbundel samenstellen</h3>' + form
            + f'<p><a href="{_esc(_object_release_href(snapshot_id))}">Terug naar losse vrijgave</a></p></section>')


def _bundle_confirm_form(selection: str, label: str) -> str:
    return (
        '<form method="post" action="/publish/knowledge-object/bundle">'
        f'<input type="hidden" name="confirmation" value="{_esc(selection)}">'
        f'<button type="submit" class="btn-primary">{_esc(label)}</button></form>'
    )


def _approved_objects(view: dict[str, Any]) -> str:
    approved = view.get("approved_objects")
    if approved is None or view.get("bundle_setup") or view["overall_state"] not in {"ready", "blocked"}:
        return ""
    confirmation = view.get("object_release_preview") or {}
    if len(approved) == 1 and confirmation.get("selection"):
        return ""
    rows = []
    active_by_object = {row["object_id"]: row["release_id"] for row in view.get("active_object_cards", [])}
    for row in approved:
        text = row["text"] or "Kennisobject zonder afzonderlijke tekst"
        kind = _object_type_label(row["object_type"])
        key = (row["object_id"], row["object_version"])
        if key in view.get("object_releases", {}):
            continue
        action = ""
        if view.get("object_release_enabled"):
            expected = active_by_object.get(row["object_id"], "")
            href = _object_release_href(view["snapshot_id"], row["object_id"], expected)
            label = "Controleer vervanging" if expected else "Controleer vrijgave"
            action = f'<p><a href="{_esc(href)}" aria-label="{label} van {_esc(text)}">{label}</a></p>'
        rows.append(f'<li data-publish-object="{_esc(row["object_id"])}" '
                    f'data-object-version="{_esc(row["object_version"])}">'
                    f'<p class="publication-passage-text">{_esc(text)}</p>'
                    f'<p class="publication-passage-state">{_esc(kind)} · KO-versie {_esc(row["object_version"])}</p>{action}</li>')
    if approved and not rows:
        return ""
    body = '<ul>' + "".join(rows) + '</ul>' if rows else '<p>Voor deze documentversie zijn er nog geen definitief goedgekeurde kennisobjecten.</p>'
    return '<section class="section" data-approved-objects><h3>Goedgekeurde kennisobjecten</h3>' + body + '</section>'


def _active_objects(view: dict[str, Any]) -> str:
    cards = view.get("active_object_cards") or []
    snapshot_id = view["snapshot_id"]
    rows = []
    shown_bundles = set()
    for row in cards:
        fields = {"snapshot_id": snapshot_id, "object_id": row["object_id"],
                  "object_version": row["object_version"], "release_id": row["release_id"]}
        hidden = "".join(f'<input type="hidden" name="{key}" value="{_esc(value)}">'
                         for key, value in fields.items())
        proof = "/inzicht/document/publicatiebewijs?" + urlencode({"document": snapshot_id, "release": row["release_id"]})
        bundle_id = row.get("bundle_id")
        bundle_link = ""
        if bundle_id and bundle_id not in shown_bundles:
            shown_bundles.add(bundle_id)
            href = "/inzicht/document/publicatiebewijs?" + urlencode({"document": snapshot_id, "bundle": bundle_id})
            bundle_link = f'<p><a href="{_esc(href)}">Bundelbewijs (JSON)</a></p>'
        rows.append(
            '<li data-ko-release-active>'
            f'<p class="publication-passage-text">{_esc(row["text"] or row["object_id"])}</p>'
            f'<p>KO-versie {_esc(row["object_version"])} · {_channel_label(view["object_release_channel"])}</p>'
            f'<p><a href="{_esc(proof)}">Publicatiebewijs (JSON)</a></p>{bundle_link}'
            '<details><summary>Kennisobject intrekken</summary>'
            f'<form class="stack" method="post" action="/publish/knowledge-object/withdraw">{hidden}'
            '<label>Reden voor intrekking <textarea name="reason" maxlength="2048" required></textarea></label>'
            '<label class="check"><input type="checkbox" name="confirmed" value="yes" required>'
            ' Ik bevestig intrekking van deze kennisobjectversie.</label>'
            '<button type="submit" class="btn-secondary">Trek dit kennisobject in</button></form></details></li>'
        )
    active = '<h3>Actieve kennisobjecten</h3><ul>' + "".join(rows) + '</ul>' if rows else ""
    history = []
    for row in view.get("historical_object_cards") or []:
        href = "/inzicht/document/publicatiebewijs?" + urlencode({"document": snapshot_id, "release": row["release_id"]})
        history.append(
            f'<li><p>{_esc(row["text"] or row["release_id"])}</p>'
            f'<p>{_esc(row["status"])} · KO-versie {_esc(row["object_version"])}</p>'
            f'<p><a href="{_esc(href)}">Publicatiebewijs (JSON)</a></p></li>'
        )
    previous = ('<details><summary>Eerdere kennisobjectvrijgaven</summary><ul>'
                + "".join(history) + '</ul></details>') if history else ""
    return '<section class="section" id="bewijs">' + active + previous + '</section>' if active or previous else ""


def _blocker_list(items: list[dict[str, Any]], *, can_review: bool) -> str:
    rows: list[str] = []
    for item in items:
        recovery = ""
        href = item.get("recovery_href")
        if href and (can_review or not _assigned_review_href(href)):
            recovery = f' <a class="btn-secondary" href="{_esc(href)}">{_esc(item["recovery_label"])}</a>'
        rows.append(
            f'<li data-blocker-code="{_esc(item["code"])}">'
            f'<span>{_esc(item["message"])}</span>{recovery}</li>'
        )
    return f'<ul class="stack">{"".join(rows)}</ul>' if rows else ""


UNCHECKED_STATE = "unchecked"
UNCHECKED_LABEL = "volledigheid nog niet gecontroleerd"


def unchecked_publish_view(*, snapshot_id: str) -> dict[str, Any]:
    """Compacte overzichtskaart zonder actueel gereedheidsbewijs.

    Het overzicht MAG NIET per document de volledige gereedheidscontrole
    draaien (D-PERF-1). Zonder dat bewijs MOET de kaart dit eerlijk tonen en
    NOOIT een publicatieformulier of een gereed-status bevatten.
    """
    return {
        "snapshot_id": snapshot_id,
        "overall_state": UNCHECKED_STATE,
        "publication_ready": False,
        "publish_form_allowed": False,
        "publishable_object_count": 0,
        "blocker_codes": [],
        "curation_ready": False,
        "curation_blocker_codes": [],
        "curation_blockers": [],
        "unresolved_review_object_count": 0,
        "unresolved_source_passage_count": 0,
        "technical_ready": False,
        "technical_blocker_codes": [],
        "technical_blockers": [],
    }


def _render_four_eyes_advice(view: dict[str, Any]) -> str:
    count = view.get("four_eyes_advice_count", 0)
    if not count:
        return ""
    noun = "passage" if count == 1 else "passages"
    return f'<p data-four-eyes-advice>Advies vier ogen niet gevolgd: {count} {noun}</p>'


def _render_publish_state(view: dict[str, Any], *, can_review: bool = False) -> str:
    if view["overall_state"] == UNCHECKED_STATE:
        href = f"/publish?document={quote(str(view['snapshot_id']), safe='')}"
        return (
            f'<div class="banner warn" data-publication-state="{UNCHECKED_STATE}">'
            f"Status: {UNCHECKED_LABEL}.</div>"
            f'<p><a class="btn-secondary" href="{_esc(href)}">Bekijk kennisobjecten</a></p>'
        )
    historical = {
        "withdrawn": "Ingetrokken. Deze versie is niet beschikbaar via de API.",
        "superseded": "Vervangen door een opvolgende publicatie. Deze versie is historisch.",
        "inactive": "Historisch gepubliceerd. Deze versie is niet actief beschikbaar via de API.",
        "authority_unavailable": "De actuele publicatiestatus kon niet worden gelezen. Ververs deze pagina voordat je een actie uitvoert.",
    }
    if view["overall_state"] in historical:
        return (
            f'<div class="banner warn" data-publication-state="{_esc(view["overall_state"])}">'
            f'{_esc(historical[view["overall_state"]])}</div>'
        )
    if view["overall_state"] == "published":
        banner = (
            '<div class="banner ok" data-publication-state="published">'
            "Gepubliceerd.</div>"
        )
        if not view.get("withdraw_release_id"):
            return banner
        return banner + f'''
          <form method="post" action="/publish/document-release/withdraw" class="stack" data-withdraw-form>
            <input type="hidden" name="snapshot_id" value="{_esc(view['snapshot_id'])}">
            <input type="hidden" name="expected_release_id" value="{_esc(view['withdraw_release_id'])}">
            <label>Reden voor intrekking <textarea name="reason" required></textarea></label>
            <label class="check"><input type="checkbox" name="withdraw_confirmed" value="yes" required>
              Ik bevestig intrekking van deze publicatie. Een oudere versie wordt niet opnieuw actief.</label>
            <button type="submit" class="btn-secondary">Trek publicatie in</button>
          </form>
        '''

    if view.get("object_releases"):
        active = ('<p data-publication-state="object-released">'
                  'De vrijgegeven kennisobjecten zijn beschikbaar via de Product API.</p>')
        if view.get("bundle_setup"):
            active += _object_readiness_list(view, can_review=can_review)
        return active
    if view["publish_form_allowed"]:
        if view.get("object_release_enabled"):
            return ""
        graph_revision = view.get("graph_release_revision")
        if view.get("object_mode") and not graph_revision:
            return ""
        count = int(view["publishable_object_count"])
        noun = "kennisobject" if count == 1 else "kennisobjecten"
        reviewed = "gereviewd" if count == 1 else "gereviewde"
        return f'''
          <div class="banner ok" data-publication-state="ready">Klaar om te publiceren: {count} {reviewed} {noun}. Review en technische controles zijn afgerond.</div>
          <form method="post" action="/publish/document-release" class="stack" data-publish-form>
            <input type="hidden" name="snapshot_id" value="{_esc(view['snapshot_id'])}">
            {f'<input type="hidden" name="expected_document_revision" value="{_esc(graph_revision)}">' if graph_revision else ""}
            <label class="check"><input type="checkbox" name="publish_confirmed" value="yes" required>
              Ik bevestig publicatie van deze gereviewde kennisobjecten.</label>
            <button type="submit">{"Publiceer beslisboom" if graph_revision else "Publiceer document"}</button>
          </form>
        '''

    sections: list[str] = []
    if not view["curation_ready"]:
        counts: list[str] = []
        unresolved_review = int(view["unresolved_review_object_count"])
        unresolved_source = int(view["unresolved_source_passage_count"])
        if unresolved_review:
            counts.append(
                f"Nog {unresolved_review} kandidaatobject(en) zonder definitief reviewbesluit."
            )
        if unresolved_source:
            counts.append(
                f"Nog {unresolved_source} inhoudelijke bronpassage(s) zonder definitieve afhandeling."
            )
        count_html = "".join(f'<p class="muted">{_esc(row)}</p>' for row in counts)
        sections.append(
            '<section class="section" data-readiness-category="curation">'
            "<h3>Review en inhoud</h3>"
            f"{count_html}{_blocker_list(view['curation_blockers'], can_review=can_review)}"
            "</section>"
        )

    if not view["technical_ready"]:
        sections.append(
            '<section class="section" data-readiness-category="technical">'
            '<h3>Publicatie nog niet beschikbaar</h3>'
            + _blocker_list(view["technical_blockers"], can_review=can_review)
            + ('<p>Onderzoek technische blokkades in Inzicht.</p>'
               if any(not item.get("recovery_href") for item in view["technical_blockers"]) else '')
            + '</section>'
        )

    delegated = not can_review and any(
        _assigned_review_href(item.get("recovery_href") or "")
        for item in view["curation_blockers"] + view["technical_blockers"]
        + [row["reason"] for row in view.get("object_readiness") or []]
    )
    blocked_message = (
        "Publicatie van het hele document wacht op de onderstaande punten."
        if view.get("object_release_enabled")
        else "Publicatie is nog geblokkeerd. Rond onderstaande punten af."
    )
    return (
        f'<div class="banner warn" data-publication-state="blocked">{blocked_message}</div>'
        + _object_readiness_list(view, can_review=can_review)
        + f'<div class="sections" data-publication-readiness>{"".join(sections)}</div>'
        + ('<p class="muted">Taak voor een toegewezen reviewer.</p>' if delegated else '')
    )


def _publisher_account(console: OperationsConsole, request: Request) -> dict[str, Any]:
    token = request.cookies.get(COOKIE)
    try:
        account = console.session_account(token)
    except ConsoleError as exc:
        raise ConsoleError("not_authenticated") from exc
    if "publisher" not in (account.get("roles") or []):
        raise ConsoleError("publisher_role_required")
    return account


def _withdrawal_retry_form(snapshot_id: str, release_id: str, reason: str) -> str:
    return f'''
      <form method="post" action="/publish/document-release/withdraw">
        <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
        <input type="hidden" name="expected_release_id" value="{_esc(release_id)}">
        <input type="hidden" name="reason" value="{_esc(reason)}">
        <input type="hidden" name="withdraw_confirmed" value="yes">
        <button type="submit">Controleer en voltooi dezelfde intrekking</button>
      </form>
    '''


_RELEASE_DISPLAY = {
    "published": "published", "withdrawn": "Ingetrokken", "superseded": "Vervangen",
    "inactive": "Niet actief", "authority_unavailable": "Publicatiestatus onbekend",
    UNCHECKED_STATE: UNCHECKED_LABEL,
}


def _apply_release_state(console: OperationsConsole, envelope: dict[str, Any], view: dict[str, Any]) -> None:
    """Opgeslagen release-autoriteit; leest NOOIT objecten of bronblokken."""
    if isinstance(console, DurablePublicationConsole) and isinstance(
        console.canonical_publication_store, PostgresCanonicalPublicationStore,
    ):
        try:
            summary = console.publication_summaries([str(envelope["snapshot_id"])])[str(envelope["snapshot_id"])]
            if summary.get("release_id"):
                if summary["serving_status"] == "active":
                    view["overall_state"] = "published"
                    if summary.get("logical_document_id"):
                        view["withdraw_release_id"] = summary["release_id"]
                else:
                    state = summary["release_status"]
                    view["overall_state"] = state if state in {"withdrawn", "superseded"} else "inactive"
        except (ConsoleError, CanonicalPublicationStoreError) as exc:
            from src.request_diagnostics_v1 import note_handled_exception
            note_handled_exception(exc)
            view["overall_state"] = "authority_unavailable"


def _card(envelope: dict[str, Any], view: dict[str, Any], display_status: str, *, can_review: bool = False) -> str:
    proof = ""
    if not (view.get("object_releases") or view.get("historical_object_cards") or view.get("bundle_setup")):
        snapshot = quote(str(envelope["snapshot_id"]), safe="")
        anchor = ' id="bewijs"' if view.get("selected_document") else ""
        proof = f'<p{anchor}><a href="/inzicht/document/publicatiebewijs?document={snapshot}">Publicatiebewijs (JSON)</a></p>'
    return f'''
                <article class="doc-card" data-publish-document="{_esc(envelope['snapshot_id'])}">
                  {_document_card_heading({**envelope, "status": display_status, "meaningful_status": display_status,
                                           # The state line below already names it and carries the action.
                                           "status_shown_below": view["overall_state"] == UNCHECKED_STATE})}
                  {_object_release_confirmation(view)}
                  {_bundle_setup(view)}
                  {_approved_objects(view)}
                  {_active_objects(view)}
                  {_render_publish_state(view, can_review=can_review)}
                  {_render_four_eyes_advice(view)}
                  {proof}
                </article>
                '''


def _compact_card(console: OperationsConsole, envelope: dict[str, Any]) -> str:
    """Overzichtskaart uit opgeslagen envelope- en releasestatus (D-PERF-1).

    MAG NIET ``consider_publish``/``publication_readiness`` of bronreconstructie
    aanroepen. Alleen opgeslagen canonieke releasestatus toont publicatie;
    zonder release blijft volledigheid ongecontroleerd.
    """
    snapshot_id = str(envelope["snapshot_id"])
    view = unchecked_publish_view(snapshot_id=snapshot_id)
    _apply_release_state(console, envelope, view)
    return _card(envelope, view, _RELEASE_DISPLAY[view["overall_state"]])


def dashboard_publication_actions(console, account, documents):
    """Offer the existing publisher action only for a currently ready open revision."""
    if "publisher" not in account["roles"]:
        return [], False
    candidates = [row for row in documents if row["publication_eligibility"] != PRE_REVIEW_BLOCKED]
    summaries = console.publication_summaries([row["snapshot_id"] for row in candidates])
    actions = []
    incomplete = False
    for row in candidates:
        snapshot_id = row["snapshot_id"]
        if summaries[snapshot_id].get("release_id"):
            continue
        try:
            readiness = console.consider_publish(actor_id=account["account_id"], snapshot_id=snapshot_id)
        except (ConsoleError, WorkflowDocumentStoreError) as exc:
            note_handled_error(getattr(exc, "code", None) or str(exc))
            incomplete = True
            continue
        if READINESS_AUTHORITY_UNAVAILABLE in readiness.get("blockers", ()):
            incomplete = True
        ready = readiness.get("publication_ready") is True
        label = "Publicatie afronden"
        if getattr(console, "object_release_sources", None) and row["class"] != "beslisboom":
            approved = [obj for obj in readiness.get("object_readiness", [])
                        if is_definitively_approved(obj) and not obj.get("blockers")]
            ready = False
            if approved:
                try:
                    store = console.canonical_publication_store
                    active = store.active_object_releases(snapshot_id, channel=console.object_release_channel)
                    used = store.object_release_conflicts([obj["object_id"] for obj in approved])
                except CanonicalPublicationStoreError as exc:
                    note_handled_error(str(exc))
                    incomplete = True
                    continue
                active_ids = {oid for oid, _ in active}
                ready = any((obj["object_id"], obj["object_version"]) not in active
                            and (obj["object_id"] not in used or obj["object_id"] in active_ids)
                            for obj in approved)
            label = "Bekijk goedgekeurde kennisobjecten"
        if ready:
            actions.append({
                "title": row["title"], "version": row["version"],
                "href": "/publish?" + urlencode({"document": snapshot_id}),
                "label": label,
            })
    return actions, incomplete


def active_publications_page(console, account):
    """Read-only catalog over the same active registry metadata as Mijn werk."""
    headers = {"Cache-Control": "no-store"}
    status = 200
    try:
        catalog = console.canonical_publication_store.active_publication_catalog()
    except CanonicalPublicationStoreError as exc:
        note_handled_error(str(exc))
        content = '<p class="banner warn" role="status">Actieve publicaties zijn tijdelijk niet beschikbaar.</p>'
        status = 503
    else:
        try:
            documents = {row["snapshot_id"]: row for row in console.list_document_cards()} if catalog else {}
        except ConsoleError as exc:
            note_handled_error(exc.code)
            documents = {}
        rows = []
        for release in catalog:
            snapshot_id = release["snapshot_id"]
            document = documents.get(snapshot_id)
            title = document["title"] if document else "Publicatie " + release["release_version"]
            source = f'<p class="muted">Bronversie {_esc(document["version"])}</p>' if document else ""
            link = ""
            if document and "publisher" in account["roles"]:
                href = "/publish?" + urlencode({"document": snapshot_id})
                link = f'<p><a href="{_esc(href)}">Bekijk publicatie</a></p>'
            rows.append(
                '<article class="doc-card">'
                f'<h2>{_esc(title)}</h2>{source}'
                f'<p>Actieve kennisobjecten <strong>{release["object_count"]}</strong></p>'
                f'<p class="muted">Gepubliceerd op {_esc(release["published_at"][:10])}</p>'
                f'{link}</article>'
            )
        content = '<div class="doc-list">' + "".join(rows) + '</div>' if rows else '<p>Er zijn geen actieve publicaties.</p>'
    return HTMLResponse(_page(
        _nav(account) + '<section class="room"><h1>Actieve publicaties</h1>'
        '<p><a href="/">Terug naar Mijn werk</a></p>' + content + '</section>',
        title="Actieve publicaties — Metis",
    ), status_code=status, headers=headers)


def install_publish_readiness_ui(app: FastAPI, console: OperationsConsole, *, trusted_origin=None) -> None:
    """Present scoped publication actions and version-bound withdrawal."""
    if getattr(app.state, "publish_readiness_ui_v1", False):
        return

    if any(getattr(route, "path", None) == "/publish" and "GET" in (getattr(route, "methods", None) or ())
           for route in app.router.routes):
        raise RuntimeError("publish_get_route_already_registered")

    @app.get("/publish", response_class=HTMLResponse)
    def publish_get(request: Request, document: str = "", confirm_object: str = "", expected_release_id: str = "",
                    bundle: bool = False) -> str:
        with diagnostic_phase("publish_document" if document else "publish_overview"):
            return publish_page(request, document, confirm_object, expected_release_id, bundle)

    def publish_page(request: Request, document: str, confirm_object: str, expected_release_id: str,
                     bundle: bool) -> str:
        account = _publisher_account(console, request)
        rows: list[str] = []
        other_rows: list[str] = []
        documents = console.list_document_cards()
        # One canonical metadata read for the complete overview. Failure remains
        # visible as unknown on each card, never a fictional readiness result.
        try:
            console.publication_summaries([str(e["snapshot_id"]) for e in documents])
        except ConsoleError:
            pass  # _apply_release_state renders the existing explicit unknown state
        for envelope in documents:
            if str(envelope["snapshot_id"]) != document:
                other_rows.append(_compact_card(console, envelope))
                continue
            try:
                with diagnostic_phase("publish_check"):
                    considered = console.consider_publish(
                        actor_id=account["account_id"],
                        snapshot_id=envelope["snapshot_id"],
                    )
            except ConsoleError as exc:
                considered = {
                    "state": envelope.get("state"),
                    "publish_allowed": False,
                    "publication_ready": False,
                    "technical_ready": False,
                    "technical_blockers": [exc.code],
                    "curation_ready": True,
                    "curation_blockers": [],
                    "blockers": [exc.code],
                    "publishable_object_count": 0,
                }
            view = publish_readiness_view(
                snapshot_id=str(envelope["snapshot_id"]),
                envelope_state=str(envelope.get("state") or ""),
                considered=considered,
                decision_tree=envelope["class"] == "beslisboom",
            )
            view["selected_document"] = True
            _apply_release_state(console, envelope, view)
            view["object_mode"] = bool(getattr(console, "object_release_sources", None))
            if view["object_mode"] and envelope["class"] == "beslisboom" and view["publish_form_allowed"]:
                header = console._envelope(document)
                if header.get("decision_graph"):
                    if "_document_inputs" in header:
                        header = console._tree_envelope(document, envelope=header)
                    view["graph_release_revision"] = document_release_confirmation(console, document, header)
            if view["object_mode"] and envelope["class"] != "beslisboom":
                from src.publication import object_release_v1
                try:
                    view["object_release_channel"] = console.object_release_channel
                    cards = console.canonical_publication_store.object_release_cards(
                        document, channel=console.object_release_channel,
                    )
                    active = [row for row in cards if row["status"] is None]
                    view["active_object_cards"] = active
                    view["historical_object_cards"] = [row for row in cards if row["status"] is not None]
                    view["object_releases"] = {
                        (row["object_id"], row["object_version"]): row["release_id"] for row in active
                    }
                    view["object_release_enabled"] = view["overall_state"] in {"ready", "blocked"}
                    view["bundle_setup"] = bundle
                    if bundle:
                        view["bundle_conflicts"] = console.canonical_publication_store.object_release_conflicts(
                            [row["object_id"] for row in view["approved_objects"] or []],
                        )
                    approved_ids = {row["object_id"] for row in view["approved_objects"] or []}
                    if not bundle and confirm_object in approved_ids and view["object_release_enabled"]:
                        if expected_release_id or not any(key[0] == confirm_object for key in view["object_releases"]):
                            view["object_release_preview"] = object_release_v1.preview(
                                console, actor_id=account["account_id"], snapshot_id=document,
                                object_id=confirm_object, expected_release_id=expected_release_id,
                            )
                            if not expected_release_id and envelope.get("replaces_snapshot_id"):
                                ancestors = object_release_v1.predecessor_snapshots(console, envelope)
                                active = console.canonical_publication_store.active_object_release_line(
                                    envelope["logical_document_id"], channel=console.object_release_channel,
                                )
                                view["replacement_candidates"] = [
                                    {**row, "label": (
                                        f'Bronversie {ancestors[row["snapshot_id"]]} · '
                                        f'KO-versie {row["object_version"]} · {(row["text"] or row["object_id"])[:100]}'
                                    )}
                                    for row in active if row["snapshot_id"] in ancestors
                                ]
                except (ConsoleError, CanonicalPublicationStoreError) as exc:
                    if confirm_object:
                        view["object_release_preview"] = {"error": getattr(exc, "code", str(exc))}
            display_status = _RELEASE_DISPLAY.get(view["overall_state"]) or derive_lifecycle_status(
                release_status="none", serving_status="inactive", readiness=considered,
            )["presentation_status"]
            can_review = ("reviewer" in account["roles"] and account["account_id"] in envelope["named_reviewers"])
            rows.append(_card(envelope, view, display_status, can_review=can_review))

        notice = ""
        if document and not rows:
            notice = (
                '<div class="banner warn" role="status">Dit document is niet beschikbaar.'
                '<div><a href="/publish">Terug naar Publicatieoverzicht</a></div></div>'
            )
        elif request.query_params.get("published") == "yes":
            notice = '<div class="banner ok">Publicatie voltooid.</div>'

        if rows and other_rows:
            rows.append('<details class="publication-other-documents"><summary>Andere documenten ('
                        + str(len(other_rows)) + ')</summary><div class="doc-list">'
                        + ''.join(other_rows) + '</div></details>')
        else:
            rows.extend(other_rows)

        return _page(
            f'''
            {_nav(account, "publish")}
            <section class="room publication-room">
              <h1>Publiceren</h1>
              {_task_links("publish")}
              {notice}
              <div class="doc-list">{"".join(rows) or '<p class="muted">Nog geen documenten. Een ingeleverd document verschijnt hier; publiceren kan zodra de review is afgerond.</p>'}</div>
            </section>
            '''
        )

    def same_origin(request: Request) -> bool:
        origin = trusted_origin or str(request.base_url)
        return request.headers.get("origin", "").strip().lower().rstrip("/") == str(origin).strip().lower().rstrip("/")

    def publish_object_post(
        request: Request,
        snapshot_id: str = Form(""),
        working_revision_id: str = Form(""),
        object_id: str = Form(""),
        object_version: str = Form(""),
        content_hash: str = Form(""),
        package_hash: str = Form(""),
        channel: str = Form(""),
        confirmation_id: str = Form(""),
        expected_release_id: str = Form(""),
    ) -> HTMLResponse:
        from src.publication import object_release_v1

        account = _publisher_account(console, request)
        if not same_origin(request):
            return HTMLResponse("Deze bevestiging moet vanuit Publiceren worden verstuurd.", status_code=403)
        selection = {
            "snapshot_id": snapshot_id, "working_revision_id": working_revision_id,
            "object_id": object_id, "object_version": object_version, "content_hash": content_hash,
            "package_hash": package_hash, "channel": channel, "confirmation_id": confirmation_id,
            **({"expected_release_id": expected_release_id} if expected_release_id else {}),
        }
        back = _object_release_href(snapshot_id)
        try:
            release_id = object_release_v1.publish(console, actor_id=account["account_id"], selection=selection)
        except ConsoleError as exc:
            if exc.code == "object_release_disabled":
                return HTMLResponse("Deze publicatieactie is hier niet beschikbaar.", status_code=404)
            if exc.code in {"canonical_postgres_read_failed", "canonical_postgres_write_failed"}:
                title = "Uitkomst niet bevestigd"
                detail = "Controleer Publiceren of verstuur dezelfde bevestiging opnieuw."
                retry = _object_release_form(selection, "Verstuur dezelfde bevestiging")
                status = 503
            else:
                title = "Kennisobject niet vervangen" if expected_release_id else "Kennisobject niet vrijgegeven"
                detail = _object_release_error(
                    exc.code, "Open Publiceren opnieuw en controleer de actuele versie en het vrijgavepakket."
                )
                retry = ""
                status = 409
            return HTMLResponse(_page(
                f'{_nav(account, "publish")}<section class="room"><h1>{title}</h1>'
                f'<p role="alert">{_esc(detail)}</p>{retry}<p><a href="{_esc(back)}">Naar Publiceren</a></p></section>'
            ), status_code=status)
        title = "Kennisobject vervangen" if expected_release_id else "Kennisobject vrijgegeven"
        return HTMLResponse(_page(
            f'{_nav(account, "publish")}<section class="room"><h1>{title}</h1>'
            f'<p class="banner ok" data-ko-release="{_esc(release_id)}">Beschikbaar via de Product API.</p>'
            f'<p><a href="{_esc(back)}">Naar Publiceren</a></p></section>'
        ))

    def bundle_post(
        request: Request,
        snapshot_id: str = Form(""),
        object_ids: list[str] | None = Form(None),
        confirmation: str | None = Form(None),
    ) -> HTMLResponse:
        from src.publication import object_bundle_v1

        account = _publisher_account(console, request)
        if not same_origin(request):
            return HTMLResponse("Open Publiceren om een documentbundel vrij te geven.", status_code=403)
        actor_id = account["account_id"]
        selection = None
        try:
            if confirmation is not None:
                try:
                    selection = json.loads(confirmation)
                except (ValueError, RecursionError) as exc:
                    raise ConsoleError("object_bundle_selection_invalid") from exc
                bundle_id = object_bundle_v1.publish(console, actor_id=actor_id, selection=selection)
                snapshot_id = selection["snapshot_id"]
                proof = "/inzicht/document/publicatiebewijs?" + urlencode({"document": snapshot_id, "bundle": bundle_id})
                content = (
                    f'<h1>Documentbundel vrijgegeven</h1><p class="banner ok" data-ko-bundle="{_esc(bundle_id)}">'
                    f'{len(selection["members"])} kennisobjecten zijn beschikbaar via de Product API.</p>'
                    f'<p><a href="{_esc(proof)}">Bundelbewijs downloaden (JSON)</a></p>'
                    f'<p><a href="{_esc(_object_release_href(snapshot_id))}">Naar Publiceren</a></p>'
                )
            else:
                preview = object_bundle_v1.preview(console, actor_id=actor_id, snapshot_id=snapshot_id,
                                                   object_ids=object_ids or [])
                selection = preview["selection"]
                rows = "".join(
                    f'<li><p class="publication-passage-text">{_esc(item["text"])}</p>'
                    f'<p>KO-versie {_esc(item["object_version"])}</p></li>'
                    for item in preview["items"]
                )
                back = "/publish?" + urlencode({"document": snapshot_id, "bundle": "1"})
                content = (
                    f'<h1>Documentbundel bevestigen</h1><p><strong>{_esc(preview["title"])}</strong><br>'
                    f'Bronversie {_esc(preview["source_version"])} · '
                    f'{_channel_label(selection["channel"])}</p><ul>{rows}</ul>'
                    + _bundle_confirm_form(json.dumps(selection), "Geef deze documentbundel vrij")
                    + f'<p><a href="{_esc(back)}">Selectie aanpassen</a></p>'
                )
            status = 200
        except ConsoleError as exc:
            if exc.code == "object_release_disabled":
                return HTMLResponse("Bundelvrijgave is hier niet beschikbaar.", status_code=404)
            if confirmation and isinstance(selection, dict):
                snapshot_id = str(selection.get("snapshot_id", ""))
            back = "/publish?" + urlencode({"document": snapshot_id, "bundle": "1"})
            status = 503 if exc.code.startswith("canonical_postgres_") else 409
            detail = _object_release_error(exc.code, "Selecteer de actuele vrijgaveklare kennisobjecten opnieuw.")
            retry = _bundle_confirm_form(confirmation, "Verstuur dezelfde bevestiging") if confirmation and status == 503 else ""
            member = getattr(exc, "object_id", "")
            item = ""
            if member and status == 409:
                obj = next((row for row in console.snapshot_objects(snapshot_id) if row["object_id"] == member), None)
                label = (obj or {}).get("content", {}).get("clean_text") or member
                item = f'<p data-bundle-blocked-object="{_esc(member)}"><strong>{_esc(label)}</strong></p>'
            content = (f'<h1>Bundelvrijgave niet bevestigd</h1>{item}<p role="alert">{_esc(detail)}</p>'
                       f'{retry}<p><a href="{_esc(back)}">Terug naar bundelselectie</a></p>')
        return HTMLResponse(_page(f'{_nav(account, "publish")}<section class="room">{content}</section>'),
                            status_code=status)

    def withdraw_object_post(
        request: Request,
        snapshot_id: str = Form(""),
        object_id: str = Form(""),
        object_version: str = Form(""),
        release_id: str = Form(""),
        reason: str = Form(""),
        confirmed: str = Form(""),
    ) -> HTMLResponse:
        from src.publication import object_release_v1

        account = _publisher_account(console, request)
        if not same_origin(request):
            return HTMLResponse("Deze bevestiging moet vanuit Publiceren worden verstuurd.", status_code=403)
        if confirmed != "yes":
            return HTMLResponse("Bevestig de gekozen kennisobjectversie.", status_code=400)
        back = _object_release_href(snapshot_id)
        try:
            result = object_release_v1.withdraw(
                console, actor_id=account["account_id"], snapshot_id=snapshot_id, object_id=object_id,
                object_version=object_version, release_id=release_id, reason=reason,
            )
        except ConsoleError as exc:
            detail = "Open Publiceren opnieuw en controleer de versie en de reden."
            status = 409
            retry = ""
            if exc.code == "canonical_object_withdrawal_dependency":
                # Name the dependent release from the registry, never from exception text.
                try:
                    dependent = console.canonical_publication_store.active_object_dependent_release(
                        release_id=release_id, object_id=object_id, object_version=object_version)
                except CanonicalPublicationStoreError:
                    dependent = None
                detail = (f"De actieve vrijgave {dependent} heeft dit kennisobject nodig." if dependent
                          else "Een andere actieve vrijgave heeft dit kennisobject nodig.")
            elif exc.code == "canonical_postgres_write_failed":
                detail = "Controleer Publiceren of verstuur dezelfde intrekking opnieuw."
                status = 503
                fields = {"snapshot_id": snapshot_id, "object_id": object_id, "object_version": object_version,
                          "release_id": release_id, "reason": reason, "confirmed": confirmed}
                hidden = "".join(f'<input type="hidden" name="{key}" value="{_esc(value)}">'
                                 for key, value in fields.items())
                retry = ('<form method="post" action="/publish/knowledge-object/withdraw">'
                         f'{hidden}<button type="submit">Verstuur dezelfde intrekking</button></form>')
            return HTMLResponse(_page(
                f'{_nav(account, "publish")}<section class="room"><h1>Intrekking niet bevestigd</h1>'
                f'<p role="alert">{_esc(detail)}</p>{retry}<p><a href="{_esc(back)}">Naar Publiceren</a></p></section>'
            ), status_code=status)
        proof = "/inzicht/document/publicatiebewijs?" + urlencode({"document": snapshot_id, "release": result})
        return HTMLResponse(_page(
            f'{_nav(account, "publish")}<section class="room"><h1>Kennisobject ingetrokken</h1>'
            f'<p><a href="{_esc(proof)}">Publicatiebewijs (JSON)</a></p>'
            f'<p><a href="{_esc(back)}">Naar Publiceren</a></p></section>'
        ))

    if getattr(console, "object_release_sources", None):
        app.add_api_route("/publish/knowledge-object", publish_object_post,
                          methods=["POST"], response_class=HTMLResponse)
        app.add_api_route("/publish/knowledge-object/bundle", bundle_post,
                          methods=["POST"], response_class=HTMLResponse)
        app.add_api_route("/publish/knowledge-object/withdraw", withdraw_object_post,
                          methods=["POST"], response_class=HTMLResponse)

    @app.post("/publish/document-release/withdraw", response_class=HTMLResponse)
    def withdraw_post(
        request: Request,
        snapshot_id: str = Form(""),
        expected_release_id: str = Form(""),
        reason: str = Form(""),
        withdraw_confirmed: str = Form(""),
    ) -> HTMLResponse:
        account = _publisher_account(console, request)
        try:
            if withdraw_confirmed != "yes":
                raise ConsoleError("withdrawal_confirmation_required")
            if not isinstance(console, DurablePublicationConsole):
                raise ConsoleError("durable_publication_store_required")
            with diagnostic_phase("publish_withdraw"):
                result = console.withdraw_document(
                    actor_id=account["account_id"], snapshot_id=snapshot_id,
                    expected_release_id=expected_release_id, reason=reason,
                )
        except ConsoleError as exc:
            messages = {
                "withdrawal_confirmation_required": "Bevestig expliciet welke publicatie je wilt intrekken.",
                "canonical_expected_release_required": "De te bevestigen publicatie ontbreekt. Open Publiceren opnieuw.",
                "canonical_expected_release_changed": "De publicatie is gewijzigd. Er is niets ingetrokken; open Publiceren opnieuw.",
                "canonical_withdrawal_reason_required": "Vul een reden voor intrekking in.",
                "canonical_postgres_write_failed": "De uitkomst kon niet worden bevestigd. Controleer de actuele status of herhaal dezelfde intrekking.",
            }
            uncertain = exc.code == "canonical_postgres_write_failed"
            title = "Uitkomst niet bevestigd" if uncertain else "Intrekking niet uitgevoerd"
            message = messages.get(exc.code, "Intrekking is niet beschikbaar. Controleer de publicatiestatus.")
            retry = _withdrawal_retry_form(snapshot_id, expected_release_id, reason) if uncertain else ""
            return HTMLResponse(_page(
                f'<section class="room"><h1>{title}</h1><p>{_esc(message)}</p>'
                f'{retry}<p><a href="/publish">Naar Publiceren</a></p></section>'
            ), status_code=503 if uncertain else 409 if exc.code == "canonical_expected_release_changed" else 400)
        pending = result["projection_status"] == "pending"
        detail = (
            "De intrekking is vastgelegd. De Console-weergave moet nog worden ververst; herhaal dezelfde intrekking om dit opnieuw te proberen."
            if pending else "Deze publicatie is ingetrokken. Een oudere versie is niet opnieuw actief gemaakt."
        )
        # No authority reads after commit: a follow-up read failure must never
        # turn a committed withdrawal into an apparent failed command.
        retry = _withdrawal_retry_form(snapshot_id, expected_release_id, reason) if pending else ""
        return HTMLResponse(_page(
            '<section class="room"><h1>Publicatie ingetrokken</h1>'
            f'<div class="banner ok" data-withdrawal-result="{_esc(result["projection_status"])}">{_esc(detail)}</div>'
            f'{retry}<p><a href="/publish">Naar Publiceren</a></p></section>'
        ))

    app.state.publish_readiness_ui_v1 = True
