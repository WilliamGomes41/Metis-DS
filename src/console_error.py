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


def docling_console_error(exc):
    """One Docling-to-console conversion for every extraction route.

    Carries the unverified page numbers (never text) to the attempt diagnostic.
    """
    error = ConsoleError(exc.code)
    error.unverified_pages = getattr(exc, "pages", None)
    error.page_findings = getattr(exc, "page_findings", None)
    return error
