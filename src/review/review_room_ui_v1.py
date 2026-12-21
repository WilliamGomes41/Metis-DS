"""Render document tasks and individual review from the same captured source inputs."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from src.console_error import ConsoleError
from src.console_presentation_v1 import (
    _document_card_heading, _esc, _nav, _page, _review_conflict_html,
    _review_formation_notice, _sanitize_review_draft, _task_links,
)
from src.operations_console_v1 import OperationsConsole
from src.request_diagnostics_v1 import diagnostic_phase
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.first_review_card_ui_v1 import _render_review_card
from src.review.knowledge_object_state_v1 import is_knowledge_object
from src.review.ko_review_page_v1 import render_review_page
from src.review.review_duty_v1 import reviewer_route_for
from src.review.review_index_ui_v1 import _render_review_index
from src.review.review_passage_read_v1 import ReviewPassageInputs, read_pending_review_ids, read_review_bindings
from src.review.review_source_context_ui_v1 import _source_context_card, _source_context_panel
from src.review.review_task_v1 import normalize_review_task
from src.review.second_review_ui_v1 import _render_second_review_card
from src.vorming import prepared_source_views_v1
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.vorming.source_containers_v1 import source_accountability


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


def _review_document_source_inputs(console, snapshot_id, objects, read_inputs):
    """Share captured bindings and full source across status and document tasks."""
    if read_inputs is not None:
        return read_inputs.bindings, read_inputs.fragments
    fragments = console.review_source_fragments(snapshot_id)
    if fragments is not None:
        fragments = prepared_source_views_v1.prepare(fragments).fragments
    return read_review_bindings(console, snapshot_id, objects=objects), fragments


def _review_detail_projection(console, account, snapshot_id, obj, objects, review_path, read_inputs):
    """Project source context and actor route from the same captured read inputs."""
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
    workboard_params: dict[str, str | int] | None = None,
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
        overview_url = ""
        if workboard_params is None:
            back = '<a class="btn-secondary" href="/review">Ander document kiezen</a>'
        else:
            params = {"document": chosen, "q": "", "page": 1, **workboard_params}
            href = "/review?" + urlencode(params)
            back = f'<a class="btn-secondary" href="{_esc(href)}">Terug naar documenten</a>'
            if workboard_params:
                overview_url = href
        objects_html = (
            f'<div class="doc-card review-document-card">'
            '<div class="review-document-card-top"><span class="review-document-kicker">Document in review</span>'
            f'{back}</div>'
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
                workboard_params=workboard_params,
                pending_object_ids=pending_object_ids,
            )
        else:
            obj = next((row for row in snapshot_objects if row["object_id"] == chosen_object_id), None)
            if obj is None:
                raise ConsoleError("unknown_object")
            if is_knowledge_object(obj, review_path):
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
