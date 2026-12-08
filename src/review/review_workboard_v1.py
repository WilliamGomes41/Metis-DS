"""Direct reviewer workspace over the existing review queues.

The assigned-document projection supplies inline document choice and opens
available work directly. No review state, priority store or assignment model
is added; explicit task links continue to use the existing review room.
"""
from __future__ import annotations

from src.request_diagnostics_v1 import diagnostic_count, diagnostic_phase

import html
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

import src.operations_console_app as console_ui
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.four_eyes_v1 import is_forbidden_reviewer
from src.documents.document_status_ui_v1 import current_document_lifecycle_status
from src.operations_console_app import (
    COOKIE,
    requested_review_task,
    _esc,
    _nav,
    _page,
    _render_review_room,
    _review_is_final,
)
from src.operations_console_v1 import PRE_REVIEW_BLOCKED, ConsoleError, OperationsConsole, review_stacks, slow_review_duty
from src.review.proportionate_review_v1 import (
    ProportionateReviewConsole,
)
from src.publication.publication_readiness_v1 import source_passage_closure, review_followup_queues
from src.review.review_duty_v1 import review_work_projection
from src.review.review_interaction_v1 import _is_decision_event
from src.review.review_ledger import read_events
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope


REVIEW_TASK_COPY = {
    "structure": ("Paden controleren", "Controleer de paden van de beslisboom"),
    "contextual": (
        "Per kennisobject beoordelen",
        "Controleer ieder kennisobject aan de hand van de bron en de voorwaarden, uitzonderingen of onderbouwing die erbij horen.",
    ),
    "batch": (
        "Vergelijkbare kennisobjecten samen bevestigen",
        "Controleer elk kennisobject in de groep voordat je je selectie samen bevestigt.",
    ),
    "second_review": (
        "Tweede beoordeling",
        "Beoordeel onafhankelijk exact dezelfde goedgekeurde objectversie",
    ),
    "disposition": (
        "Bronpassages afhandelen",
        "Bepaal wat met de nog open bronpassages moet gebeuren",
    ),
}


@diagnostic_phase("authorization")
def _current_account(console: OperationsConsole, request: Request) -> dict[str, Any]:
    scoped = getattr(request.state, 'view_check_account', None)
    if scoped is not None:
        return scoped
    token = request.cookies.get(COOKIE)
    try:
        return console.session_account(token)
    except ConsoleError as exc:
        raise ConsoleError("not_authenticated") from exc


def _assigned_to_reviewer(envelope: dict[str, Any], account_id: str) -> bool:
    return account_id in set(envelope.get("named_reviewers") or [])


def _fallback_lifecycle_status() -> dict[str, str]:
    return {
        "workflow_status": "processing",
        "release_status": "none",
        "serving_status": "inactive",
        "presentation_status": "processing",
    }


def _lifecycle_for_work_item(
    console: OperationsConsole,
    snapshot_id: str,
) -> dict[str, str]:
    cached = current_document_lifecycle_status(snapshot_id)
    if cached is not None:
        return cached
    try:
        return dict(console.document_lifecycle_status(snapshot_id))  # type: ignore[attr-defined]
    except AttributeError:
        return _fallback_lifecycle_status()


def _work_item_from_counts(
    *,
    envelope: dict[str, Any],
    snapshot_id: str,
    lifecycle_status: dict[str, str],
    heading_pending: int,
    individual_pending: int,
    normal_passages: int,
    normal_batches: int,
    blocked_count: int,
    closure_gap_ids: list[str],
    closure_gap_count: int,
    source_passage_review_complete: bool,
    review_duties: int,
    first_review_duties: int,
    second_review_duties: int,
    structure_review_duties: int,
    contextual_review_duties: int,
    batch_review_duties: int,
    actionable_review_duties: int | None = None,
    waiting_for_reviewer_duties: int = 0,
    actionable_structure_duties: int | None = None,
    actionable_contextual_duties: int | None = None,
    actionable_batch_duties: int | None = None,
    actionable_second_review_duties: int = 0,
) -> dict[str, Any]:
    remaining = review_duties

    effective_actionable = (
        review_duties
        if actionable_review_duties is None
        else actionable_review_duties
    )
    task_counts = (
        ("structure", (structure_review_duties if actionable_structure_duties is None else actionable_structure_duties)
         if _review_path_of(envelope) == "boom" else 0),
        ("contextual", contextual_review_duties if actionable_contextual_duties is None else actionable_contextual_duties),
        ("batch", batch_review_duties if actionable_batch_duties is None else actionable_batch_duties),
        ("second_review", actionable_second_review_duties),
    )
    next_task = next((task for task, pending in task_counts if pending), "")
    if not next_task and closure_gap_count:
        next_task = "disposition"

    meaningful_status = str(lifecycle_status["presentation_status"])
    if lifecycle_status["workflow_status"] == "closed":
        # Historical release truth wins over stale reviewer rows. Repair 2/2b
        # makes this WorkingRevision immutable, so the workboard must not offer
        # a continuation into review even if legacy rows remain unresolved.
        work_state = "complete"
        next_task = ""
    elif effective_actionable:
        work_state = "review"
    elif review_duties and waiting_for_reviewer_duties:
        work_state = "waiting_for_reviewer"
    elif closure_gap_count:
        work_state = "disposition"
    elif blocked_count:
        work_state = "technical_repair"
    elif meaningful_status == "blocked":
        work_state = "publication_blocked"
    else:
        work_state = "complete"

    next_title, next_description = REVIEW_TASK_COPY.get(next_task, ("", ""))
    next_href = (
        f"/review?document={quote(snapshot_id, safe='')}&task={quote(next_task, safe='')}"
        if next_task
        else ""
    )

    return {
        "snapshot_id": snapshot_id,
        "envelope": envelope,
        "lifecycle_status": lifecycle_status,
        "meaningful_status": meaningful_status,
        "work_state": work_state,
        "remaining_review_items": remaining,
        "review_duties": review_duties,
        "first_review_duties": first_review_duties,
        "second_review_duties": second_review_duties,
        "structure_review_duties": structure_review_duties,
        "contextual_review_duties": contextual_review_duties,
        "batch_review_duties": batch_review_duties,
        "actionable_review_duties": (
            review_duties
            if actionable_review_duties is None
            else actionable_review_duties
        ),
        "waiting_for_reviewer_duties": waiting_for_reviewer_duties,
        "actionable_structure_duties": (
            structure_review_duties
            if actionable_structure_duties is None
            else actionable_structure_duties
        ),
        "actionable_contextual_duties": (
            contextual_review_duties
            if actionable_contextual_duties is None
            else actionable_contextual_duties
        ),
        "actionable_batch_duties": (
            batch_review_duties
            if actionable_batch_duties is None
            else actionable_batch_duties
        ),
        "actionable_second_review_duties": actionable_second_review_duties,
        "disposition_duties": closure_gap_count,
        "repair_duties": blocked_count,
        "heading_pending": heading_pending,
        "individual_pending": individual_pending,
        "normal_passages": normal_passages,
        "normal_batches": normal_batches,
        "blocked_count": blocked_count,
        "closure_gap_ids": closure_gap_ids,
        "closure_gap_count": closure_gap_count,
        "source_passage_review_complete": source_passage_review_complete,
        "next_task": next_task,
        "next_title": next_title,
        "next_description": next_description,
        "next_href": next_href,
    }


@dataclass(frozen=True)
class ReviewWorkInputs:
    """Disposable, already authorized inputs for one read projection.

    Consumers must not mutate these call-local values. They are never reused by
    a command or retained between requests.
    """

    objects: list[dict[str, Any]]
    bindings: list[dict[str, Any]]
    lifecycle_status: dict[str, str]
    published: bool
    sources: Any = None
    graph_inventory: Any = None
    pending_object_ids: frozenset[str] = frozenset()


@source_reconstruction_scope(reuse_existing=True)
def review_work_item(
    console: OperationsConsole,
    *,
    account: dict[str, Any],
    envelope: dict[str, Any],
    inputs: ReviewWorkInputs | None = None,
) -> dict[str, Any] | None:
    """Summarize one assigned document using the existing Review queues."""
    account_id = str(account.get("account_id") or "")
    if not account_id or not _assigned_to_reviewer(envelope, account_id):
        return None
    if str(envelope.get("publication_eligibility") or "") == PRE_REVIEW_BLOCKED:
        return None

    snapshot_id = str(envelope.get("snapshot_id") or "")
    if not snapshot_id:
        return None

    objects = inputs.objects if inputs is not None else console.snapshot_objects(snapshot_id)
    bindings: list[dict[str, Any]] | None
    if inputs is not None:
        bindings = inputs.bindings
    else:
        try:
            bindings = console.object_review_bindings(snapshot_id)
        except AttributeError:
            bindings = None

    fragments = (inputs.sources if inputs is not None and inputs.sources is not None
                 else console.review_source_fragments(snapshot_id, envelope=envelope))
    if fragments is not None and not (inputs is not None and inputs.sources is not None):
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(fragments).fragments

    review_path = review_path_for_klasse(str(envelope.get("class") or ""))
    headings = review_stacks(objects, review_path=review_path)[0] if review_path == "boom" else []
    open_headings = [row for row in headings if not _review_is_final(row)]
    heading_pending = len(open_headings)

    pending_object_ids = inputs.pending_object_ids if inputs is not None else frozenset()
    if inputs is None:
        reader = getattr(getattr(console, 'workflow_document_store', None), 'pending_annotation_review_objects', None)
        if reader is not None:
            pending_object_ids = reader([snapshot_id])[snapshot_id]
    reviewable = [obj for obj in objects if obj['object_id'] not in pending_object_ids]
    duties, duty_counts, route_counts = review_work_projection(
        reviewable, review_path=review_path, reviewer_id=account_id,
        bindings=bindings, fragments=fragments)
    from src.operations_console_v1 import slow_review_kind
    from src.object_taxonomy_v1 import review_priority_rank
    if review_path == 'boom':
        duty = slow_review_duty(reviewable, review_path=review_path, bindings=bindings, fragments=fragments)
        regular_individual = []
    else:
        duty = sorted([obj for obj in objects if obj['object_id'] in duties
                       and slow_review_kind(obj, review_path=review_path)], key=review_priority_rank)
        regular_individual = sorted([obj for obj in objects if obj['object_id'] in duties
            and duties[obj['object_id']]['lane'] != 'batch'
            and not slow_review_kind(obj, review_path=review_path)], key=review_priority_rank)
    individual = [*duty, *regular_individual]
    open_individual = [row for row in individual if not _review_is_final(row)]
    individual_pending = len(open_individual)

    normal_passages = 0
    normal_batches = 0
    if isinstance(console, ProportionateReviewConsole):
        from collections import Counter
        from src.review.proportionate_review_v1 import _section_key, _batch_type, NORMAL_RISK_BATCH_MAX
        groups = Counter((_section_key(obj), _batch_type(obj)) for obj in objects
            if review_path != 'boom' and obj['object_id'] in duties
            and duties[obj['object_id']]['stage'] == 'first_review'
            and duties[obj['object_id']]['lane'] == 'batch')
        normal_passages = sum(groups.values())
        normal_batches = sum((n + NORMAL_RISK_BATCH_MAX - 1) // NORMAL_RISK_BATCH_MAX
                             for n in groups.values())

    from src.vorming.source_containers_v1 import source_accountability
    projection = source_accountability(objects, review_path=review_path, bindings=bindings, fragments=fragments)
    closure = source_passage_closure(objects, projection=projection)
    followups = review_followup_queues(objects, review_path=review_path, projection=projection)
    blocked_count = len(followups["repair"])
    closure_gap_ids = [str(obj["object_id"]) for obj in followups["disposition"]]

    if bindings is None:
        route_counts = {
            "actionable_review_duties": duty_counts["review_duties"],
            "waiting_for_reviewer_duties": 0,
            "actionable_structure_duties": duty_counts["structure_review_duties"],
            "actionable_contextual_duties": duty_counts["contextual_review_duties"],
            "actionable_batch_duties": duty_counts["batch_review_duties"],
            "actionable_second_review_duties": duty_counts["second_review_duties"],
        }

    item = _work_item_from_counts(
        envelope=envelope,
        snapshot_id=snapshot_id,
        lifecycle_status=(inputs.lifecycle_status if inputs is not None
                          else _lifecycle_for_work_item(console, snapshot_id)),
        heading_pending=heading_pending,
        individual_pending=individual_pending,
        normal_passages=normal_passages,
        normal_batches=normal_batches,
        blocked_count=blocked_count,
        closure_gap_ids=closure_gap_ids,
        closure_gap_count=len(closure_gap_ids),
        source_passage_review_complete=bool(closure["source_passage_review_complete"]),
        **duty_counts,
        **route_counts,
    )
    item["heading_total"] = len(headings)
    item["individual_total"] = console_ui._lane_total(
        objects, review_path=review_path, lane="contextual", open_rows=individual)
    item["progress"] = console_ui._review_progress_summary(objects)
    item["knowledge_progress"] = console_ui.knowledge_progress(objects, review_path=review_path)
    item["has_review_decision"] = any(
        str((obj.get("governance") or {}).get("validated_by") or "").strip()
        and not is_forbidden_reviewer(str(obj["governance"]["validated_by"]))
        and (obj.get("governance") or {}).get("review_snapshot_hash")
        for obj in objects
    )
    published = inputs.published if inputs is not None else (
        console.snapshot_is_published(snapshot_id) if "decision_graph" in envelope else False
    )
    if "decision_graph" in envelope and not published:
        from src.vorming.decision_graph_v1 import publication_issues, review_target
        inventory = inputs.graph_inventory if inputs is not None else None
        graph_issues = (publication_issues(envelope, objects, inventory=inventory)
                        if inventory is not None else publication_issues(envelope, objects))
        target = review_target(envelope["decision_graph"], objects, envelope["review_policy"])
        actor_confirmed = any(r["reviewer_id"] == account_id and r.get("target") == target
                              for r in envelope.get("decision_graph_reviews", []))
        if graph_issues == ["decision_graph_review_incomplete"] and actor_confirmed:
            item["work_state"] = "waiting_for_reviewer"
            item["next_href"] = ""
            item["next_title"] = "Wachten op vereiste mede-review"
        elif graph_issues:
            item["work_state"] = "review"
            item["next_href"] = f"/review/decision-graph?document={quote(snapshot_id, safe='')}"
            item["next_title"] = "Beslisroutes controleren"
    return item



@diagnostic_phase("review_work_items")
def review_workboard_items(
    console: OperationsConsole,
    *,
    account: dict[str, Any],
    summaries: dict[str, dict[str, Any]] | None = None,
    lifecycle_statuses: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Return only documents assigned to the current reviewer, in store order."""
    account_id = str(account.get("account_id") or "")
    summary_reader = getattr(console, "review_workboard_summaries", None)
    if account_id and (summaries is not None or callable(summary_reader)):
        if summaries is None:
            summaries = summary_reader(account_id)
        items: list[dict[str, Any]] = []
        for snapshot_id, summary in summaries.items():
            envelope = {"snapshot_id": snapshot_id, **summary["envelope"]}
            if str(envelope.get("publication_eligibility") or "") == PRE_REVIEW_BLOCKED:
                continue
            if "work_item" in summary or envelope.get("review_policy"):
                item = (summary["work_item"] if "work_item" in summary else
                        review_work_item(console, envelope=envelope, account=account))
                if item is not None:
                    items.append(item)
                continue
            tree = _review_path_of(envelope) == "boom"
            heading_pending = int(summary.get("heading_pending") or 0) if tree else 0
            closure_gap_count = int(summary.get("closure_gap_count") or 0)
            closure_gap_first = str(summary.get("closure_gap_first") or "")
            closure_gap_ids = [closure_gap_first] if closure_gap_count and closure_gap_first else []
            items.append(
                _work_item_from_counts(
                    envelope=envelope,
                    snapshot_id=snapshot_id,
                    lifecycle_status=(lifecycle_statuses[snapshot_id] if lifecycle_statuses is not None
                                      else _lifecycle_for_work_item(console, snapshot_id)),
                    heading_pending=heading_pending,
                    individual_pending=int(summary.get("individual_pending") or 0),
                    normal_passages=int(summary.get("normal_passages") or 0),
                    normal_batches=int(summary.get("normal_batches") or 0),
                    blocked_count=int(summary.get("blocked_count") or 0),
                    closure_gap_ids=closure_gap_ids,
                    closure_gap_count=closure_gap_count,
                    source_passage_review_complete=bool(
                        summary.get("source_passage_review_complete")
                    ),
                    review_duties=(
                        int(summary.get("review_duties") or 0)
                        if "review_duties" in summary
                        else heading_pending
                        + int(summary.get("individual_pending") or 0)
                        + int(summary.get("normal_passages") or 0)
                    ),
                    first_review_duties=(
                        int(summary.get("first_review_duties") or 0)
                        if "first_review_duties" in summary
                        else heading_pending
                        + int(summary.get("individual_pending") or 0)
                        + int(summary.get("normal_passages") or 0)
                    ),
                    second_review_duties=int(summary.get("second_review_duties") or 0),
                    structure_review_duties=(
                        int(summary.get("structure_review_duties") or 0)
                        if tree and "structure_review_duties" in summary
                        else heading_pending
                    ),
                    contextual_review_duties=(
                        int(summary.get("contextual_review_duties") or 0)
                        if "contextual_review_duties" in summary
                        else int(summary.get("individual_pending") or 0)
                    ),
                    batch_review_duties=(
                        int(summary.get("batch_review_duties") or 0)
                        if "batch_review_duties" in summary
                        else int(summary.get("normal_passages") or 0)
                    ),
                    actionable_review_duties=(
                        int(summary.get("actionable_review_duties") or 0)
                        if "actionable_review_duties" in summary
                        else None
                    ),
                    waiting_for_reviewer_duties=int(
                        summary.get("waiting_for_reviewer_duties") or 0
                    ),
                    actionable_structure_duties=(
                        int(summary.get("actionable_structure_duties") or 0)
                        if tree and "actionable_structure_duties" in summary
                        else None
                    ),
                    actionable_contextual_duties=(
                        int(summary.get("actionable_contextual_duties") or 0)
                        if "actionable_contextual_duties" in summary
                        else None
                    ),
                    actionable_batch_duties=(
                        int(summary.get("actionable_batch_duties") or 0)
                        if "actionable_batch_duties" in summary
                        else None
                    ),
                    actionable_second_review_duties=int(
                        summary.get("actionable_second_review_duties") or 0
                    ),
                )
            )
            items[-1]["summary"] = summary
        return items

    return [
        item
        for envelope in console.list_document_cards()
        if (item := review_work_item(console, account=account, envelope=envelope)) is not None
    ]


def _personal_review_view(item: dict[str, Any]) -> dict[str, Any]:
    """Disposable landing presentation; existing duties/routes remain authority."""
    if 'unavailable' in item:
        return dict(state='unavailable', opened=None, first=None, second=None, href='', graph=False)
    closed = item['lifecycle_status']['workflow_status'] == 'closed'
    opened = 0 if closed else int(item.get('actionable_review_duties') or 0)
    second = 0 if closed else int(item.get('actionable_second_review_duties') or 0)
    href = ''
    label = ''
    graph = str(item.get('next_href') or '').startswith('/review/decision-graph?')
    if not closed and graph and item['work_state'] == 'review':
        href = item['next_href']
        label = item['next_title']
    elif opened:
        # Preserve the existing relative lane order; prose headings belong to Vorming.
        tasks = []
        if _review_path_of(item['envelope']) == 'boom':
            tasks.append(('structure', int(item.get('actionable_structure_duties') or 0)))
        tasks.extend([
            ('contextual', int(item.get('actionable_contextual_duties') or 0)),
            ('batch', int(item.get('actionable_batch_duties') or 0)),
            ('second_review', second),
        ])
        task = next((name for name, count in tasks if count), '')
        if task:
            href = '/review?' + urlencode({'document': item['snapshot_id'], 'task': task})
            label = REVIEW_TASK_COPY[task][0]
    if href:
        state = 'review'
    elif not closed and (int(item.get('review_duties') or 0)
                         or item['work_state'] == 'waiting_for_reviewer'):
        state = 'waiting'
    else:
        state = 'complete'
    return dict(state=state, opened=opened, first=opened - second, second=second, href=href, graph=graph, label=label)


def dashboard_review(console: OperationsConsole, account: dict[str, Any]) -> tuple[int | None, list[dict[str, str]]]:
    """The open object count and personal actions within the Review workboard scope."""
    items = review_workboard_items(console, account=account)
    total = 0
    complete = True
    actions = []
    for item in items:
        if 'unavailable' in item:
            complete = False
            continue
        if item['lifecycle_status']['workflow_status'] == 'closed':
            continue
        total += item['review_duties']
        view = _personal_review_view(item)
        if view['href']:
            envelope = item['envelope']
            actions.append({
                'title': envelope['title'], 'version': envelope['version'], 'href': view['href'],
                'label': view['label'] or 'Naar beoordeling',
            })
    return total if complete else None, actions


def _workboard_card(item: dict[str, Any], *, started: bool = False,
                    observed_at: str = '', q: str = '', page: int = 1, theme: str = '') -> str:
    """One visible personal action over one existing actor-specific work item."""
    sid = str(item['snapshot_id'])
    evidence_href = '/tree?' + urlencode({'document': sid}) + '#bewijs'
    evidence = f'<p><a href="{_esc(evidence_href)}">Verklaring en bewijs in Documenten</a></p>'
    if 'unavailable' in item:
        envelope = item['envelope']
        return ('<article class="doc-card" data-workboard-document="' + _esc(item['snapshot_id']) +
                '" data-personal-state="unavailable"><h2>' + _esc(envelope.get('title') or 'Document') +
                '</h2><p>De actuele kaartgegevens zijn niet beschikbaar. Het aantal open beoordelingen is onbekend.</p>'
                + evidence + '</article>')
    envelope, lifecycle = item['envelope'], item['lifecycle_status']
    view = _personal_review_view(item)
    inventory = ('<a data-review-inventory href="/review?' +
                 _esc(urlencode({'document': sid, 'task': 'inventory',
                                 **_workboard_return_params(q=q, page=page, theme=theme)})) +
                 '">Bekijk jouw open kennisobjecten</a>')
    if view['href']:
        params = {'q': q, 'page': page}
        if theme:
            params['theme'] = theme
        href = view['href'] + '&' + urlencode(params)
        title = 'Verder beoordelen' if started else 'Beginnen'
        action = (f'<a class="btn-primary" data-personal-review-action href="{_esc(href)}">{title}</a>'
                  + '<p>' + inventory + '</p>')
    else:
        action = ''
    if view['state'] == 'waiting':
        summary = '<p class="lead">Wachten op een andere reviewer.</p>'
    elif view['state'] == 'complete':
        summary = '<p class="lead">Geen open beoordeling voor jou.</p>'
    elif view['graph'] and not view['opened']:
        summary = '<p class="lead">De beslisroutes vragen jouw beoordeling.</p>'
    else:
        summary = ('<p class="lead">Voor jou open: <b data-personal-open>' + str(view['opened']) + '</b></p>'
                   '<p>Eerste beoordeling: <b data-personal-first>' + str(view['first']) + '</b> · '
                   'Tweede beoordeling: <b data-personal-second>' + str(view['second']) + '</b></p>')
    scope = ''
    if view['opened']:
        count_scope = console_ui.count_scope_label(envelope.get('version'), observed_at=observed_at or _observed_at())
        scope = f'<p class="muted" data-count-scope>{_esc(count_scope)}</p>'
    source_notice = ('<p class="muted" data-card-source-check>Gebaseerd op de geverifieerde extractie. '
                     'De oorspronkelijke bron wordt bij openen en beoordelen gecontroleerd.</p>'
                     if envelope.get('_compact_review_card') else '')
    return ('<article class="doc-card" data-workboard-document="' + _esc(sid) +
            '" data-personal-state="' + view['state'] + '" data-workflow-status="' + _esc(lifecycle['workflow_status']) + '">'
            '<h2>' + _esc(str(envelope.get('title') or 'Document')) + '</h2>'
            + scope + summary + action + source_notice + evidence + '</article>')


def _started_reviews(console: OperationsConsole, account: dict[str, Any], snapshot_ids: list[str]) -> set[str]:
    if not snapshot_ids:
        return set()
    ledger_path = getattr(console, '_ledger_path', None)
    store = getattr(console, 'workflow_review_store', None)
    reader = getattr(store, 'read_review_participation_events', None)
    if not callable(reader):
        reader = getattr(store, 'read_events_for_snapshots', None)
    history = (reader(snapshot_ids) if callable(reader) else
               read_events(ledger_path) if ledger_path is not None else [])
    started = set()
    for event in history:
        if not (_is_decision_event(event) or event.get('event_type') == 'review_audit_evidence'):
            continue
        details = event.get('details') or {}
        reviewer = str(details.get('reviewer_id') or details.get('reviewer_account_id') or '')
        actor = str(event.get('actor') or '').strip()
        own = (reviewer == account['account_id'] if reviewer else
               actor in {account['account_id'], account.get('username')})
        if own and not is_forbidden_reviewer(actor):
            started.add(str(details.get('snapshot_id') or ''))
    return started


@diagnostic_phase("review_render")
def _workboard_page(console: OperationsConsole, *, account: dict[str, Any],
                    snapshot_id: str = '', q: str = '', page: int = 1, theme: str = '') -> str | RedirectResponse:
    """Personal document choice over the existing authorized review projection."""
    if 'reviewer' not in set(account.get('roles') or []):
        if snapshot_id and account['account_id'] not in console._envelope(snapshot_id)['named_reviewers']:
            return RedirectResponse('/review/trajectory?' + urlencode({'document': snapshot_id}), status_code=303)
        raise ConsoleError('reviewer_role_required')
    summary_reader = getattr(console, 'review_workboard_summaries', None)
    enrich = getattr(console, '_enrich_review_workboard_summaries', None)
    summaries = None
    if callable(summary_reader) and callable(enrich):
        summaries = summary_reader(account['account_id'], snapshot_id=snapshot_id or None, metadata_only=True)
        envelopes = [summary['envelope'] for summary in summaries.values()]
        items = []
    elif snapshot_id and callable(summary_reader):
        items = review_workboard_items(console, account=account,
                                       summaries=summary_reader(account['account_id'], snapshot_id))
        envelopes = [item['envelope'] for item in items]
    elif snapshot_id:
        item = review_work_item(console, account=account, envelope=console._envelope(snapshot_id))
        items = [item] if item else []
        envelopes = [item['envelope'] for item in items]
    else:
        items = review_workboard_items(console, account=account)
        envelopes = [item['envelope'] for item in items]

    if snapshot_id and not envelopes:
        # Distinguish an unknown document, a trajectory reader and a blocked assignment.
        envelope = console._envelope(snapshot_id)
        if account['account_id'] not in envelope['named_reviewers']:
            return RedirectResponse('/review/trajectory?' + urlencode({'document': snapshot_id}), status_code=303)
        raise ConsoleError('reviewer_not_named_on_snapshot')
    if not snapshot_id:
        # One bounded page over all assigned documents: only these are enriched.
        envelopes.sort(key=lambda row: (row.get('acquired_at') or '', row['snapshot_id']))
        filtered = [row for row in envelopes if not theme or row.get('family') == theme]
        visible, controls = console_ui._document_list_page(
            filtered, q=q, page=page, path='/review', quiet_single_page=True,
        )
        if summaries is not None:
            selected = {row['snapshot_id']: summaries[row['snapshot_id']] for row in visible}
            enrich(account['account_id'], selected)
            items = review_workboard_items(console, account=account, summaries=selected)
        by_id = {item['snapshot_id']: item for item in items}
        page_items = [by_id[row['snapshot_id']] for row in visible if row['snapshot_id'] in by_id]
        return _personal_workboard_landing(console, account, page_items, rows=envelopes, controls=controls,
                                           q=q, page=page, theme=theme)
    if summaries is not None:
        enrich(account['account_id'], summaries)
        items = review_workboard_items(console, account=account, summaries=summaries)
    if not items:
        raise ConsoleError('reviewer_not_named_on_snapshot')

    started = _started_reviews(console, account, [snapshot_id])
    item = items[0]
    state = _personal_review_view(item)['state']
    body = ''
    if state in {'waiting', 'complete'}:
        body = '<p class="review-empty" data-personal-empty>Op deze pagina heb je geen uitvoerbare beoordelingen.</p>'
    title = 'Jouw open beoordelingen' if state == 'review' else _OTHER_REVIEW_STATUSES[state]
    body += (f'<section data-personal-group="{state}"><h2>{title}</h2><div class="doc-list">'
             + _workboard_card(item, started=snapshot_id in started, observed_at=_observed_at(),
                               q=q, page=page, theme=theme)
             + '</div></section>')
    back_params = _workboard_return_params(q=q, page=page, theme=theme)
    back = '/review' + ('?' + urlencode(back_params) if back_params else '')
    return _page(_nav(account, 'review') + '<section class="room review-room"><h1>Review</h1>'
        + console_ui._task_links('review')
        + f'<p><a href="{_esc(back)}">Terug naar Mijn reviewwerk</a></p>' + body + '</section>',
        title='Review — Metis', stylesheets=('review-workboard.css',))


_OTHER_REVIEW_STATUSES = {
    'waiting': 'Wachten op anderen',
    'complete': 'Geen open werk voor jou',
    'unavailable': 'Kaartgegevens niet beschikbaar',
}


def _workboard_return_params(*, q: str, page: int, theme: str) -> dict[str, str | int]:
    return {key: value for key, value in (('q', q), ('page', page if page > 1 else 0), ('theme', theme)) if value}


def _personal_review_row(item: dict[str, Any], view: dict[str, Any], *, started: bool,
                         return_params: dict[str, str | int]) -> str:
    envelope = item['envelope']
    title = _esc(envelope.get('title') or 'Document')
    if view['graph'] and not view['opened']:
        summary = 'De beslisroutes vragen jouw beoordeling.'
    else:
        summary = (f'<span data-personal-open>{view["opened"]}</span> open · '
                   f'<span data-personal-first>{view["first"]}</span> eerste · '
                   f'<span data-personal-second>{view["second"]}</span> tweede')
    href = view['href'] + ('&' + urlencode(return_params) if return_params else '')
    action = 'Verder beoordelen' if started else 'Beginnen'
    return (
        f'<article class="review-workboard-row" data-workboard-document="{_esc(item["snapshot_id"])}" '
        f'data-personal-state="review"><div><h3>{title}</h3>'
        f'<span> · Versie {_esc(envelope["version"])}</span>'
        f'<p>{summary}</p></div>'
        f'<a class="btn-primary" data-personal-review-action href="{_esc(href)}" '
        f'aria-label="{action} — {title}">{action}</a></article>'
    )


def _other_review_row(item: dict[str, Any], state: str) -> str:
    sid = item['snapshot_id']
    title = _esc(item['envelope'].get('title') or 'Document')
    href = '/tree?' + urlencode({'document': sid}) + '#bewijs'
    return (
        f'<article class="review-workboard-row" data-workboard-document="{_esc(sid)}" '
        f'data-personal-state="{state}"><h3>{title}</h3>'
        f'<p>{_OTHER_REVIEW_STATUSES[state]}</p>'
        f'<a data-review-evidence href="{_esc(href)}" aria-label="Bewijs in Documenten — {title}">Bewijs in Documenten</a></article>'
    )


def _personal_workboard_landing(console: OperationsConsole, account: dict[str, Any],
                                items: list[dict[str, Any]], *, rows: list[dict[str, Any]], controls: str,
                                q: str, page: int, theme: str) -> str:
    """Split one bounded page of assigned documents into actionable and other work."""
    from src.review.review_participation_ui_v1 import filters

    actionable = []
    other = []
    for item in items:
        view = _personal_review_view(item)
        if view['href']:
            actionable.append((item, view))
        else:
            other.append((item, view['state']))

    return_params = _workboard_return_params(q=q, page=page, theme=theme)
    started = _started_reviews(console, account, [item['snapshot_id'] for item, _ in actionable])
    open_rows = ''.join(
        _personal_review_row(item, view, started=item['snapshot_id'] in started, return_params=return_params)
        for item, view in actionable
    )
    count = len(actionable)
    count_label = 'document' if count == 1 else 'documenten'
    local_time = datetime.fromisoformat(_observed_at()).astimezone(ZoneInfo('Europe/Amsterdam'))
    now_zone = (
        '<section class="review-workboard-now" data-personal-group="review" aria-labelledby="review-now-heading">'
        f'<h2 id="review-now-heading">Nu voor jou · {count} {count_label}</h2>'
        f'<p class="review-workboard-time">Peiltijd <time datetime="{local_time.isoformat()}">'
        f'{local_time:%d-%m-%Y %H:%M} (Amsterdam)</time></p>'
        + (open_rows or '<p>Geen uitvoerbare beoordelingen op deze pagina.</p>') + '</section>'
    )

    pagination = controls[controls.index('<nav '):].replace(
        '/review?', '/review?' + _esc(urlencode({'work': 'mine', 'theme': theme})) + '&amp;',
    )
    other_rows = ''.join(_other_review_row(item, state) for item, state in other)
    if not items:
        if q.strip() or theme:
            empty = 'Geen documenten gevonden.'
        else:
            empty = 'Geen aan jou toegewezen reviewdocumenten.'
        other_rows = f'<p class="review-empty" data-personal-empty>{empty}</p>'
    elif not other_rows:
        other_rows = '<p class="review-empty" data-personal-empty>Geen overige documenten op deze pagina.</p>'
    filter_form = filters(console, work=None, theme=theme, q=q, rows=rows, form_id='review-filters')
    overview_href = '/review?' + urlencode({'work': 'all', 'theme': theme, 'q': q})
    controls_zone = '<div class="review-workboard-controls">' + filter_form + pagination + '</div>'
    other_zone = ('<section class="review-workboard-other" aria-labelledby="review-other-heading">'
                  '<h2 id="review-other-heading">Overige documenten</h2>'
                  + other_rows
                  + f'<p class="review-workboard-overview"><a href="{_esc(overview_href)}">Alle reviewtrajecten</a></p>'
                  + '</section>')
    return _page(
        _nav(account, 'review') + '<section class="room review-room"><h1>Review</h1>'
        + console_ui._task_links('review')
        + '<div class="review-workboard">' + controls_zone + now_zone + other_zone + '</div></section>',
        title='Review — Metis', stylesheets=('review-workboard.css',),
    )


def _review_path_of(envelope: dict[str, Any]) -> str:
    try:
        return review_path_for_klasse(str(envelope.get("class") or ""))
    except ValueError:
        return "richtlijn"


def _observed_at() -> str:
    import src.operations_console_v1 as console_kernel
    return console_kernel.utc_now()


def install_review_workboard(app: FastAPI, console: OperationsConsole) -> None:
    """Install the Review workboard and its post-heading navigation."""
    if getattr(app.state, "review_workboard_v1", False):
        return

    retained = []
    headings_post_route = None
    for route in app.router.routes:
        methods = set(getattr(route, "methods", set()) or set())
        path = getattr(route, "path", None)
        if path == "/review" and "GET" in methods:
            raise RuntimeError("review_get_route_already_registered")
        if path == "/review/headings/batch-confirm" and "POST" in methods:
            if headings_post_route is not None:
                raise RuntimeError("review_headings_route_replacement_ambiguous")
            headings_post_route = route
            continue
        retained.append(route)
    if headings_post_route is None:
        raise RuntimeError("review_headings_route_replacement_failed")
    original_headings_batch_confirm = headings_post_route.endpoint
    app.router.routes[:] = retained

    @app.get("/review", response_class=HTMLResponse)
    def review_get(
        request: Request,
        document: str = "",
        object: str = "",
        task: str = "",
        q: str = "",
        page: int = 1,
        work: str = "mine",
        theme: str = "",
        context_target: str = "",
        context_mode: str = "",
        queue_page: int = 1,
        review_revision: str = "",
        after: str = "",
        after_batch: bool = False,
        receipt_interaction: str = "",
        receipt_object: str = "",
    ) -> str:
        chosen_task = requested_review_task(task)
        if context_target or context_mode == 'source':
            raise HTTPException(status_code=404)
        account = _current_account(console, request)
        from src.review.review_participation_ui_v1 import overview, require_overview
        require_overview(account)
        if chosen_task == 'structure' and (not document or _review_path_of(console._envelope(document)) != 'boom'):
            raise HTTPException(status_code=404)
        if document and receipt_interaction and receipt_object:
            from src.review.ko_receipt_ui_v1 import read_saved_review, render_receipt_page
            receipt = read_saved_review(console, account, document, receipt_object, receipt_interaction)
            continuation = '/review?' + urlencode({'document': document, 'after': receipt_object,
                'task': chosen_task})
            return render_receipt_page(account, receipt, document, continuation)
        if work not in {"mine", "all"}:
            raise ConsoleError("invalid_review_filter")
        if not document and (work == "all" or "reviewer" not in account["roles"]):
            return overview(console, account, theme=theme, q=q, page=page)
        if document and after:
            # Select candidates from current verified card inputs, then open
            # the actual passage with its own authorized raw/source capture.
            from src.review.review_passage_read_v1 import read_review_navigation
            navigation = read_review_navigation(console, account, document)
            if not chosen_task:
                from src.review.review_cockpit_v1 import ordinary_review_queue
                queue = ordinary_review_queue(
                    [row for row in navigation.objects if row['object_id'] not in navigation.pending_object_ids],
                    review_path=review_path_for_klasse(navigation.envelope['class']),
                    bindings=navigation.bindings, fragments=navigation.fragments)
                # A completed passage has left the actionable queue. Locate its
                # position in the captured document, then choose its successor.
                positions = {row['object_id']: index for index, row in enumerate(navigation.objects)}
                anchor = positions.get(after, len(navigation.objects))
                object = next((str(row['object_id']) for row in queue
                    if positions.get(row['object_id'], -1) > anchor), '')
            else:
                from src.review.review_duty_v1 import reviewer_route_for
                object = next((str(row['object_id']) for row in navigation.objects
                    if row['object_id'] != after and row['object_id'] not in navigation.pending_object_ids
                    and (route := reviewer_route_for(row,
                        review_path=review_path_for_klasse(navigation.envelope['class']),
                        reviewer_id=account['account_id'], bindings=navigation.bindings,
                        fragments=navigation.fragments)) and route.get('actionable')
                    and route.get('canonical_task') == chosen_task), '')
        if not chosen_task and not object.strip():
            return _workboard_page(console, account=account, snapshot_id=document, q=q, page=page, theme=theme)
        read_inputs = None
        if document and object.strip():
            from src.review.review_passage_read_v1 import read_review_passage
            try:
                read_inputs = read_review_passage(console, account, document, object.strip(),
                    include_document_context=True)
            except ConsoleError as exc:
                if exc.code == 'reviewer_not_named_on_snapshot':
                    return RedirectResponse('/review/trajectory?' + urlencode({'document': document}), status_code=303)
                raise
            selected = read_inputs.envelope
        elif document and chosen_task and chosen_task != 'structure':
            from src.review.review_passage_read_v1 import read_review_document
            try:
                # All three content links render the same lanes and the same
                # generation-pinned batch form. Inventory also carries source
                # commands which use the original full objectset revision.
                content_queue = chosen_task in {'contextual', 'second_review', 'batch'}
                diagnostic_count('review_content_queue' if content_queue else 'review_source_queue')
                read_inputs = read_review_document(console, account, document, current_only=content_queue)
            except ConsoleError as exc:
                if exc.code == 'reviewer_not_named_on_snapshot':
                    return RedirectResponse('/review/trajectory?' + urlencode({'document': document}), status_code=303)
                raise
            selected = read_inputs.envelope
        else:
            selected = console._envelope(document) if document else None
        if document and selected is None:
            raise ConsoleError("unknown_snapshot")
        if selected and account["account_id"] not in selected["named_reviewers"]:
            return RedirectResponse('/review/trajectory?' + urlencode({'document': document}), status_code=303)
        chosen = document.strip()
        if after_batch and chosen_task == 'batch' and read_inputs is not None:
            from src.review.proportionate_review_v1 import normal_risk_batch_queue
            remaining = normal_risk_batch_queue(
                [row for row in read_inputs.objects if row['object_id'] not in read_inputs.pending_object_ids],
                review_path=review_path_for_klasse(read_inputs.envelope['class']),
                bindings=read_inputs.bindings, fragments=read_inputs.fragments)
            if not remaining:
                return RedirectResponse('/review?' + urlencode({'document':document}), status_code=303)
        if not chosen:
            return _workboard_page(console, account=account, q=q, page=page, theme=theme)
        back = "/review?" + urlencode({"document": chosen, "q": q, "page": page})
        if theme:
            back += '&' + urlencode({'theme': theme})
        rendered = _render_review_room(
            console,
            account,
            html.escape(document, quote=True),
            html.escape(object, quote=True),
            task=html.escape(chosen_task, quote=True),
            context_mode=context_mode,
            expected_source_list=request.query_params.get("worklist", ""),
            read_inputs=read_inputs,
            queue_page=queue_page,
            review_revision=review_revision,
            overview_url=back if q or page != 1 or theme else '',
        )

        if q or page != 1 or theme:
            suffix = _esc(urlencode({'q': q, 'page': page, 'theme': theme}))
            # Match each complete attribute once; overlapping wildcards around
            # queue_page can backtrack quadratically on an unterminated href.
            rendered = re.sub(r'href="(/review\?[^"\n]*)"',
                lambda match: (f'href="{match[1]}&amp;{suffix}"'
                               if 'queue_page=' in match[1] else match[0]), rendered)
        return rendered.replace(
            '<a class="btn-secondary" href="/review">Ander document kiezen</a>',
            f'<a class="btn-secondary" href="{_esc(back)}">Terug naar documenten</a>',
        )

    @app.post("/review/headings/batch-confirm")
    def review_headings_batch_confirm(
        request: Request,
        snapshot_id: str = Form(...),
        object_ids: list[str] = Form(default=[]),
        snapshot_revision: str = Form(""),
        interaction_id: str = Form(""),
    ) -> Any:
        response = original_headings_batch_confirm(
            request=request,
            snapshot_id=snapshot_id,
            object_ids=object_ids,
            snapshot_revision=snapshot_revision,
            interaction_id=interaction_id,
        )
        if isinstance(response, RedirectResponse) and response.status_code == 303:
            envelope = console._envelope(snapshot_id)
            item = review_work_item(
                console,
                account=_current_account(console, request),
                envelope=envelope,
            )
            if item and int(item.get("actionable_structure_duties") or 0):
                return RedirectResponse(
                    console_ui._review_location(
                        console,
                        snapshot_id,
                        task="structure",
                    ),
                    status_code=303,
                )
            return RedirectResponse(
                console_ui._review_location(console, snapshot_id),
                status_code=303,
            )
        return response

    app.state.review_workboard_v1 = True
