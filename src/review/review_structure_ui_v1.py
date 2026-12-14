"""Review form handlers for heading batches and object relations."""
from __future__ import annotations

from collections.abc import Callable
import html
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.console_presentation_v1 import _review_location
from src.console_read_operations_v1 import require_document_store, review_command_heads
from src.operations_console_v1 import OperationsConsole
from src.review import heading_batch_v1
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.review_interaction_v1 import build_review_interaction_evidence


def install_review_structure_routes(
    app: FastAPI, state: OperationsConsole, *,
    require: Callable[[Request], dict[str, Any]],
    render_review_room: Callable[..., str],
) -> None:
    @app.post("/review/headings/batch-confirm")
    def review_headings_batch_confirm(
        request: Request,
        snapshot_id: str = Form(...),
        object_ids: list[str] = Form(default=[]),
        snapshot_revision: str = Form(""),
        interaction_id: str = Form(""),
    ) -> RedirectResponse:
        account = require(request)
        documents = require_document_store(state)
        if review_path_for_klasse(state._envelope(snapshot_id)["class"]) != "boom":
            raise HTTPException(status_code=404)
        raw = [object_ids] if isinstance(object_ids, str) else list(object_ids or [])
        try:
            current_rows = review_command_heads(documents, snapshot_id, raw)
            by_id = {
                str(row.get("object_id") or ""): row
                for row in current_rows
            }
            members = [by_id[oid] for oid in raw if oid in by_id]
            evidence = (
                build_review_interaction_evidence(
                    interaction_id=interaction_id,
                    interaction_kind="structure",
                    reviewer_account_id=str(account["account_id"]),
                    snapshot_id=snapshot_id,
                    review_stage="first_review",
                    members=members,
                )
                if interaction_id.strip()
                else None
            )
            heading_batch_v1.confirm_heading_batch(
                state,
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_ids=raw,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
            )
        except ConsoleError as exc:
            if exc.code != SNAPSHOT_OBJECT_WRITE_CONFLICT:
                raise
            return HTMLResponse(
                render_review_room(
                    state,
                    account,
                    html.escape(snapshot_id, quote=True),
                    task="structure",
                    conflict=True,
                ),
                status_code=409,
            )
        return RedirectResponse(_review_location(state, snapshot_id, task="structure"), status_code=303)

    @app.post("/review/relations")
    def review_relations_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        relation: list[str] = Form(default=[]),
        parent_choice: str = Form(default=""),
        snapshot_revision: str = Form(""),
    ) -> RedirectResponse:
        account = require(request)
        raw = [relation] if isinstance(relation, str) else list(relation or [])
        rows = []
        for item in raw:
            rel_type, sep, target = item.partition(":")
            if not sep or not rel_type or not target:
                raise ConsoleError("unknown_relation_type")
            rows.append({"relation_type": rel_type, "target_object_id": target})
        chosen_parent = (parent_choice or "").strip()
        if chosen_parent and chosen_parent != object_id:
            already = any(
                row.get("relation_type") == "child" and row.get("target_object_id") == chosen_parent
                for row in rows
            )
            if not already:
                rows.append({"relation_type": "child", "target_object_id": chosen_parent})
        state.confirm_relations(
            actor_id=account["account_id"],
            snapshot_id=snapshot_id,
            object_id=object_id,
            relations=rows,
            expected_revision=snapshot_revision.strip() or None,
        )
        return RedirectResponse(_review_location(state, snapshot_id, object_id), status_code=303)
