"""Review task overview, passage groups and navigation for a snapshot."""
from __future__ import annotations

from typing import Any

from src.console_presentation_v1 import _esc, _review_is_final
from src.object_taxonomy_v1 import review_priority_rank
from src.operations_console_v1 import OperationsConsole, review_lane, review_row_status, review_row_title
from src.review import review_interaction_v1
from src.review.knowledge_object_state_v1 import derive_ko_state
from src.review.knowledge_path_v1 import is_structural_projection
from src.review.proportionate_review_v1 import (
    ProportionateReviewConsole,
    render_normal_risk_batch_panel,
    review_queue_page as _review_queue_page,
)
from src.review.review_card_context_ui_v1 import _review_context_block
from src.review.review_duty_v1 import review_duty_for, reviewer_route_for
from src.review.review_inventory_ui_v1 import _review_inventory, _review_task_header, _snapshot_revision_input
from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
from src.review.review_task_v1 import REVIEW_TASKS, normalize_review_task
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.confirmed_document_structure_v1 import confirmed_section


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
    workboard_params: dict[str, str | int] | None = None,
    expected_source_list: str = "",
    pending_object_ids: frozenset[str] = frozenset(),
) -> str:
    task = normalize_review_task(task)
    bindings = list(bindings) if bindings is not None else None
    if task in {"inventory", "disposition", "waiting", "repair"}:
        return _review_inventory(snapshot_id, snapshot_objects, review_path=review_path,
                                 bindings=bindings, reviewer_id=reviewer_id, task=task,
                                 snapshot_revision=snapshot_revision, fragments=fragments, page=page,
                                 workboard_params=workboard_params,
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
                source_inputs=(bindings, fragments), page=page, workboard_params=workboard_params)
        panels = []
        for lane in ("contextual", "second_review"):
            title, guidance = REVIEW_TASK_COPY[lane]
            if lane == "second_review":
                title, guidance = "Onafhankelijke tweede beoordeling", ""
            queue = _review_route_objects(eligible, review_path=review_path,
                bindings=bindings, reviewer_id=reviewer_id, canonical_task=lane, fragments=fragments, routes=routes)
            visible, navigation = _review_queue_page(queue, snapshot_id, lane, page, label='kennisobjecten',
                                                     workboard_params=workboard_params)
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
