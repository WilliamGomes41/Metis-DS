"""Protocol v2.33 proportionate review on top of the existing console kernel.

This module adds no new review store or governance state. It reuses
``OperationsConsole.review_object`` so every object in one human batch action
still receives its own exact-hash review, ledger event and publish tuple.
"""
from __future__ import annotations

from collections import defaultdict
from html import escape
from typing import Any, Callable, Iterable
from urllib.parse import urlencode
from src.vorming.prepared_source_views_v1 import preserve_fragments

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from src.vorming.admission_gate_v1 import GATE_ALLOWED, GATE_BLOCKED, admission_of
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.four_eyes_v1 import requires_four_eyes
from src.object_taxonomy_v1 import review_priority_rank
from src.operations_console_v1 import (
    ConsoleError,
    OperationsConsole,
    SNAPSHOT_OBJECT_WRITE_CONFLICT,
    is_slow_review_duty,
    review_lane,
)
from src.review.review_cockpit_v1 import confirmable_proposed_type
from src.review.review_duty_v1 import FIRST_REVIEW, LANE_BATCH, review_duty_for
from src.review.review_submission_contract_v1 import NORMAL_RISK_BATCH_MAX
from src.review.review_interaction_v1 import (
    build_review_interaction_evidence,
    new_review_interaction_id,
)


NORMAL_RISK_BATCH_TYPES = frozenset({"definition", "explanation"})


def _review_bindings_or_legacy(
    console: OperationsConsole,
    snapshot_id: str,
) -> list[dict[str, Any]] | None:
    try:
        return console.object_review_bindings(snapshot_id)
    except AttributeError:
        # Thin deterministic test/compatibility consoles can intentionally
        # omit the review-binding store. Production consoles expose it.
        return None


def _batch_type(obj: dict[str, Any]) -> str:
    """Human/stored classification wins over an obsolete machine proposal."""
    if obj.get("confirmed_object_type"):
        return str(obj["confirmed_object_type"])
    if obj.get("object_type") not in {None, "unclassified"}:
        return str(obj["object_type"])
    return confirmable_proposed_type(obj)


def _section_key(obj: dict[str, Any]) -> tuple[str, ...]:
    admission = admission_of(obj)
    path = admission.get("section_path") or (obj.get("structure") or {}).get("section_path") or []
    return tuple(str(part).strip() for part in path if str(part).strip())


def _object_text(obj: dict[str, Any]) -> str:
    content = obj.get("content") if isinstance(obj.get("content"), dict) else {}
    return str(content.get("clean_text") or obj.get("candidate_text") or "").strip()


def regular_review_queue(objects: Iterable[dict[str, Any]], *, review_path: str,
                         bindings=None, fragments=None) -> list[dict[str, Any]]:
    """Ordinary content work derives only from the kernel's current duty."""
    bound = tuple(bindings or ())
    source = preserve_fragments(fragments) if fragments is not None else None
    return sorted([obj for obj in objects if review_duty_for(
        obj, review_path=review_path, bindings=bound, fragments=source)],
        key=review_priority_rank)


def normal_risk_batch_eligible(obj: dict[str, Any], *, review_path: str,
                               bindings=None, fragments=None) -> bool:
    if review_path == "boom":
        return False
    duty = review_duty_for(obj, review_path=review_path, bindings=bindings, fragments=fragments)
    return bool(duty and duty["stage"] == FIRST_REVIEW and duty["lane"] == LANE_BATCH)


def normal_risk_batch_queue(objects: Iterable[dict[str, Any]], *, review_path: str,
                            bindings=None, fragments=None) -> list[dict[str, Any]]:
    bound = tuple(bindings or ())
    source = preserve_fragments(fragments) if fragments is not None else None
    return sorted([obj for obj in objects if normal_risk_batch_eligible(
        obj, review_path=review_path, bindings=bound, fragments=source)], key=review_priority_rank)


def normal_risk_batch_counts(objects: Iterable[dict[str, Any]], *, review_path: str,
                             bindings=None, fragments=None) -> tuple[int, int]:
    groups: dict[tuple[tuple[str, ...], str], int] = defaultdict(int)
    for obj in normal_risk_batch_queue(objects, review_path=review_path,
                                      bindings=bindings, fragments=fragments):
        groups[(_section_key(obj), _batch_type(obj))] += 1
    return sum(groups.values()), sum((count + NORMAL_RISK_BATCH_MAX - 1) // NORMAL_RISK_BATCH_MAX
                                     for count in groups.values())


def regular_individual_review_queue(objects: Iterable[dict[str, Any]], *, review_path: str,
                                     bindings=None, fragments=None) -> list[dict[str, Any]]:
    if review_path == "boom":
        return []
    bound = tuple(bindings or ())
    source = preserve_fragments(fragments) if fragments is not None else None
    return sorted([obj for obj in objects if (
        duty := review_duty_for(obj, review_path=review_path, bindings=bound, fragments=source)
    ) and duty["lane"] != LANE_BATCH and not is_slow_review_duty(obj, review_path=review_path, bindings=bound, fragments=source)],
    key=review_priority_rank)


def review_queue_page(rows, snapshot_id, task, page, *, page_size=25, label='passages', worklist=''):
    """Page a fully validated queue; required context remains outside the slice."""
    total = len(rows)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    start = (page - 1) * page_size
    if pages == 1:
        return rows, ''
    links = []
    for number, text in ((page - 1, 'Vorige'), (page + 1, 'Volgende')):
        if 1 <= number <= pages:
            query = urlencode({'document': snapshot_id, 'task': task, 'queue_page': number,
                               **({'worklist': worklist} if worklist else {})})
            links.append(f'<a href="/review?{escape(query, quote=True)}">{text}</a>')
    navigation = (f'<nav aria-label="Paginering">{total} {label} · pagina {page} van {pages}'
                  f' · {" · ".join(links)}</nav>')
    return rows[start:start + page_size], navigation



def render_normal_risk_batch_panel(
    console: "ProportionateReviewConsole", snapshot_id: str,
    *, snapshot: tuple[list[dict[str, Any]], str] | None = None,
    selected_ids: Iterable[str] = (),
    include_individual: bool = True,
    source_inputs: tuple | None = None,
    page: int | None = None,
) -> str:
    """Render reachable normal-risk review work in bounded coherent batches."""
    envelope = console._envelope(snapshot_id)
    review_path = review_path_for_klasse(envelope["class"])
    objects, revision = snapshot if snapshot is not None else console.snapshot_objects_and_revision(snapshot_id)
    all_objects = objects
    if source_inputs is None:
        bindings = _review_bindings_or_legacy(console, snapshot_id)
        fragments = console.review_source_fragments(snapshot_id)
    else:
        bindings, fragments = source_inputs
    queue = normal_risk_batch_queue(
        all_objects,
        review_path=review_path,
        bindings=bindings,
        fragments=fragments,
    )
    if not queue:
        return ""
    groups: dict[tuple[tuple[str, ...], str], list[dict[str, Any]]] = defaultdict(list)
    for obj in queue:
        proposed = _batch_type(obj)
        groups[(_section_key(obj), proposed)].append(obj)
    # Preserve the existing coherent groups; paging must never split a group
    # differently or change the workboard's number of required confirmations.
    batches = [(section, proposed, rows[start:start + NORMAL_RISK_BATCH_MAX])
               for (section, proposed), rows in groups.items()
               for start in range(0, len(rows), NORMAL_RISK_BATCH_MAX)]
    selected = set(selected_ids)
    retry_groups = [i for i, (_, _, rows) in enumerate(batches)
                    if any(str(row['object_id']) in selected for row in rows)]
    if page is not None and retry_groups:
        # A concurrent edit can move a group to another page or split it. Keep
        # all surviving retry selections visible, using current group membership.
        page = retry_groups[0] + 1
    if page is not None and len(retry_groups) > 1:
        batches, navigation = ([batches[i] for i in retry_groups], '')
    else:
        batches, navigation = ((batches, '') if page is None else
            review_queue_page(batches, snapshot_id, 'batch', page, page_size=1, label='groepen'))
    revision = escape(revision, quote=True)
    safe_snapshot = escape(snapshot_id, quote=True)
    from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
    title, guidance = REVIEW_TASK_COPY["batch"]
    panels: list[str] = [
        '<section class="review-normal-risk" aria-labelledby="normal-risk-title">',
        f'<h2 id="normal-risk-title">{title}</h2>',
        f'<p>{guidance} Je kunt maximaal {NORMAL_RISK_BATCH_MAX} kennisobjecten per keer bevestigen.</p>',
        navigation,
    ]
    batch_index = 0
    for section, proposed, batch in batches:
        label = escape(" › ".join(section))
        type_label = "Definitie" if proposed == "definition" else "Toelichting"
        batch_index += 1
        if len(batch) == 1:
            obj = batch[0]
            object_id = escape(str(obj.get("object_id") or ""), quote=True)
            type_origin = "Bevestigd type" if obj.get("confirmed_object_type") else "Voorstel van Metis"
            panels.append(
                '<article class="normal-risk-single">'
                f'<h3>{escape(section[-1])}</h3>'
                f'<p><strong>{type_origin}: {type_label}</strong> — {escape(_object_text(obj))}</p>'
                f'<a href="/review?document={safe_snapshot}&amp;object={object_id}&amp;task=batch#classification-{object_id}">Type of gebruik controleren</a> · '
                f'<a href="/review?document={safe_snapshot}&amp;object={object_id}&amp;task=batch">Passage beoordelen</a>'
                '</article>'
            )
            continue
        panels.append(
            f'<form method="post" action="/review/normal-risk/batch-confirm" class="normal-risk-batch">'
            f'<input type="hidden" name="snapshot_id" value="{safe_snapshot}">'
            f'<input type="hidden" name="snapshot_revision" value="{revision}">'
            f'<input type="hidden" name="interaction_id" value="{new_review_interaction_id()}">'
            f'<fieldset><legend>{escape(section[-1])} — {type_label} ({len(batch)})</legend>'
            f'<details class="review-source-path"><summary>Volledig bronpad</summary><p>{label}</p></details>'
            '<button class="btn-secondary" type="button" data-select-review-batch>Alles in deze groep selecteren</button>'
        )
        for obj in batch:
            object_id = escape(str(obj.get("object_id") or ""), quote=True)
            text = escape(_object_text(obj))
            checked = " checked" if str(obj.get("object_id")) in selected else ""
            type_origin = "Bevestigd type" if obj.get("confirmed_object_type") else "Voorstel van Metis"
            panels.append(
                '<div class="normal-risk-row">'
                '<label class="normal-risk-item">'
                f'<input type="checkbox" name="object_ids" value="{object_id}"{checked}> '
                f'<strong>{type_origin}: {type_label}</strong> — {text}'
                '</label>'
                f' <a href="/review?document={safe_snapshot}&amp;object={object_id}&amp;task=batch#classification-{object_id}">Type of gebruik controleren</a>'
                '</div>'
            )
        panels.append(
            '</fieldset>'
            + ''.join('<fieldset><legend>' + question + '</legend>'
                '<label><input type="radio" name="' + field + '" value="yes" required> Ja</label>'
                '<label><input type="radio" name="' + field + '" value="adjust"> Aanpassen</label></fieldset>'
                for field, question in (('applicable', 'Zijn deze passages toepasbaar?'),
                    ('complete', 'Zijn deze passages compleet?'), ('placed_correctly', 'Staan deze passages op de juiste plek?')))
            + '<label><input type="checkbox" name="evidence_not_applicable" value="yes"> '
              'Onderbouwing is voor alle geselecteerde passages niet van toepassing.</label>'
            '<button class="btn-primary" type="submit">Bevestig geselecteerde passages</button>'
            f'<span class="sr-only">Batch {batch_index}</span></form>'
        )
    if include_individual:
        individual = regular_individual_review_queue(all_objects, review_path=review_path, bindings=bindings, fragments=fragments)
        if individual:
            panels.append(
                '<details class="review-normal-risk-individual">'
                f'<summary>Overige inhoud afzonderlijk bekijken ({len(individual)})</summary>'
                '<p>Deze passages kunnen niet veilig samen worden bevestigd. '
                'Open iedere passage om de bron en het voorstel te beoordelen.</p><ul>'
            )
            for obj in individual:
                object_id = escape(str(obj.get("object_id") or ""), quote=True)
                panels.append(
                    f'<li><a href="/review?document={safe_snapshot}&amp;object={object_id}">'
                    f'{escape(_object_text(obj))}</a></li>'
                )
            panels.append('</ul></details>')
    panels.append("</section>")
    return "".join(panels)


class ProportionateReviewConsole(OperationsConsole):
    """Existing console plus the bounded v2.33 review operations."""

    def next_review_object_id(self, snapshot_id: str, object_id: str) -> str:
        envelope = self._envelope(snapshot_id)
        path = review_path_for_klasse(envelope["class"])
        ids = [
            str(obj.get("object_id") or "")
            for obj in regular_review_queue(self.snapshot_objects(snapshot_id), review_path=path, bindings=self.object_review_bindings(snapshot_id), fragments=self.review_source_fragments(snapshot_id))
            if obj.get("object_id")
        ]
        if object_id in ids:
            index = ids.index(object_id)
            if index + 1 < len(ids):
                return ids[index + 1]
        return ""

    def batch_review_normal_risk(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_ids: Iterable[str],
        expected_revision: str | None = None,
        interaction_evidence: dict[str, Any] | None = None,
        assessment: dict[str, Any] | None = None,
        evidence_not_applicable: bool = False,
    ) -> list[dict[str, Any]]:
        """Approve one bounded coherent normal-risk batch per object.

        The whole selection is preflighted before the first mutation. A batch
        contains at most ``NORMAL_RISK_BATCH_MAX`` objects and cannot sweep in
        mixed types, high-risk, blocked, ambiguous, action-bearing or
        mixed-section content. Each included object then travels through
        ``review_object``.
        """
        self._require_role(actor_id, "reviewer")
        envelope = self._envelope(snapshot_id)
        if actor_id not in envelope["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        ids = list(dict.fromkeys(str(object_id).strip() for object_id in object_ids if str(object_id).strip()))
        if not ids:
            raise ConsoleError("normal_risk_batch_required")
        if len(ids) > NORMAL_RISK_BATCH_MAX:
            raise ConsoleError("normal_risk_batch_too_large")
        review_path = review_path_for_klasse(envelope["class"])
        objects, revision = self.snapshot_objects_and_revision(snapshot_id)
        if expected_revision is not None and revision != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
        current = {row["object_id"]: row for row in objects}
        selected: list[dict[str, Any]] = []
        for object_id in ids:
            target = current.get(object_id)
            if target is None:
                raise ConsoleError("unknown_object")
            duty = review_duty_for(
                target,
                review_path=review_path,
                bindings=_review_bindings_or_legacy(self, snapshot_id),
                fragments=self.review_source_fragments(snapshot_id),
            )
            if not (
                duty
                and duty.get("stage") == FIRST_REVIEW
                and duty.get("lane") == LANE_BATCH
            ):
                raise ConsoleError("normal_risk_batch_ineligible")
            selected.append(target)
        sections = {_section_key(obj) for obj in selected}
        if len(sections) != 1 or not next(iter(sections), ()):
            raise ConsoleError("normal_risk_batch_mixed_section")
        types = {_batch_type(obj) for obj in selected}
        if len(types) != 1:
            raise ConsoleError("normal_risk_batch_mixed_type")
        # Fail before any write if one source passage cannot be opened.
        for target in selected:
            self._require_open_original(snapshot_id, str(target["object_id"]))

        updated: list[dict[str, Any]] = []
        pin = revision
        for target in selected:
            current_revision = self.objects_revision(snapshot_id)
            if current_revision != pin:
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=current_revision)
            object_id = str(target["object_id"])
            confirmed_type = _batch_type(target)
            rows = self.review_object(
                actor_id=actor_id,
                snapshot_id=snapshot_id,
                object_id=object_id,
                decision="approve",
                confirmed_object_type=confirmed_type,
                suitability="ja",
                eindoordeel="goedkeuren",
                type_action="dit_klopt",
                expected_revision=pin,
                interaction_evidence=interaction_evidence, assessment=assessment,
                evidence_not_applicable=evidence_not_applicable,
            )
            # _save_objects records this call's committed revision in thread-local
            # state. Never adopt a later writer's revision between batch members.
            from src.review.review_command_state_v1 import active_review_command
            scoped = active_review_command(self, snapshot_id)
            pin = scoped.revision if scoped is not None else self._objects_expected_revs()[snapshot_id]
            refreshed = next(row for row in rows if row["object_id"] == object_id)
            updated.append(refreshed)
        return updated


def install_proportionate_review_routes(
    app: FastAPI,
    console: ProportionateReviewConsole,
    *,
    render_review_room: Callable[..., str],
) -> None:
    """Expose and render the bounded normal-risk batch workflow."""

    def batch_confirm(
        request: Request,
        snapshot_id: str = Form(...),
        object_ids: list[str] = Form(default=[]),
        snapshot_revision: str = Form(""),
        interaction_id: str = Form(""),
        applicable: str = Form(""), complete: str = Form(""), placed_correctly: str = Form(""),
        evidence_not_applicable: str = Form(""),
    ) -> Response:
        token = request.cookies.get("console_session")
        account = console.session_account(token)
        raw = [object_ids] if isinstance(object_ids, str) else list(object_ids or [])
        if not snapshot_revision.strip():
            raise ConsoleError("snapshot_revision_required")
        try:
            documents = getattr(console, 'workflow_document_store', None)
            current_rows = (documents.review_command_current_heads(snapshot_id, raw)
                            if documents is not None else console.snapshot_objects(snapshot_id))
            by_id = {
                str(row.get("object_id") or ""): row
                for row in current_rows
            }
            members = [by_id[oid] for oid in raw if oid in by_id]
            evidence = (
                build_review_interaction_evidence(
                    interaction_id=interaction_id,
                    interaction_kind="batch",
                    reviewer_account_id=str(account["account_id"]),
                    snapshot_id=snapshot_id,
                    review_stage="first_review",
                    members=members,
                )
                if interaction_id.strip()
                else None
            )
            console.batch_review_normal_risk(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_ids=raw,
                expected_revision=snapshot_revision.strip(),
                interaction_evidence=evidence,
                assessment={'version': 'review-assessment-v1', 'applicable': applicable or None,
                    'complete': complete or None, 'placed_correctly': placed_correctly or None},
                evidence_not_applicable=evidence_not_applicable == 'yes',
            )
        except ConsoleError as exc:
            if exc.code != SNAPSHOT_OBJECT_WRITE_CONFLICT:
                raise
            envelope = console._envelope(snapshot_id)
            review_path = review_path_for_klasse(envelope["class"])
            current = {
                str(row.get("object_id") or ""): row
                for row in console.snapshot_objects(snapshot_id)
            }
            completed = [
                object_id
                for object_id in raw
                if object_id in current
                and (current[object_id].get("governance") or {}).get("validation_status")
                == "approved"
            ]
            retryable_ids = {
                str(row.get("object_id") or "")
                for row in normal_risk_batch_queue(
                    current.values(),
                    review_path=review_path,
                    bindings=_review_bindings_or_legacy(console, snapshot_id),
                    fragments=console.review_source_fragments(snapshot_id),
                )
            }
            retry_selection = [
                object_id
                for object_id in raw
                if object_id in retryable_ids
            ]
            return HTMLResponse(
                render_review_room(
                    console,
                    account,
                    snapshot_id,
                    task="batch",
                    conflict=True,
                    batch_selection=retry_selection,
                    batch_completed=len(completed),
                ),
                status_code=409,
            )
        if getattr(console, '_metis_workflow_review_authority', False):
            # Navigation reads belong to the following GET. A committed batch
            # must not appear to fail because a global post-commit read failed.
            return RedirectResponse('/review?' + urlencode({
                'document':snapshot_id, 'task':'batch', 'after_batch':'1'}), status_code=303)
        envelope = console._envelope(snapshot_id)
        review_path = review_path_for_klasse(envelope["class"])
        remaining = normal_risk_batch_queue(
            console.snapshot_objects(snapshot_id),
            review_path=review_path,
            bindings=_review_bindings_or_legacy(console, snapshot_id),
                    fragments=console.review_source_fragments(snapshot_id),
        )
        target = (
            f"/review?document={snapshot_id}&task=batch"
            if remaining
            else f"/review?document={snapshot_id}"
        )
        return RedirectResponse(target, status_code=303)

    app.add_api_route(
        "/review/normal-risk/batch-confirm",
        batch_confirm,
        methods=["POST"],
        response_class=RedirectResponse,
        name="review_normal_risk_batch_confirm",
    )
