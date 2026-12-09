"""Request-local context shared by Review commands and their logbook."""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.review.review_command_state_v1 import ReviewChangeSet


ACTIVE_REVIEW_COMMAND: ContextVar[ReviewChangeSet | None] = ContextVar(
    "review_command_changes", default=None
)


def review_command_for_ledger(path: Path) -> ReviewChangeSet | None:
    state = ACTIVE_REVIEW_COMMAND.get()
    if state is not None and Path(state.inputs.owner._ledger_path) == Path(path):
        return state
    return None
