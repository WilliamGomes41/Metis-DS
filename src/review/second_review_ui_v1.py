"""Independent second review card and submission for compact and structural forms."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse

from src.console_error import ConsoleError
from src.console_presentation_v1 import RELATION_LABELS, _esc, _review_location, _source_bound_fields_html
from src.knowledge_relations_v1 import confirmed_knowledge_relations_of
from src.operations_console_v1 import OperationsConsole
from src.review import review_interaction_v1
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.knowledge_object_state_v1 import derive_ko_state
from src.review.ko_document_context_ui_v1 import read_document_context, render_document_context
from src.review.ko_receipt_ui_v1 import knowledge_connections_html, receipt_location
from src.review.ko_review_page_v1 import handle_compact_review
from src.review.review_card_context_ui_v1 import (
    _decision_paths_html, _knowledge_review_html, _ko_state_reasons_html, _review_context_block,
)
from src.review.review_duty_v1 import reviewer_route_for
from src.review.review_interaction_v1 import build_review_interaction_evidence
from src.review.review_inventory_ui_v1 import _snapshot_revision_input
from src.review.review_passage_read_v1 import resolve_review_revision
from src.review.review_submit_ui_v1 import submitted_review_assessment
from src.vorming.recommendation_semantics_v1 import confirmed_recommendation_semantics_of


def _render_second_review_card(
    console: OperationsConsole,
    snapshot_id: str,
    obj: dict[str, Any],
    snapshot_objects: list[dict[str, Any]],
    review_path: str,
    *,
    reviewer_id: str,
    snapshot_revision: str,
    read_inputs=None,
) -> str:
    bindings = (read_inputs.bindings if read_inputs is not None else
                console.object_review_bindings(snapshot_id, objects=snapshot_objects))
    fragments = (read_inputs.fragments if read_inputs is not None else
                 console.review_source_fragments(snapshot_id))
    route = reviewer_route_for(
        obj,
        review_path=review_path,
        reviewer_id=reviewer_id,
        bindings=bindings, fragments=fragments
    )
    if not route or route.get("canonical_task") != "second_review":
        raise ConsoleError("second_review_not_available")
    if not route.get("actionable"):
        raise ConsoleError("independent_second_reviewer_required")

    semantics = confirmed_recommendation_semantics_of(obj)
    semantics_html = ""
    if semantics:
        semantics_html = (
            '<section class="review-step">'
            '<h4>Bevestigde aanbevelingssemantiek</h4>'
            f'<p>Richting: <b>{_esc(semantics.get("direction") or "")}</b> · '
            f'Sterkte: <b>{_esc(semantics.get("strength") or semantics.get("strength_status") or "")}</b></p>'
            '</section>'
        )
    relations = confirmed_knowledge_relations_of(obj)
    relations_html = ""
    if relations:
        items = "".join(
            f'<li><b>{_esc(RELATION_LABELS.get(str(row.get("relation_type") or ""), str(row.get("relation_type") or "")))}</b> '
            f'→ {_esc(row.get("target_object_id") or "")} '
            f'(versie {_esc(row.get("target_object_version") or "")})</li>'
            for row in relations
        )
        relations_html = (
            '<section class="review-step"><h4>Bevestigde relaties</h4>'
            f'<ul>{items}</ul></section>'
        )

    first_reviewers = [
        str(row.get("reviewer") or row.get("reviewer_id") or "")
        for row in bindings
        if row.get("valid")
        and row.get("decision") == "approve"
        and row.get("object_id") == obj.get("object_id")
        and row.get("object_version") == obj.get("object_version")
        and row.get("canonical_object_hash") == (obj.get("provenance") or {}).get("canonical_object_hash")
        and row.get("confirmed_object_type") == obj.get("confirmed_object_type")
    ]
    first_copy = ", ".join(dict.fromkeys(first_reviewers)) or "eerste reviewer"
    derived = derive_ko_state(obj, review_path=review_path, bindings=bindings, fragments=fragments)
    return f"""
      <p><a class="btn-secondary" href="/review?document={_esc(snapshot_id)}&amp;task=second_review">← Terug naar kennisvoorstellen</a></p>
      <article class="object review-card-two-column second-review-card" data-object-id="{_esc(obj.get("object_id"))}">
        <div class="review-decision-layout"><div class="review-source-column">
        {render_document_context(snapshot_id, obj, snapshot_objects, task='second_review',
            source=read_document_context(console, read_inputs, obj))}
        <details><summary>Bronbewijs bij het voorstel</summary>{_source_bound_fields_html(obj)}</details>
        </div><div class="review-choices-column">
        {_knowledge_review_html(obj, snapshot_objects, state_label=derived['state'], include_context=False,
            reason_html=_ko_state_reasons_html(derived))}
        {knowledge_connections_html(obj, snapshot_objects, include_proposals=True)}
        <div class="review-cockpit-copy">
          <h3>Onafhankelijke tweede beoordeling</h3>
          <p>Versie {_esc(obj.get("object_version"))}</p>
        </div>
        {_decision_paths_html(console, snapshot_id, obj, snapshot_objects)}
        {_review_context_block(
            obj,
            snapshot_objects,
            snapshot_id=snapshot_id,
            review_path=review_path,
            task="second_review", bindings=bindings, fragments=fragments
        )}
        {semantics_html}
        {relations_html}
        <form method="post" action="/review/second-review" class="review-decision-form">
          <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
          <input type="hidden" name="object_id" value="{_esc(obj.get("object_id") or "")}">
          <input type="hidden" name="interaction_id" value="{_esc(review_interaction_v1.new_review_interaction_id())}">
          {_snapshot_revision_input(snapshot_revision)}
          <section class="review-step">
            <h4>Tweede beoordeling</h4>
            <button class="btn-primary" type="submit" name="action" value="approve">Tweede beoordeling goedkeuren</button>
            <label for="second-review-comment-{_esc(obj.get("object_id") or "")}">Correctie nodig</label>
            <textarea id="second-review-comment-{_esc(obj.get("object_id") or "")}" name="comment"></textarea>
            <button class="btn-secondary" type="submit" name="action" value="revise">Correctie nodig</button>
          </section>
        </form>
        </div></div>
      </article>
    """


def install_second_review_route(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.post("/review/second-review")
    def second_review_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        snapshot_revision: str = Form(""),
        action: str = Form(""),
        comment: str = Form(""),
        interaction_id: str = Form(""),
        review_ui: str = Form(""),
        review_action: str = Form(""),
        applicable: str = Form(""),
        complete: str = Form(""),
        placed_correctly: str = Form(""),
        evidence_not_applicable: str = Form(""),
        submitted_assessment: dict[str, Any] | None = Depends(submitted_review_assessment),
    ) -> RedirectResponse:
        account = require(request)
        if review_ui == "compact-v1":
            return handle_compact_review(state, account, snapshot_id, object_id,
                snapshot_revision, interaction_id, 'second_review', review_action,
                dict(applicable=applicable, complete=complete, placed_correctly=placed_correctly), comment, second=True,
                evidence_not_applicable=evidence_not_applicable == 'yes')
        if not snapshot_revision.strip():
            raise ConsoleError("snapshot_revision_required")
        snapshot_revision = resolve_review_revision(state, snapshot_id, snapshot_revision.strip())
        current_rows = state.snapshot_objects(snapshot_id)
        focal = next(
            (row for row in current_rows if row.get("object_id") == object_id),
            None,
        )
        if focal is None:
            raise ConsoleError("unknown_object")
        review_path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
        evidence = (
            build_review_interaction_evidence(
                interaction_id=interaction_id,
                interaction_kind="second_review",
                reviewer_account_id=str(account["account_id"]),
                snapshot_id=snapshot_id,
                review_stage="second_review",
                focal=focal,
                objects=current_rows,
                review_path=review_path,
            )
            if interaction_id.strip()
            else None
        )
        if action == "approve":
            state.approve_second_review(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
                assessment=submitted_assessment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
            )
        elif action == "revise":
            if not comment.strip():
                raise ConsoleError("review_comment_required")
            state.review_object(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                decision="revise",
                comment=comment.strip(),
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
            )
        else:
            raise ConsoleError("invalid_review_decision")

        current = state.snapshot_objects(snapshot_id)
        review_path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
        bindings = state.object_review_bindings(snapshot_id)
        nxt = next(
            (
                str(row.get("object_id") or "")
                for row in current
                if str(row.get("object_id") or "") != object_id
                and (
                    route := reviewer_route_for(
                        row,
                        review_path=review_path,
                        reviewer_id=str(account.get("account_id") or ""),
                        bindings=bindings, fragments=state.review_source_fragments(snapshot_id)
                    )
                )
                and route.get("actionable")
                and route.get("canonical_task") == "second_review"
            ),
            "",
        )
        if nxt:
            return RedirectResponse(
                receipt_location(_review_location(state, snapshot_id, nxt, task="second_review"), interaction_id, object_id),
                status_code=303,
            )
        return RedirectResponse(
            receipt_location(_review_location(state, snapshot_id), interaction_id, object_id),
            status_code=303,
        )
