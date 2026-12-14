"""Decision-tree source exclusions, group confirmation and reset."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse, Response

from src.console_error import ConsoleError
from src.operations_console_v1 import OperationsConsole
from src.review import source_context_commands_v1 as commands
from src.vorming.source_selection_ui_v1 import require_decision_tree

EXCLUDE = "/review/source-exclusions"
CONFIRM = "/review/source-group"
RESET = "/review/source-group/reset"
SOURCE_GROUP_PATHS = frozenset({EXCLUDE, CONFIRM, RESET})


def require_source_check(source_checked: str) -> None:
    if source_checked != "1":
        raise ConsoleError("source_context_check_required")


def disposition_redirect(snapshot_id: str) -> RedirectResponse:
    params = urlencode({"document": snapshot_id, "task": "disposition"})
    return RedirectResponse("/source-selection?" + params, status_code=303)


def install_source_group_routes(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    def tree_account(request: Request, snapshot_id: str) -> dict[str, Any]:
        account = require(request)
        require_decision_tree(state._envelope(snapshot_id))
        return account

    @app.post(EXCLUDE)
    def review_source_exclusions(request: Request, snapshot_id: str = Form(...),
            source_object_ids: list[str] = Form(default=[]), reason: str = Form(""),
            command_id: str = Form(""), snapshot_revision: str = Form(""),
            source_checked: str = Form("")) -> Response:
        account = tree_account(request, snapshot_id)
        require_source_check(source_checked)
        commands.confirm_source_exclusions(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            source_object_ids=source_object_ids, reason=reason, command_id=command_id,
            expected_revision=snapshot_revision)
        return disposition_redirect(snapshot_id)

    @app.post(CONFIRM)
    def review_source_group(request: Request, snapshot_id: str = Form(...),
            section_path: list[str] = Form(default=[]), group_reason: str = Form(""),
            shown_object_ids: list[str] = Form(default=[]),
            source_object_ids: list[str] = Form(default=[]), members_hash: str = Form(""),
            reason: str = Form(""), command_id: str = Form(""), snapshot_revision: str = Form(""),
            source_checked: str = Form("")) -> Response:
        account = tree_account(request, snapshot_id)
        require_source_check(source_checked)
        commands.confirm_source_group(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            section_path=section_path, group_reason=group_reason, shown_object_ids=shown_object_ids,
            source_object_ids=source_object_ids,
            members_hash=members_hash, reason=reason, command_id=command_id, expected_revision=snapshot_revision)
        return disposition_redirect(snapshot_id)

    @app.post(RESET)
    def review_source_group_reset(request: Request, snapshot_id: str = Form(...),
            group_command_id: str = Form(""), reason: str = Form(""), command_id: str = Form(""),
            snapshot_revision: str = Form("")) -> Response:
        account = tree_account(request, snapshot_id)
        commands.reset_source_group(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            group_command_id=group_command_id, reason=reason, command_id=command_id,
            expected_revision=snapshot_revision)
        return disposition_redirect(snapshot_id)
