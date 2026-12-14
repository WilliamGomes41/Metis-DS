"""Review form parsing and submission to the existing review commands."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse

from src.console_error import ConsoleError
from src.console_presentation_v1 import normalize_review_task
from src.operations_console_v1 import OperationsConsole, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.review.ko_receipt_ui_v1 import receipt_location
from src.review.ko_review_page_v1 import handle_compact_review
from src.review.review_cockpit_v1 import SUITABILITY_VALUES, map_eindoordeel
from src.review.review_command_response_v1 import review_command_error


async def submitted_review_assessment(request: Request) -> dict[str, Any] | None:
    form = await request.form()
    fields = ('applicable', 'complete', 'placed_correctly')
    if not any(field in form for field in fields):
        return None
    return {'version': 'review-assessment-v1', **{field: form.get(field) or None for field in fields}}


def install_review_submit_route(
    app: FastAPI, state: OperationsConsole, *,
    require: Callable[[Request], dict[str, Any]],
    render_review_card: Callable[..., str],
) -> None:
    @app.post("/review")
    def review_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        decision: str = Form(""),
        comment: str = Form(""),
        proposed_correction: str = Form(""),
        confirmed_object_type: str = Form(""),
        recommendation_strength: str = Form(""),
        recommendation_direction: str = Form(""),
        recommendation_strength_level: str = Form(""),
        recommendation_review_action: str = Form(""),
        recommendation_proposal_token: str = Form(""),
        relation_choice: list[str] = Form(default=[]),
        relation_review_ack: str = Form(""),
        suitability: str = Form(""),
        eindoordeel: str = Form(""),
        documentpositie_action: str = Form(""),
        found_under: str = Form(""),
        parent_choice: str = Form(""),
        type_action: str = Form(""),
        proposed_object_type: str = Form(""),
        snapshot_revision: str = Form(""),
        return_task: str = Form(""),
        interaction_id: str = Form(""),
        source_discrepancy: list[str] = Form(default=[]),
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
                snapshot_revision, interaction_id, normalize_review_task(return_task), review_action,
                dict(applicable=applicable, complete=complete, placed_correctly=placed_correctly), comment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
                recommendation_action=recommendation_review_action, proposal_token=recommendation_proposal_token,
                semantics_choice=(recommendation_direction, recommendation_strength_level))
        mapped = map_eindoordeel(eindoordeel, decision)
        if eindoordeel == "later_beoordelen" or mapped == "later":
            mapped = "later"
        elif mapped not in {"approve", "revise", "reject"}:
            raise ConsoleError("invalid_review_decision")
        if mapped in {"revise", "reject"} and not comment.strip():
            raise ConsoleError("review_comment_required")
        if (suitability or "").strip() not in SUITABILITY_VALUES:
            raise ConsoleError("suitability_required")
        if not snapshot_revision.strip():
            raise ConsoleError("snapshot_revision_required")
        if type_action == "dit_klopt" and not confirmed_object_type.strip():
            confirmed_object_type = proposed_object_type
        try:
            state.review_object(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                assessment=submitted_assessment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
                decision=mapped,
                comment=comment,
                proposed_correction=proposed_correction,
                confirmed_object_type=confirmed_object_type.strip() or None,
                recommendation_strength=recommendation_strength.strip() or None,
                recommendation_direction=recommendation_direction.strip() or None,
                recommendation_strength_level=recommendation_strength_level.strip() or None,
                relation_choices=(
                    [relation_choice]
                    if isinstance(relation_choice, str)
                    else list(relation_choice or [])
                ),
                relation_review_ack=relation_review_ack == "1",
                suitability=suitability.strip() or None,
                eindoordeel=eindoordeel.strip() or None,
                documentpositie_action=documentpositie_action.strip() or None,
                found_under=found_under.strip() or None,
                parent_choice=parent_choice.strip() or None,
                type_action=type_action.strip() or None,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=None,
                source_discrepancy=list(source_discrepancy or []),
                _compact_result=True, _interaction_id=interaction_id,
            )
        except ConsoleError as exc:
            semantic_error = exc.code in {
                "recommendation_direction_required",
                "recommendation_strength_confirmation_required",
                "recommendation_direction_evidence_missing",
                "recommendation_strength_evidence_required",
                "recommendation_strength_not_stated_conflict",
                "recommendation_semantics_confirmation_invalid",
            }
            discrepancy_error = exc.code in {
                "source_discrepancy_requires_correction_or_rejection",
                "source_discrepancy_invalid",
                "source_discrepancy_not_applicable",
            }
            if exc.code != SNAPSHOT_OBJECT_WRITE_CONFLICT and not (semantic_error or discrepancy_error):
                raise
            return review_command_error(state, account, snapshot_id, object_id,
                snapshot_revision, normalize_review_task(return_task), {
                    'suitability': suitability, 'documentpositie_action': documentpositie_action,
                    'found_under': found_under, 'parent_choice': parent_choice,
                    'type_action': type_action, 'confirmed_object_type': confirmed_object_type,
                    'recommendation_strength': recommendation_strength,
                    'recommendation_direction': recommendation_direction,
                    'recommendation_strength_level': recommendation_strength_level,
                    'relation_choice': list(relation_choice or []), 'relation_review_ack': relation_review_ack,
                    'validation_error': exc.code if semantic_error else '',
                    'discrepancy_error': exc.code if discrepancy_error else '',
                    'source_discrepancy': list(source_discrepancy or []), 'eindoordeel': eindoordeel,
                    'decision': decision, 'comment': comment, 'proposed_correction': proposed_correction,
                    'proposed_object_type': proposed_object_type,
                }, exc, render_review_card=render_review_card)
        def saved_location(location):
            return receipt_location(location, interaction_id if mapped != 'later' else '', object_id)
        params = {'document': snapshot_id, 'after': object_id}
        if safe_task := normalize_review_task(return_task):
            params['task'] = safe_task
        return RedirectResponse(saved_location('/review?' + urlencode(params)), status_code=303)
