"""Shared error contract for operations exposed by the console."""
from __future__ import annotations


SNAPSHOT_OBJECT_WRITE_CONFLICT = "snapshot_object_write_conflict"


class ConsoleError(ValueError):
    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        current_revision: str | None = None,
    ) -> None:
        self.code = code
        self.current_revision = current_revision
        super().__init__(message or code)
