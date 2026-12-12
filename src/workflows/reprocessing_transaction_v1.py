"""Transaction boundary for reprocessing and source recovery."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from src.console_error import ConsoleError
from src.review.review_command_state_v1 import active_review_command


@contextmanager
def reprocessing_transaction(console, snapshot_id: str) -> Iterator[None]:
    """Use the existing command that owns the document's reprocessing state."""
    console._require_review_store_configured()
    command = active_review_command(console, snapshot_id)
    if command is not None and command.preparing:
        with command.savepoint():
            yield
        return

    if not console._store_command_applies():
        # A raw transaction cannot recover reprocessing without a command owner.
        raise ConsoleError("reprocessing_store_command_required")
    with console._store_command(snapshot_id, lock_row=True, buffered=False):
        yield
