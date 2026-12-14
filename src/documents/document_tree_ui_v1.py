"""Document hierarchy, processing recovery and unpublished document management."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_error import ConsoleError
from src.console_presentation_v1 import (
    _document_list_page, _document_status, _esc, _nav, _page, _status_label, _task_links,
)
from src.documents.test_document_deletion_ui_v1 import control as test_delete_control
from src.ingest.ingest_ui_v1 import document_class_options
from src.operations_console_v1 import (
    ALLOWED_DELETE_NEXT, PRE_REVIEW_BLOCKED, PROCESSING_NOT_STARTED,
    OperationsConsole, unpublished_delete_permitted,
)
from src.settings.document_evidence_v1 import document_evidence_panel
from src.vorming.source_selection_authorization_v1 import authorize_account
from src.vorming.source_selection_ui_v1 import require_decision_tree, source_recovery_controls


def _document_row_summary(row: dict[str, Any], *, blocked: bool, not_started: bool = False) -> str:
    """Documenten row: title and version on the left, the status as a label on the right."""
    tone = "warn" if blocked and not not_started else "neutral"
    label = "nog niet gestart" if not_started else _status_label(_document_status(row))
    return (f'<span class="document-row-text"><span class="doc-title">{_esc(row["title"])}</span>'
            f'<span class="meta">Versie {_esc(row["version"])} · {_esc(row.get("class"))}</span></span>'
            f'<span class="document-status" data-tone="{tone}">'
            f'<span class="visually-hidden">Status: </span>{_esc(label)}</span>')


def _document_action_row(label: str, body: str) -> str:
    """One Documenten action: a fixed label column and its content."""
    return (f'<section class="document-action"><h3 class="document-action-label">{_esc(label)}</h3>'
            f'<div class="document-action-body">{body}</div></section>')


def _can_delete_unpublished(account: dict[str, Any] | None, row: dict[str, Any]) -> bool:
    return unpublished_delete_permitted(account, row)


def _unpublished_delete_control(
    row: dict[str, Any],
    *,
    account: dict[str, Any] | None,
    console: OperationsConsole,
    next_path: str,
    mutable: bool | None = None,
) -> str:
    """Researcher Dutch delete control. Documenten room (/tree) only. Type-to-confirm title."""
    if next_path != "/tree":
        return ""
    snap = str(row.get("snapshot_id") or "")
    if not snap:
        return ""
    test_control = test_delete_control(account, snap, _esc)
    if test_control:
        return test_control
    if "uploader_account_id" not in row:
        try:
            row = {**row, "uploader_account_id": console._envelope(snap).get("uploader_account_id")}
        except ConsoleError:
            return ""
    if not _can_delete_unpublished(account, row):
        return ""
    if mutable is False:
        return ""
    if mutable is None:
        try:
            if console.snapshot_is_published(snap):
                return ""
        except ConsoleError:
            return ""
    title = str(row.get("title") or "")
    target = next_path if next_path in ALLOWED_DELETE_NEXT else "/tree"
    return f"""
      <details class="document-danger">
      <summary>Document verwijderen</summary>
      <form class="delete-unpublished" method="post" action="/documents/delete">
        <input type="hidden" name="snapshot_id" value="{_esc(snap)}">
        <input type="hidden" name="next" value="{_esc(target)}">
        <p class="delete-title-confirm">
          <span>Documenttitel</span>
          <strong class="delete-title-shown">{_esc(title)}</strong>
        </p>
        <label>Typ de exacte documenttitel
          <input name="confirm_title" autocomplete="off" required>
        </label>
        <label class="check">
          <input type="checkbox" name="confirm" value="1">
          <span>Ik bevestig dat ik dit unpublished document wil verwijderen</span>
        </label>
        <button class="btn-secondary" type="submit">Verwijder unpublished document</button>
      </form>
      </details>
    """


def install_document_routes(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.get("/tree", response_class=HTMLResponse)
    def tree(request: Request, q: str = "", page: int = 1, document: str = "") -> HTMLResponse:
        account = require(request)
        if document:
            envelope = state._envelope(document)
            processing_access = ("researcher" in account["roles"] or
                                 ("reviewer" in account["roles"] and account["account_id"] in envelope.get("named_reviewers", [])))
            if not processing_access and "publisher" in account["roles"]:
                evidence = ('<section id="bewijs"><h3>Bewijs en downloads</h3>'
                            '<p>Een onderzoeker of toegewezen reviewer kan het verwerkingsbewijs bekijken.</p></section>')
            else:
                authorize_account(account, envelope)
                evidence = document_evidence_panel(
                    app, state, account, state._processing_history_envelope(document),
                    attempt=request.query_params.get("attempt"),
                    origin_request=request.query_params.get("origin_request"),
                )
            return HTMLResponse(_page(
                _nav(account, "tree") + '<section class="room" id="documents"><h1>Documenten</h1>'
                '<p><a href="/tree">Alle documenten</a></p>'
                f'<h2>{_esc(envelope.get("title") or document)}</h2>'
                f'<p>Bronversie {_esc(envelope.get("version") or "")}</p>{evidence}</section>',
                title="Bewijs en downloads — Documenten — V&amp;VN Data Services",
            ), headers={"Cache-Control": "no-store"})
        can_move = "researcher" in account["roles"] or "publisher" in account["roles"]
        can_promote = "reviewer" in account["roles"]
        payload = state.family_tree()
        named_on = ({row["snapshot_id"] for row in state.list_document_cards()
                     if account["account_id"] in (row.get("named_reviewers") or [])}
                    if can_promote and "researcher" not in account["roles"] else set())
        move_family_options = "".join(
            f'<option value="{_esc(family)}"></option>'
            for family in sorted(payload["families"], key=str.casefold)
        )
        visible, list_controls = _document_list_page(
            [child for node in payload["families"].values() for child in node["children"]],
            q=q, page=page, path="/tree", quiet_single_page=True,
        )
        visible_ids = {row["snapshot_id"] for row in visible}
        blocks: list[str] = []
        for family, node in payload["families"].items():
            cards = []
            for child in node["children"]:
                if child["snapshot_id"] not in visible_ids:
                    continue
                rows = []
                pre_review_notice = ""
                try:
                    mutable = not state.snapshot_is_published(child["snapshot_id"])
                except ConsoleError:
                    mutable = False
                blocked = mutable and child.get("publication_eligibility") == PRE_REVIEW_BLOCKED
                # Receipt records "not started" as a normal reason; nothing is stuck yet.
                not_started = blocked and child.get("processing_blocker") == PROCESSING_NOT_STARTED
                if not mutable:
                    locked = ['<p class="muted">Voor deze versie zijn wijzigacties niet beschikbaar. Gepubliceerde versies blijven ongewijzigd.</p>']
                    if "researcher" in account["roles"]:
                        locked.append('<a class="btn-secondary" href="/ingest">Nieuwe bronversie inleveren</a>')
                    rows.append(_document_action_row("Wijzigen", "".join(locked)))
                if blocked:
                    query = _esc(urlencode({"document": child["snapshot_id"]}))
                    if child["class"] == "beslisboom":
                        notice = ("Verwerking nog niet gestart." if not_started else "Verwerking niet afgerond.")
                        link = f'<a href="/source-selection?{query}">Open de beslisboom in Vorming</a>'
                    else:
                        notice = "Na het annoteren en bouwen van kennisobjecten kan de beoordeling beginnen."
                        link = f'<a href="/annotations?{query}">Open de bron om te annoteren</a>'
                    if "researcher" in account["roles"] or child["snapshot_id"] in named_on:
                        notice += " " + link
                    banner = "banner" if not_started else "banner warn"
                    pre_review_notice = f'<p class="{banner}">{notice}</p>'
                if can_move and mutable:
                    rows.append(_document_action_row("Onderwerp", f"""
                        <p class="document-current">Nu: <b>{_esc(child["family"])}</b></p>
                        <form method="post" action="/tree/move" class="document-action-form">
                          <input type="hidden" name="snapshot_id" value="{_esc(child["snapshot_id"])}">
                          <input type="hidden" name="title" value="{_esc(child["title"])}">
                          <input type="hidden" name="version" value="{_esc(child["version"])}">
                          <input type="hidden" name="family" value="{_esc(child["family"])}">
                          <label>Ander onderwerp
                            <input name="new_family" required list="move-family-options" placeholder="Kies bestaand of typ nieuw onderwerp" autocomplete="off">
                          </label>
                          <button class="btn-secondary" type="submit">Verplaatsen</button>
                        </form>
                        """))
                if can_promote and mutable:
                    rows.append(_document_action_row("Klasse", f"""
                        <p class="document-current">Nu: <b>{_esc(child["class"])}</b></p>
                        <form method="post" action="/tree/promote" class="document-action-form">
                          <input type="hidden" name="snapshot_id" value="{_esc(child["snapshot_id"])}">
                          <input type="hidden" name="title" value="{_esc(child["title"])}">
                          <input type="hidden" name="version" value="{_esc(child["version"])}">
                          <input type="hidden" name="family" value="{_esc(child["family"])}">
                          <label>Nieuwe klasse
                            <select name="new_class">{document_class_options(child["class"])}</select>
                          </label>
                          <div class="klasse-wijzigen-consequence">
                            <p>Deze wijziging vereist een nieuwe beoordeling. De bron blijft ongewijzigd.</p>
                            <p>Van of naar een beslisboom gaat via Review → Nieuwe werkrevisie.</p>
                          </div>
                          <label class="check">
                            <input type="checkbox" name="confirm" value="1">
                            <span>Ik bevestig de consequentie van Klasse wijzigen</span>
                          </label>
                          <button class="btn-secondary" type="submit">Klasse wijzigen</button>
                        </form>
                        """))
                query = _esc(urlencode({"document": child["snapshot_id"]}))
                if "researcher" in account["roles"] or child["snapshot_id"] in named_on:
                    rows.append(_document_action_row(
                        "Bewijs",
                        f'<p><a href="/tree?{query}#bewijs">Bekijk bewijs en downloads</a></p>',
                    ))
                elif "publisher" in account["roles"]:
                    rows.append(_document_action_row(
                        "Bewijs",
                        f'<p><a href="/publish?{query}#bewijs">Bekijk publicatiebewijs</a></p>',
                    ))
                cards.append(
                    f"""
                    <details class="doc-card document-disclosure document-row">
                      <summary>{_document_row_summary(child, blocked=blocked, not_started=not_started)}</summary>
                      {pre_review_notice}
                      <div class="doc-actions document-actions">{"".join(rows)}</div>
                      {_unpublished_delete_control(child, account=account, console=state, next_path="/tree", mutable=mutable)}
                    </details>
                    """
                )
            if not cards:
                continue
            blocks.append(
                f'<h2>Onderwerp {_esc(family)}</h2><div class="doc-list">{"".join(cards)}</div>'
            )
        empty = '<p class="muted document-empty">Nog geen documenten. <a href="/ingest">Lever een document in</a> om te beginnen.</p>'
        return HTMLResponse(_page(
            f"""
            {_nav(account, "tree")}
            <section class="room" id="documents">
              <h1>Documenten</h1>
              {_task_links("documents")}
              <datalist id="move-family-options">{move_family_options}</datalist>
              {list_controls}
              {"".join(blocks) or (f'<p class="document-empty">Geen documenten gevonden voor ‘{_esc(q.strip())}’. <a href="/tree">Wis zoekopdracht</a></p>' if q else empty)}
            </section>
            """,
            title="Documenten — V&amp;VN Data Services",
        ))

    def source_recovery_error(account, snapshot_id, draft, error):
        # Presentation only: reuse the current processing-read guard and one form renderer.
        # Publisher-only direct callers keep their original generic error response.
        envelope = state._envelope(snapshot_id)
        try:
            authorize_account(account, envelope)
        except ConsoleError:
            return None
        processing = state.processing_status(snapshot_id, actor_id=account['account_id'])
        body = source_recovery_controls(envelope, processing, account, draft=draft, error=error)
        back = '/source-selection?' + urlencode({'document': snapshot_id})
        return HTMLResponse(_page(_nav(account, 'selection') + '<section class="room"><h1>Vorming</h1>' +
            '<p><a href="' + _esc(back) + '">Terug naar dit document in Vorming</a></p>' + body + '</section>'), status_code=400)

    @app.post("/tree/processing-recovery")
    def tree_processing_recovery(request: Request, snapshot_id: str = Form(...), reason: str = Form(...)):
        account = require(request)
        require_decision_tree(state._envelope(snapshot_id))
        try:
            state.authorize_processing_recovery(actor_id=account["account_id"], snapshot_id=snapshot_id, reason=reason)
        except ConsoleError as exc:
            if exc.code in {'processing_recovery_reason_required', 'processing_recovery_not_required',
                            'processing_recovery_already_authorized', 'processing_structural_limit',
                            'pre_review_retry_existing_work'}:
                response = source_recovery_error(account, snapshot_id, {'reason': reason}, exc.code)
                if response is not None:
                    return response
            raise
        try:
            authorize_account(account, state._envelope(snapshot_id))
        except ConsoleError:
            # Supported publisher-only command callers have no processing-read rights.
            return RedirectResponse('/publish?' + urlencode({'document': snapshot_id}) + '#bewijs', status_code=303)
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id}) + '#processing-recovery', status_code=303)

    @app.post("/inzicht/document/pagina-verantwoorden")
    def account_source_page(request: Request, snapshot_id: str = Form(...), page: int = Form(...),
                            category: str = Form(...), note: str = Form(...)):
        account = require(request)
        require_decision_tree(state._envelope(snapshot_id))
        try:
            state.account_source_page(actor_id=account["account_id"], snapshot_id=snapshot_id,
                                      page=page, category=category, note=note)
        except ConsoleError as exc:
            if exc.code in {'source_page_accounting_category_invalid', 'source_page_accounting_note_required',
                            'source_page_accounting_requires_unformed_source', 'source_page_accounting_not_required',
                            'source_page_accounting_already_recorded'}:
                response = source_recovery_error(account, snapshot_id,
                    {'page': page, 'category': category, 'note': note}, exc.code)
                if response is not None:
                    return response
            raise
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id}) + '#paginas', status_code=303)

    @app.post("/tree/move")
    def tree_move(
        request: Request,
        new_family: str = Form(...),
        snapshot_id: str = Form(""),
        title: str = Form(""),
        version: str = Form(""),
        family: str = Form(""),
    ) -> RedirectResponse:
        account = require(request)
        if snapshot_id.strip():
            state.move_family(actor_id=account["account_id"], snapshot_id=snapshot_id, new_family=new_family)
        else:
            state.move_family_document(
                actor_id=account["account_id"],
                title=title,
                version=version,
                family=family,
                new_family=new_family,
            )
        return RedirectResponse("/tree", status_code=303)

    @app.post("/tree/promote")
    def tree_promote(
        request: Request,
        new_class: str = Form(...),
        snapshot_id: str = Form(""),
        title: str = Form(""),
        version: str = Form(""),
        family: str = Form(""),
        confirm: str = Form(""),
    ) -> RedirectResponse:
        account = require(request)
        confirmed = str(confirm or "").strip().lower() in {"1", "on", "true", "yes", "ja"}
        if not confirmed:
            raise ConsoleError("class_change_confirmation_required")
        if snapshot_id.strip():
            state._envelope(snapshot_id)  # Existing unknown_snapshot guard; commands reload their own state.
            state.promote_class(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                new_class=new_class,
            )
        else:
            state.promote_class_document(
                actor_id=account["account_id"],
                title=title,
                version=version,
                family=family,
                new_class=new_class,
            )
        return RedirectResponse("/tree", status_code=303)

    @app.post("/documents/delete")
    def documents_delete(
        request: Request,
        snapshot_id: str = Form(...),
        confirm: str = Form(""),
        confirm_title: str = Form(""),
        next_path: str = Form("/tree", alias="next"),
        object_ids: list[str] = Form(default=[]),
    ) -> RedirectResponse:
        account = require(request)
        chosen: list[str] = []
        if isinstance(object_ids, str):
            chosen = [object_ids] if object_ids.strip() else []
        elif object_ids:
            chosen = [str(item).strip() for item in object_ids if str(item).strip()]
        if chosen:
            raise ConsoleError("hide_selected_objects_forbidden")
        confirmed = str(confirm or "").strip().lower() in {"1", "on", "true", "yes", "ja"}
        state.delete_unpublished_snapshot(
            actor_id=account["account_id"],
            snapshot_id=snapshot_id,
            confirmed=confirmed,
            confirm_title=confirm_title,
        )
        target = (next_path or "").strip()
        if target == "/ingest":
            return RedirectResponse("/ingest", status_code=303)
        if target == "/review":
            return RedirectResponse("/review", status_code=303)
        return RedirectResponse("/tree", status_code=303)
