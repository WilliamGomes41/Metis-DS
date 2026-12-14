"""Open one original passage or verify many records against one frozen source."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO
from typing import Any

import fitz

from src.console_error import ConsoleError
from src.review import open_original_v1
from src.review.review_command_state_v1 import active_review_command


# Open-original failures that mean the record cannot be shown from its source.
OPEN_ORIGINAL_REQUIRED_CODES = frozenset({
    "source_locator_missing", "freeze_bytes_missing", "locator_kind_mismatch", "unsupported_locator"})


def open_source_passage(
    self, *, snapshot_id: str, object_id: str, include_document: bool = False,
) -> dict[str, Any]:
    envelope = self._envelope(snapshot_id)
    # Borrow the current rows and copy only the one this passage opens.
    target = next((row for row in self._read_current_objects(snapshot_id, envelope=envelope)
                   if row["object_id"] == object_id), None)
    if target is None:
        raise ConsoleError("unknown_object")
    target = deepcopy(target)
    _, freeze_bytes = self._verified_source_bytes(envelope)
    try:
        opened = open_original_v1.open_source_passage(
            freeze_bytes=freeze_bytes,
            content_kind=envelope["content_kind"],
            locator=None,
            object_record=target,
            include_locators=include_document,
        )
        if include_document:
            opened.update(freeze_bytes=freeze_bytes, content_kind=envelope["content_kind"])
        return opened
    except open_original_v1.OpenOriginalError as exc:
        raise ConsoleError(exc.code) from exc


def _require_open_original(self, snapshot_id: str, object_id: str) -> dict[str, Any]:
    try:
        command = active_review_command(self, snapshot_id)
        if command is not None and command.inputs.original_checks is not None:
            target = command.current_object(object_id)
            if target is None:
                raise ConsoleError('unknown_object')
            return command.inputs.require_original(target)
        return self.open_source_passage(snapshot_id=snapshot_id, object_id=object_id)
    except ConsoleError as exc:
        if exc.code in OPEN_ORIGINAL_REQUIRED_CODES:
            raise ConsoleError("open_original_required") from exc
        raise


@contextmanager
def _open_original_reader(self, envelope: dict[str, Any], freeze_bytes: bytes | None):
    """_require_open_original for many records of one already-verified source.

    The caller has read the current objects and verified the source bytes once;
    a PDF is opened once. Each record gets the same check and error codes.
    """
    document = None
    if freeze_bytes is not None and envelope["content_kind"] == "pdf":
        document = fitz.open(stream=BytesIO(freeze_bytes), filetype="pdf")

    def require(record: dict[str, Any]) -> dict[str, Any]:
        try:
            return open_original_v1.open_source_passage(
                freeze_bytes=freeze_bytes, content_kind=envelope["content_kind"],
                locator=None, object_record=record, pdf_document=document,
            )
        except open_original_v1.OpenOriginalError as exc:
            if exc.code in OPEN_ORIGINAL_REQUIRED_CODES:
                raise ConsoleError("open_original_required") from exc
            raise ConsoleError(exc.code) from exc
    try:
        yield require
    finally:
        if document is not None:
            document.close()
