"""FastAPI HTML surface for the internal operations console.

Task-oriented researcher door over the knowledge kernel (Protocol v2.9).
Not the Product API, not a care-app frontend, and not a public website.
Chat is not a room.
"""
from __future__ import annotations

from src.request_diagnostics_v1 import diagnostic_phase, note_handled_error

import os
import re
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.documents.document_status_v1 import DOCUMENT_STATUS_LABELS
from src.review.review_passage_read_v1 import read_pending_review_ids, read_review_bindings
from src.review.review_structure_ui_v1 import install_review_structure_routes
from src.settings.api_access_v1 import ApiAccessStoreError, PostgresApiAccessStore
from src.settings.settings_ui_v1 import install_settings_routes
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.object_taxonomy_v1 import review_priority_rank
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.review.review_duty_v1 import review_duty_for, reviewer_route_for
from src.review import review_interaction_v1
from src.review.review_card_context_ui_v1 import _review_context_block
from src.review.first_review_card_ui_v1 import _render_review_card
from src.review.second_review_ui_v1 import _render_second_review_card, install_second_review_route
from src.settings.document_insight_ui_v1 import install_document_insight_routes
from src.vorming.processing_evidence_store_v1 import read_processing_evidence
from src.vorming.source_label_hint_v1 import source_label_hint
from src.review.source_context_review_v1 import projections as source_context_projections, role_of
from src.review.review_disposition_choices_ui_v1 import conflict_message as disposition_conflict_message
from src.review.review_cockpit_v1 import broncontext_parts
from src.documents.document_tree_ui_v1 import install_document_routes
from src.ingest.ingest_limits_v1 import install_ingest_limits
from src.ingest.ingest_ui_v1 import FILENAME_HINT, install_ingest_routes
from src.operations_console_v1 import (
    CONSOLE_VERSION,
    ConsoleError,
    OperationsConsole,
    SNAPSHOT_OBJECT_WRITE_CONFLICT,
    review_lane,
    review_row_status,
    review_row_title,
)
from src.review.review_source_ui_v1 import install_review_source_routes
from src.review.source_group_ui_v1 import install_source_group_routes
from src.review.review_task_v1 import REVIEW_TASKS, normalize_review_task
from src.review.review_submit_ui_v1 import install_review_submit_route
from src.console_accounts_ui_v1 import install_account_routes, install_session_routes
from src.review.proportionate_review_v1 import (
    ProportionateReviewConsole,
    render_normal_risk_batch_panel,
    review_queue_page as _review_queue_page,
)
from src.console_help_ui_v1 import install_console_info, install_task_instructions
from src.console_home_ui_v1 import install_home_routes
from src.publication.publication_store_error_v1 import CanonicalPublicationStoreError
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from src.review.review_inventory_ui_v1 import (
    _review_inventory, _review_task_header,
    _snapshot_revision_input,
)
from src.console_presentation_v1 import (
    BLOCKER_LABELS, BRAND_DIR, COOKIE, ERROR_COPY,
    OBJECT_TYPE_LABELS,
    STATUS_LABELS,
    _document_card_heading,
    _esc, _lane_total,
    _nav, _page, _review_conflict_html,
    _review_formation_notice, _review_is_final,
    _sanitize_review_draft, _semantic_selection_markup,
    _source_bound_fields_html, _task_links,
    knowledge_progress,
)

SERVICE_VERSION = CONSOLE_VERSION


STATUS_LABELS.update(DOCUMENT_STATUS_LABELS)


def _document_evidence_link(account: dict[str, Any], envelope: dict[str, Any] | None) -> str:
    if not envelope:
        return ""
    roles = set(account["roles"])
    query = _esc(urlencode({"document": envelope["snapshot_id"]}))
    if "researcher" in roles or (
        "reviewer" in roles and account["account_id"] in envelope.get("named_reviewers", [])
    ):
        return f'<p><a href="/tree?{query}#bewijs">Bekijk bewijs en downloads</a></p>'
    if "publisher" in roles:
        return f'<p><a href="/publish?{query}#bewijs">Bekijk publicatiebewijs</a></p>'
    return ""


def _broncontext_html(
    obj: dict[str, Any],
    snapshot_id: str,
    object_id: str,
    passage_ok: bool,
    *,
    task: str = "",
) -> str:
    parts = broncontext_parts(obj)
    lines = []
    hint = source_label_hint(obj)
    if hint:
        lines.append(f'<p data-source-label-hint><strong>{_esc(hint["label"])}</strong></p>')
    for ancestor in parts["ancestor_headings"]:
        lines.append(f'<p class="broncontext-heading">{_esc(ancestor)}</p>')
    if parts["current_heading"]:
        lines.append(f'<p class="broncontext-heading">{_esc(parts["current_heading"])}</p>')
    if parts["previous_paragraph"]:
        lines.append(f'<p class="broncontext-prev">{_esc(parts["previous_paragraph"])}</p>')

    source_exact = str(parts["source_text_exact"] or "")
    origin = str(parts.get("semantic_selection_origin") or "")
    selection_text = str(parts.get("semantic_selection_text") or "")
    spans = parts.get("semantic_spans") or []
    selection_warning = ""
    if source_exact and origin:
        selection_label = (
            "Door Metis voorgestelde bronselectie"
            if origin == "proposal_selected"
            else "Nog niet beoordeelde brontekst"
        )
        lines.append(f'<p class="eyebrow">{_esc(selection_label)}</p>')
        source_markup, found = _semantic_selection_markup(source_exact, selection_text)
        lines.append(
            f'<p class="broncontext-source" data-semantic-origin="{_esc(origin)}" '
            f'data-semantic-span-count="{len(spans)}">{source_markup}</p>'
        )
        if not found:
            selection_warning = (
                '<p class="muted" data-semantic-selection-unresolved>'
                "De opgeslagen bronselectie kon niet eenduidig in deze context worden gemarkeerd. "
                "Controleer daarom de volledige bron."
                "</p>"
            )
    elif source_exact:
        lines.append(
            f'<p class="broncontext-marked"><mark class="broncontext-marked">{_esc(source_exact)}</mark></p>'
        )
    if parts["next_paragraph"]:
        lines.append(f'<p class="broncontext-next">{_esc(parts["next_paragraph"])}</p>')
    missing = ""
    if not passage_ok:
        missing = (
            '<p class="muted">De exacte plaats in het origineel kan niet worden geopend; '
            "goedkeuren blijft uitgeschakeld.</p>"
        )
    return f"""
                  <section class="review-card-bronpassage review-broncontext" data-review-step="b" aria-label="Broncontext">
                    <h4>Bronpassage en context</h4>
                    <div class="broncontext-freeze">{"".join(lines)}</div>
                    {selection_warning}
                    {missing}
                    {_source_bound_fields_html(obj)}
                    <p><a class="btn-secondary" href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}{f'&amp;task={_esc(task)}' if task in REVIEW_TASKS else ''}">Open oorspronkelijke bron</a></p>
                  </section>
    """


def _review_index_item(
    obj: dict[str, Any],
    snapshot_id: str,
    *,
    checkbox: bool = False,
    reason: str = "",
    task: str = "",
    ko_state: str = "",
) -> str:
    title = review_row_title(obj)
    status = ko_state or review_row_status(obj)
    task_query = f"&amp;task={_esc(task)}" if task in REVIEW_TASKS else ""
    link = (
        f'<a class="review-row-title" href="/review?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}{task_query}">'
        f"{_esc(title)}</a>"
    )
    status_html = f'<span class="review-row-status">{_esc(status)}</span>'
    if checkbox:
        return (
            '<li class="review-row">'
            f'<label class="review-select-target"><input type="checkbox" name="object_ids" '
            f'value="{_esc(obj["object_id"])}"><span class="visually-hidden">Selecteer {_esc(title)}</span></label>'
            f'{link}{status_html}'
            "</li>"
        )
    return f'<li class="review-row">{link}{status_html}</li>'


def _review_section_groups(
    objects: list[dict[str, Any]],
    snapshot_id: str,
    *,
    priority_ids: set[str] | None = None,
    task: str = "contextual",
    context_objects: list[dict[str, Any]] | None = None,
    review_path: str = "richtlijn",
    bindings=(),
    fragments=None,
) -> str:
    """Presentation only: preserve exact source paths and existing object links."""
    priority_ids = priority_ids or set()
    from src.vorming.confirmed_document_structure_v1 import confirmed_section
    groups: dict[tuple[bool, tuple[str, ...]], tuple[tuple[str, ...], list[dict[str, Any]]]] = {}
    for obj in objects:
        section = confirmed_section(obj)
        if section is not None:
            key, titles = (True, tuple(section['anchors'])), tuple(section['titles'])
        else:
            raw_path = admission_of(obj).get("section_path") or (obj.get("structure") or {}).get("section_path") or []
            titles = tuple(str(part).strip() for part in raw_path if str(part).strip())
            key = (False, titles)
        groups.setdefault(key, (titles, []))[1].append(obj)
    context_objects = objects if context_objects is None else context_objects

    def passage_row(obj: dict[str, Any]) -> str:
        from src.review.knowledge_object_state_v1 import derive_ko_state
        derived = derive_ko_state(obj, review_path=review_path, bindings=bindings or (), fragments=fragments)
        item = _review_index_item(
            obj, snapshot_id,
            reason=_individual_review_reason(obj, priority=str(obj.get("object_id")) in priority_ids),
            task=task, ko_state=derived['state'] or "",
        )
        context = _review_context_block(
            obj, context_objects, snapshot_id=snapshot_id, review_path=review_path, task=task, bindings=bindings, fragments=fragments
        )
        if context:
            item = item.removesuffix("</li>") + (
                '<details class="review-queue-context"><summary>Bekijk verbonden passages</summary>'
                + context + "</details></li>"
            )
        return item

    panels = []
    for index, (key, rows) in enumerate(groups.values()):
        path = " › ".join(key)
        title = key[-1] if key else "Brononderdeel nog te controleren"
        count_label = "kennisobject" if len(rows) == 1 else "kennisobjecten"
        panels.append(
            f'<details class="review-section"{" open" if index == 0 else ""}>'
            f'<summary>{_esc(title)} <span class="review-section-count">{len(rows)} {count_label}</span></summary>'
            f'<p class="review-source-path">{_esc(path or "Geen bronpad beschikbaar")}</p>'
            '<ol class="object-index">'
            + "".join(
                passage_row(obj)
                for obj in rows
            )
            + '</ol></details>'
        )
    return "".join(panels)


def _individual_review_reason(obj: dict[str, Any], *, priority: bool = False) -> str:
    if priority:
        return "Deze passage vraagt een eigen oordeel, omdat zij advies, een voorwaarde, een uitzondering of mogelijk risico bevat."
    uncertainty = obj.get("uncertainty") if isinstance(obj.get("uncertainty"), dict) else {}
    if uncertainty.get("has_uncertainty"):
        return "Deze passage vraagt een eigen beoordeling, omdat de betekenis of context nog niet zeker genoeg is."
    return "Deze passage kan niet veilig samen met andere passages worden bevestigd. Beoordeel haar daarom afzonderlijk."


def _review_route_objects(
    objects: list[dict[str, Any]],
    *,
    review_path: str,
    bindings: list[dict[str, Any]] | None,
    reviewer_id: str,
    canonical_task: str,
    fragments=None,
    routes=None,
) -> list[dict[str, Any]]:
    if canonical_task == "structure" and review_path != "boom":
        from src.review.knowledge_path_v1 import is_structural_projection
        rows = [
            obj
            for obj in objects
            if review_lane(obj, review_path=review_path) == "fast"
            and is_structural_projection(obj)
            and not _review_is_final(obj)
        ]
        return sorted(rows, key=review_priority_rank)
    rows: list[dict[str, Any]] = []
    for obj in objects:
        if bindings is None:
            duty = review_duty_for(
                obj,
                review_path=review_path,
                bindings=None, fragments=fragments
            )
            if not duty:
                continue
            task = (
                "second_review"
                if duty.get("stage") == "second_review"
                else str(duty.get("lane") or "")
            )
            if task == canonical_task:
                rows.append(obj)
            continue

        route = routes.get(str(obj.get("object_id") or "")) if routes is not None else reviewer_route_for(
            obj,
            review_path=review_path,
            reviewer_id=reviewer_id,
            bindings=bindings, fragments=fragments
        )
        if not route or not route.get("actionable"):
            continue
        if str(route.get("canonical_task") or "") != canonical_task:
            continue
        rows.append(obj)
    return sorted(rows, key=review_priority_rank)


def _source_context_panel(obj, objects, snapshot_id, *, projection):
    """Show the stored source role, evidence and issues alongside the review."""
    if obj.get("object_type") in {"document", "heading", "path"}:
        return ""
    state = projection.get(str(obj.get("object_id") or ""), {})
    if state.get("role") == "invalid_evidence":
        return ('<section data-source-repair><h3>Bronbewijs herstellen</h3>'
                '<p>De opgeslagen bronverwijzing of contextkoppeling is ongeldig. '
                'Laat de verwerking of koppeling herstellen voordat je een bronbesluit neemt.</p>'
                f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}">Bekijk oorspronkelijke bron</a></section>')
    evidence = source_context_projections(objects)
    oid = str(obj["object_id"])
    current = evidence[oid]
    by_id = {str(row["object_id"]): row for row in objects}
    def source_link(row: dict[str, Any]) -> str:
        return (f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(row["object_id"])}" '
                'target="_blank" rel="noopener">Open oorspronkelijke bron (nieuw tabblad)</a>')

    role = current["role"]
    parts = ['<section class="review-step passage-context" id="passage-context" data-passage-context>',
             '<h3>Controleer de passage en de bijbehorende context</h3>',
             '<p>Staat in de bron een doelgroep, voorwaarde, uitzondering of label die nodig is om deze passage '
             'juist te begrijpen? Controleer de bijbehorende brontekst voordat je de passage goedkeurt.</p>']
    if current["issues"]:
        parts.append('<p class="banner warn">Een koppeling verwijst naar gewijzigde of ontbrekende tekst. '
                     'Controleer de koppeling opnieuw; deze telt nu niet als geldig contextbewijs.</p>')
    if current["links"]:
        parts.append('<section data-confirmed-source-context><h4>Context die bij deze passage is vastgelegd</h4>')
        for link in current["links"]:
            source = by_id.get(str(link.get("source_object_id")))
            label = "Bronlabel" if link.get("role") == "label" else "Contextfragment"
            parts.append(f'<div class="context-choice"><p><strong>{label}</strong></p>'
                         f'<p class="context-literal">{_esc(link.get("text"))}</p><p>{_esc(link.get("reason"))}</p>')
            if source:
                parts.append(source_link(source))
            else:
                parts.append('<p>De contextbron ontbreekt. Laat de beheerder de bronverwijzing controleren.</p>')
            parts.append('</div>')
        parts.append('</section>')
    if role:
        role_label = {'label': 'bronlabel', 'context': 'contextfragment', 'excluded': 'niet opnemen'}.get(role.get('role'), 'bronfragment')
        parts.append(f'<p data-confirmed-source-role>Vastgelegd als {_esc(role_label)}: {_esc(role.get("reason"))}</p>')
    return ''.join(parts) + '</section>'


def _render_review_index(
    snapshot_id: str,
    snapshot_objects: list[dict[str, Any]],
    review_path: str,
    snapshot_revision: str = "",
    task: str = "",
    bindings: list[dict[str, Any]] | None = None,
    reviewer_id: str = "",
    fragments=None,
    page: int = 1,
    console: OperationsConsole | None = None,
    batch_selection=None,
    expected_source_list: str = "",
    pending_object_ids: frozenset[str] = frozenset(),
) -> str:
    task = normalize_review_task(task)
    bindings = list(bindings) if bindings is not None else None
    if task in {"inventory", "disposition", "waiting", "repair"}:
        return _review_inventory(snapshot_id, snapshot_objects, review_path=review_path,
                                 bindings=bindings, reviewer_id=reviewer_id, task=task,
                                 snapshot_revision=snapshot_revision, fragments=fragments, page=page,
                                 expected_source_list=expected_source_list, pending_object_ids=pending_object_ids)
    if task in {"", "contextual", "batch", "second_review"}:
        eligible = [obj for obj in snapshot_objects if obj['object_id'] not in pending_object_ids]
        # This existing renderer owns all presentations of the one content task.
        routes = None
        if bindings is not None:
            routes = {str(row['object_id']): reviewer_route_for(row, review_path=review_path,
                reviewer_id=reviewer_id, bindings=bindings, fragments=fragments)
                for row in eligible}
        normal_content_html = ""
        if isinstance(console, ProportionateReviewConsole):
            normal_content_html = render_normal_risk_batch_panel(console, snapshot_id,
                snapshot=(_review_route_objects(eligible, review_path=review_path,
                    bindings=bindings, reviewer_id=reviewer_id, canonical_task="batch",
                    fragments=fragments, routes=routes), snapshot_revision),
                selected_ids=batch_selection or (), include_individual=False,
                source_inputs=(bindings, fragments), page=page)
        from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
        panels = []
        for lane in ("contextual", "second_review"):
            title, guidance = REVIEW_TASK_COPY[lane]
            if lane == "second_review":
                title, guidance = "Onafhankelijke tweede beoordeling", ""
            queue = _review_route_objects(eligible, review_path=review_path,
                bindings=bindings, reviewer_id=reviewer_id, canonical_task=lane, fragments=fragments, routes=routes)
            visible, navigation = _review_queue_page(queue, snapshot_id, lane, page, label='kennisobjecten')
            if queue:
                panels.append('<section class="review-lane-' + ('slow' if lane == 'contextual' else 'second') + '"><h3>' + title + '</h3>'
                    + (f'<p>{guidance}</p>' if guidance else '') + navigation +
                    _review_section_groups(visible, snapshot_id, task=lane,
                        priority_ids={str(obj['object_id']) for obj in visible} if lane == 'contextual' else set(),
                        context_objects=snapshot_objects, review_path=review_path,
                        bindings=bindings, fragments=fragments) + '</section>')
        if normal_content_html:
            panels.append(normal_content_html)
        content = ''.join(panels) or '<p class="review-task-empty">Geen inhoudelijke beoordeling voor jou beschikbaar. Je eigen werk is klaar of wacht op een andere reviewer.</p>'
        return (_review_task_header(snapshot_id, "Kennisvoorstellen beoordelen", "") +
            '<section data-content-review-workplace>' + content +
            f'<p><a href="/review?document={_esc(snapshot_id)}&amp;task=inventory">Bekijk jouw open kennisobjecten</a></p></section>')
    if task == "structure" and review_path == "boom":
        eligible = [obj for obj in snapshot_objects if obj['object_id'] not in pending_object_ids]
        paths = _review_route_objects(eligible, review_path=review_path, bindings=bindings,
            reviewer_id=reviewer_id, canonical_task="structure", fragments=fragments)
        header = _review_task_header(snapshot_id, f"Paden controleren ({len(paths)})",
            "Paden helpen bij het plaatsen van onderdelen. Zij veranderen de inhoud niet.")
        return f'''
          {header}
          <section class="review-lane-fast">
            <form method="post" action="/review/headings/batch-confirm">
              <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
              <input type="hidden" name="interaction_id" value="{_esc(review_interaction_v1.new_review_interaction_id())}">
              {_snapshot_revision_input(snapshot_revision)}
              <div class="review-batch-tools">
                <span>Selecteer alleen paden die je hebt gecontroleerd.</span>
                <button class="btn-secondary" type="button" data-select-review-batch>Selecteer alles</button>
                <button class="btn-secondary" type="button" data-clear-review-batch>Selectie wissen</button>
              </div>
              <ol class="object-index review-heading-list">{"".join(_review_index_item(obj, snapshot_id, checkbox=True, task="structure") for obj in paths)}</ol>
              <button class="btn-primary" type="submit">Bevestig geselecteerde paden als structuur</button>
            </form>
          </section>
        '''
    return ""


def _source_context_card(console: OperationsConsole, snapshot_id: str, obj: dict[str, Any],
                         panel: str, *, context_target: str, context_mode: str, task: str,
                         read_inputs=None) -> str:
    """Keep fragment handling separate from approval of independent knowledge."""
    if "data-source-repair" in panel:
        return panel
    from src.vorming.source_accountability_v1 import is_source_record
    if not (is_source_record(obj) or role_of(obj) or (panel and (context_target or context_mode == "source" or
            (source_label_hint(obj) and context_mode != "review")))):
        return ""
    if read_inputs is not None:
        passage_ok = read_inputs.source_available
    else:
        try:
            console.open_source_passage(snapshot_id=snapshot_id, object_id=obj["object_id"])
            passage_ok = True
        except ConsoleError:
            passage_ok = False
    parts = ['<section data-source-role-card><h3>Brontekst koppelen of afhandelen</h3>',
             _broncontext_html(obj, snapshot_id, obj["object_id"], passage_ok, task=task)]
    if source_label_hint(obj) and not role_of(obj) and not is_source_record(obj):
        parts.append('<p>Metis herkent een mogelijk los label. Dit is nog geen bevestigd besluit.</p>'
                     f'<p><a href="/review?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}&amp;context_mode=review">Dit is zelfstandig te beoordelen tekst</a></p>')
    return ''.join(parts) + panel + '</section>'


def _review_document_source_inputs(console, snapshot_id, objects, read_inputs):
    """Share captured bindings and full source across status and document tasks."""
    if read_inputs is not None:
        return read_inputs.bindings, read_inputs.fragments
    fragments = console.review_source_fragments(snapshot_id)
    if fragments is not None:
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(fragments).fragments
    return read_review_bindings(console, snapshot_id, objects=objects), fragments


def _review_detail_projection(console, account, snapshot_id, obj, objects, review_path, read_inputs):
    """Project source context and actor route from the same captured read inputs."""
    from src.vorming.source_containers_v1 import source_accountability
    if read_inputs is not None:
        bindings, fragments = read_inputs.bindings, read_inputs.fragments
    else:
        bindings = read_review_bindings(console, snapshot_id, objects=objects)
        fragments = console.review_source_fragments(snapshot_id)
    projection = source_accountability(objects, review_path=review_path,
                                      bindings=bindings, fragments=fragments)
    route = (reviewer_route_for(obj, review_path=review_path,
        reviewer_id=str(account.get('account_id') or ''), bindings=bindings, fragments=fragments)
        if bindings is not None else None)
    return projection, route


@source_reconstruction_scope(reuse_existing=True)
@diagnostic_phase("review_render")
def _render_review_room(
    console: OperationsConsole,
    account: dict[str, Any],
    document: str = "",
    object: str = "",
    *,
    task: str = "",
    context_target: str = "",
    context_mode: str = "",
    context_draft: dict[str, Any] | None = None,
    context_error: str = "",
    context_saved: bool = False,
    draft: dict[str, Any] | None = None,
    conflict: bool = False,
    batch_selection: list[str] | None = None,
    batch_completed: int = 0,
    snapshot: tuple[list[dict[str, Any]], str] | None = None,
    read_inputs=None,
    queue_page: int = 1,
    review_revision: str = "",
    overview_url: str = "",
    expected_source_list: str = "",
) -> str:
    reviewer_id = str(account.get("account_id") or "")
    chosen = document.strip()
    chosen_object_id = object.strip()
    chosen_task = normalize_review_task(task)
    draft = _sanitize_review_draft(draft)
    conflict_html = _review_conflict_html(conflict)
    if conflict and batch_completed:
        conflict_html = (
            f'<div class="banner warn" data-partial-batch-conflict>'
            f'{batch_completed} geselecteerde passage'
            f'{" is" if batch_completed == 1 else "s zijn"} al opgeslagen. '
            'Het document is tussentijds gewijzigd; controleer de resterende selectie en probeer die opnieuw.'
            '</div>'
        )
    snapshot_revision = ""
    envelopes = [read_inputs.envelope] if read_inputs is not None else console.list_document_cards()
    chosen_row = next((row for row in envelopes if row["snapshot_id"] == chosen), None)
    cards = []
    if not chosen:
        for row in envelopes:
            cards.append(
                f"""
                    <article class="doc-card review-document-card">
                      {_document_card_heading({**row, "status": row["state"]})}
                      <p class="lead">Beoordeel passages stap voor stap, met de oorspronkelijke bron als uitgangspunt.</p>
                      <p><a class="btn-primary" href="/review?document={_esc(row["snapshot_id"])}">Beoordeel</a></p>
                    </article>
                    """
            )
    objects_html = ""
    evidence_link = ""
    if chosen_row:
        objects_html = (
            f'<div class="doc-card review-document-card">'
            '<div class="review-document-card-top"><span class="review-document-kicker">Document in review</span>'
            '<a class="btn-secondary" href="/review">Ander document kiezen</a></div>'
            f'{_document_card_heading({**chosen_row, "status": chosen_row["state"]})}'
            "</div>"
        )
        snapshot_objects, snapshot_revision = (
            (read_inputs.objects, read_inputs.revision) if read_inputs is not None else
            snapshot if snapshot is not None else console.snapshot_objects_and_revision(chosen))
        review_path = review_path_for_klasse(chosen_row["class"])
        fragments = None
        bindings = None
        if not chosen_object_id:
            bindings, fragments = _review_document_source_inputs(console, chosen, snapshot_objects, read_inputs)
        formation_notice = _review_formation_notice(
            console, chosen, read_inputs, review_path=review_path, document_source=fragments,
        )
        objects_html += formation_notice
        if not formation_notice or review_path == "boom":
            evidence_link = _document_evidence_link(account, chosen_row)
        if not chosen_object_id:
            pending_object_ids = (
                read_inputs.pending_object_ids if read_inputs is not None
                else read_pending_review_ids(console, chosen)
            )
            objects_html += _render_review_index(
                chosen,
                snapshot_objects,
                review_path,
                snapshot_revision,
                task=chosen_task,
                expected_source_list=expected_source_list,
                bindings=bindings,
                reviewer_id=reviewer_id, fragments=fragments,
                page=queue_page, console=console, batch_selection=batch_selection,
                pending_object_ids=pending_object_ids,
            )
        else:
            obj = next((row for row in snapshot_objects if row["object_id"] == chosen_object_id), None)
            if obj is None:
                raise ConsoleError("unknown_object")
            from src.review.knowledge_object_state_v1 import is_knowledge_object
            if is_knowledge_object(obj, review_path):
                from src.review.ko_review_page_v1 import render_review_page
                from src.review.review_passage_read_v1 import ReviewPassageInputs
                focused_inputs = read_inputs
                if focused_inputs is None:
                    local_bindings = read_review_bindings(console, chosen, objects=snapshot_objects)
                    local_fragments = console.review_source_fragments(chosen)
                    try:
                        console.open_source_passage(snapshot_id=chosen, object_id=chosen_object_id)
                        source_available = True
                    except ConsoleError:
                        source_available = False
                    focused_inputs = ReviewPassageInputs(chosen_row, snapshot_objects, local_bindings,
                        snapshot_revision, local_fragments, source_available)
                return render_review_page(console, account, focused_inputs, obj,
                    task=chosen_task, draft=draft, conflict=conflict,
                    origin_revision=review_revision, overview_url=overview_url, queue_page=queue_page)
            objects_html += '<h2>Kennisvoorstellen beoordelen</h2>'
            if review_revision and review_revision != snapshot_revision:
                objects_html += '<p class="banner warn" data-review-return-changed>De revisie is gewijzigd sinds je naar Vorming ging. Controleer het huidige voorstel en beoordeel deze versie opnieuw.</p>'
            detail_projection, route = _review_detail_projection(
                console, account, chosen, obj, snapshot_objects, review_path, read_inputs)
            context_html = ""
            if ('reviewer' in (account.get('roles') or [])
                    and reviewer_id in chosen_row.get('named_reviewers', [])
                    and not console.snapshot_is_published(chosen)):
                context_html = _source_context_panel(obj, snapshot_objects, chosen, projection=detail_projection)
            conflict_html = _review_conflict_html(conflict, current=obj, draft=draft)
            source_card = _source_context_card(console, chosen, obj, context_html,
                context_target=context_target, context_mode=context_mode, task=chosen_task,
                read_inputs=read_inputs)
            if source_card:
                objects_html += conflict_html + source_card
                if conflict:
                    for field, label in (("comment", "Niet opgeslagen toelichting"),
                                         ("proposed_correction", "Niet opgeslagen correctie")):
                        if draft.get(field):
                            objects_html += (f'<aside data-unsaved-review-draft><h3>{label}</h3>'
                                             f'<p>{_esc(draft[field])}</p></aside>')
            elif route and route.get("canonical_task") == "second_review":
                if route.get("actionable"):
                    objects_html += _render_second_review_card(
                        console,
                        chosen,
                        obj,
                        snapshot_objects,
                        review_path,
                        reviewer_id=reviewer_id,
                        snapshot_revision=snapshot_revision,
                        read_inputs=read_inputs,
                    )
                else:
                    objects_html += f"""
                      <p><a class="btn-secondary" href="/review?document={_esc(chosen)}">← Terug naar kennisvoorstellen</a></p>
                      <div class="banner warn">Deze tweede beoordeling moet door een andere onafhankelijke reviewer worden uitgevoerd.</div>
                    """
            elif chosen_task == "second_review":
                objects_html += _render_second_review_card(
                    console,
                    chosen,
                    obj,
                    snapshot_objects,
                    review_path,
                    reviewer_id=reviewer_id,
                    snapshot_revision=snapshot_revision,
                    read_inputs=read_inputs,
                )
            else:
                objects_html += _render_review_card(
                    console,
                    chosen,
                    obj,
                    snapshot_objects,
                    review_path,
                    draft,
                    conflict_html,
                    snapshot_revision,
                    chosen_task,
                    context_html=context_html,
                    read_inputs=read_inputs,
                )

    empty = '<p class="muted">Nog geen documenten om te reviewen.</p>' if not envelopes else ""
    return _page(
        f"""
            {_nav(account, "review")}
            <section class="room review-room">
              <h1>Review</h1>
              {_task_links("review")}
              {conflict_html if not chosen_object_id else ""}
              {"".join(cards) if not chosen else ""}
              {objects_html or empty}
              {evidence_link}
            </section>
            """
    )


def create_console_app(
    console: OperationsConsole,
    *,
    trusted_origin: str | None = None,
    api_access_store: Any | None = None,
) -> FastAPI:
    state = console
    install_ingest_limits(state)
    from src.console_entra_v1 import install_entra
    entra = install_entra(state, trusted_origin)
    access_store = api_access_store
    access_store_error = ""
    selected_access_mode = str(os.getenv("METIS_API_ACCESS_STORE", "legacy") or "legacy").strip().lower()
    if access_store is None and selected_access_mode == "postgres":
        try:
            access_store = PostgresApiAccessStore()
            access_store.verify_schema()
        except ApiAccessStoreError as exc:
            access_store_error = str(exc)
    app = FastAPI(
        title="V&VN Data Services Internal Operations Console",
        version=SERVICE_VERSION,
        description="Internal researcher/reviewer console. Not the Product API. Chat is not a room.",
    )
    if BRAND_DIR.is_dir():
        app.mount("/brand", StaticFiles(directory=str(BRAND_DIR)), name="brand")

    expected_origin = ""
    if trusted_origin is not None:
        parsed = urlsplit(str(trusted_origin).strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("console_trusted_origin_invalid")
        expected_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"

    @app.middleware("http")
    async def require_same_origin(request: Request, call_next):
        if expected_origin and request.url.path != "/mcp" and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            supplied = str(request.headers.get("origin") or "").strip().lower().rstrip("/")
            if supplied != expected_origin:
                return HTMLResponse(
                    "Cross-origin request blocked.",
                    status_code=403,
                )
        return await call_next(request)

    if entra is not None:
        from src.console_entra_routes_v1 import install_entra_routes
        install_entra_routes(app, state, entra, render_page=_page)

    def _current(request: Request) -> dict[str, Any] | None:
        scoped = getattr(request.state, 'view_check_account', None)
        if scoped is not None:
            return scoped
        token = request.cookies.get(COOKIE)
        try:
            return state.session_account(token)
        except ConsoleError as exc:
            if exc.code == "workflow_identity_unavailable":
                raise
            return None

    def _require(request: Request) -> dict[str, Any]:
        account = _current(request)
        if not account:
            raise ConsoleError("not_authenticated")
        return account

    @app.middleware("http")
    async def source_read_calculation(request: Request, call_next):
        if request.method == "GET":
            with source_reconstruction_scope(reuse_existing=True):
                return await call_next(request)
        return await call_next(request)

    from src.vorming.source_selection_ui_v1 import install as install_source_selection
    source_dispatcher = install_source_selection(app, state, _require, _page, _nav, _esc)
    # The controlled stop stays until the old AI start and worker paths are retired (#1017).
    from src.vorming.prose_transition_api_v1 import install as install_prose_transition
    install_prose_transition(app, state, _require)
    from src.vorming.human_annotation_ui_v1 import install as install_annotations
    install_annotations(app, state, _require, _page, _nav, _esc, dispatcher=source_dispatcher)
    from src.documents.test_document_deletion_ui_v1 import install as install_test_document_deletion
    install_test_document_deletion(app, state, _require, _page, _nav, _esc)

    from src.settings.metis_mcp_v1 import install_mcp
    install_mcp(app, state, entra, expected_origin, require_account=_require, render_page=_page, nav=_nav)
    from src.telemetry.routes import install_telemetry_routes
    install_telemetry_routes(app, require_account=_require)
    from src.settings.insight_v1 import install_insight_routes
    install_insight_routes(app, state, require_account=_require, render_page=_page, nav=_nav)
    from src.settings.view_check import install as install_view_checks
    install_view_checks(app, state, _require, _page, _nav)
    from src.care_companion_v1 import install as install_care_companion
    install_care_companion(app, state, _require)

    @app.exception_handler(ConsoleError)
    async def console_errors(_request: Request, exc: ConsoleError) -> HTMLResponse:
        # Only the body read is async; the session lookup and page rendering
        # are synchronous and must not hold the single worker's event loop.
        submitted_revision = None
        if (exc.code == SNAPSHOT_OBJECT_WRITE_CONFLICT and _request.url.path in {
                '/review/source-exclusions', '/review/source-group', '/review/source-group/reset'}):
            form = await _request.form()
            submitted_revision = str(form.get('snapshot_revision') or '')
        return await run_in_threadpool(_console_error_page, _request, exc, submitted_revision)

    def _console_error_page(_request: Request, exc: ConsoleError, submitted_revision: str | None) -> HTMLResponse:
        from src.console_entra_routes_v1 import identity_unavailable_response
        from src.request_diagnostics_v1 import current_request_id
        if exc.code == "workflow_document_unavailable":
            from src.request_diagnostics_v1 import note_handled_exception
            note_handled_exception(exc)
        else:
            note_handled_error(exc.code)
        if exc.code == "workflow_identity_unavailable":
            return identity_unavailable_response(_page)
        try:
            account = _current(_request)
        except ConsoleError:
            return identity_unavailable_response(_page)
        status = 401 if exc.code in {"not_authenticated", "invalid_credentials"} else 403 if "role_required" in exc.code or exc.code in {"entra_access_denied", "entra_local_auth_disabled"} else 400
        if submitted_revision is not None:
            from src.review.review_passage_read_v1 import PREFIX
            if submitted_revision.startswith(PREFIX):
                status = 409
        message = disposition_conflict_message(exc) or ERROR_COPY.get(exc.code, "Metis kon deze actie niet afronden. Controleer de huidige status voordat je opnieuw probeert. Blijft dit gebeuren? Meld het bij de beheerder.")
        filename_error = exc.code == "invalid_store_path" and _request.url.path == "/ingest"
        hint = f'<p class="field-help">{_esc(FILENAME_HINT)}</p>' if filename_error else ""
        processing_details = ""
        if account and exc.code.startswith("pre_review_llm_"):
            diagnostic = getattr(exc, "pre_review_diagnostics", {})
            reason = str(diagnostic.get("reason_code") or "")
            reference = str(diagnostic.get("reference") or "")
            if re.fullmatch(r"(?:semantic|recommendation|source_bound)_[a-z_]{1,100}", reason):
                processing_details += f'<p>Validatiereden: <code>{_esc(reason)}</code></p>'
            if re.fullmatch(r"[a-f0-9]{32}", reference):
                processing_details += f'<p>Verwerkingsreferentie: <code>{reference}</code></p>'
        back = (
            '<p><a href="/ingest">Terug naar Inleveren</a></p>'
            if _request.url.path == "/ingest" and account
            else '<p><a href="/">Naar mijn startpagina</a></p>' if account
            else '<p><a href="/login">Naar aanmelden</a></p>'
        )
        if account and _request.url.path == "/review/participants":
            document = _request.query_params.get("document") or getattr(_request.state, "review_participation_document", "")
            back = '<p><a href="/review?work=all">Terug naar reviewoverzicht</a></p>'
            if document:
                back += f'<p><a href="/review/participants?{_esc(urlencode({"document": document}))}">Terug naar deelnemersbeheer</a></p>'
        technical_details = (
            f'<details><summary>Technische informatie voor de beheerder</summary><code>{_esc(exc.code)}</code>{processing_details}</details>'
            if _request.url.path.startswith("/inzicht") else ""
        )
        if not technical_details and (exc.code.startswith(("pre_review_", "processing_"))):
            message = "De verwerking is niet beschikbaar. Deze taak kan nu niet worden uitgevoerd."
        body = _page(
            f"""
            {_nav(account)}
            <section class="room">
              <h1>Actie niet uitgevoerd</h1>
              <div class="banner err" data-error-code="{_esc(exc.code)}" data-request-id="{_esc(current_request_id() or "")}">{_esc(message)}</div>
              {hint}
              {technical_details}
              {back}
            </section>
            """
        )
        return HTMLResponse(body, status_code=status)

    install_home_routes(
        app, state, entra, current=_current,
        document_error=WorkflowDocumentStoreError, publication_error=CanonicalPublicationStoreError,
    )

    @app.get("/publicaties", response_class=HTMLResponse, include_in_schema=False)
    def active_publications(request: Request) -> HTMLResponse:
        from src.publication.publish_readiness_ui_v1 import active_publications_page

        return active_publications_page(state, _require(request))

    install_task_instructions(app, require=_require)

    install_settings_routes(
        app, state=state, require=_require,
        access_store=access_store, access_store_error=access_store_error,
    )

    install_console_info(app, require=_require)

    install_session_routes(app, state, entra)

    install_ingest_routes(app, state, require=_require)

    install_document_routes(app, state, require=_require)

    install_document_insight_routes(app, state, require=_require, read_evidence=read_processing_evidence)

    install_review_source_routes(app, state, require=_require)

    install_review_submit_route(app, state, require=_require, render_review_card=_render_review_card)

    install_source_group_routes(app, state, require=_require)

    install_review_structure_routes(app, state, require=_require, render_review_room=_render_review_room)

    install_second_review_route(app, state, require=_require)

    @app.post("/publish/document-release")
    def publish_document_release(
        request: Request,
        snapshot_id: str = Form(...),
        publish_confirmed: str = Form(""),
        expected_document_revision: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        if publish_confirmed != "yes":
            raise ConsoleError("publish_confirmation_required")
        with diagnostic_phase("publish_commit"):
            kwargs = {"expected_document_revision": expected_document_revision} if expected_document_revision else {}
            result = state.publish(actor_id=account["account_id"], snapshot_id=snapshot_id, **kwargs)
        if result.get("status") != "PASS":
            blockers = result.get("blockers") or ["object_tuple_required"]
            raise ConsoleError(str(blockers[0]))
        return RedirectResponse("/publish?published=yes", status_code=303)

    install_account_routes(app, state, entra, require=_require)

    from src.request_diagnostics_v1 import deployed_commit as _deployed_commit

    @app.get("/health")
    def health() -> dict[str, Any]:
        from src.console_release_v1 import console_release
        return {
            "status": "ok",
            "service": "operations-console",
            "version": SERVICE_VERSION,
            "product_version": console_release()["version"],
            "deployed_commit": _deployed_commit() or "not_recorded",
            "product_api": False,
            "chat_room": False,
            "nurse_frontend": False,
        }

    from src.settings.quality_metrics_app_v1 import install_quality_routes
    from src.settings.insight_v1 import insight_tabs
    install_quality_routes(app, state, _require, _page, nav=_nav, tabs=insight_tabs)
    from src.review.decision_review_ui_v1 import install_decision_review_routes
    install_decision_review_routes(app, state, _require, _page)
    from src.review.review_participation_ui_v1 import install_routes as install_participation_routes
    install_participation_routes(app, state, _require, _page)
    return app
