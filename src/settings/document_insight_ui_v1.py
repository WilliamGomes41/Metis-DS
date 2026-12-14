"""Read-only document exports and processing diagnostics for assigned reviewers."""
from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from src.console_error import ConsoleError
from src.console_presentation_v1 import ERROR_COPY
from src.operations_console_v1 import OperationsConsole, PRE_REVIEW_BLOCKED
from src.vorming.processing_diagnostics_v1 import (
    passage_export_rows,
    passage_export_csv,
    processing_diagnostic_rows,
    processing_diagnostics,
)


def install_document_insight_routes(
    app: FastAPI, state: OperationsConsole, *,
    require: Callable[[Request], dict[str, Any]],
    read_evidence: Callable[[OperationsConsole, str], bytes],
) -> None:
    @app.get("/inzicht/document/passages")
    def review_passages_export(request: Request, document: str = "", format: str = "json") -> Response:
        account = require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if format not in {"json", "csv"}:
            return JSONResponse({"error": "unsupported_export_format"}, status_code=400)
        objects, revision = state.snapshot_objects_and_revision(snapshot_id)
        rows = passage_export_rows(objects)
        filename = re.sub(r"[^A-Za-z0-9_-]", "_", snapshot_id)
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}-passages.{format}"',
            "Cache-Control": "no-store",
        }
        if format == "csv":
            return Response(passage_export_csv(rows), media_type="text/csv", headers=headers)
        return JSONResponse({
            "schema_version": "passage-export-v1",
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": revision,
            "passage_count": len(rows),
            "rows": rows,
        }, headers=headers)

    @app.get("/inzicht/document/verwerkingsbewijs")
    def review_processing_evidence_export(request: Request, document: str = "") -> Response:
        account = require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        payload = read_evidence(state, snapshot_id)
        filename = re.sub(r"[^A-Za-z0-9_-]", "_", snapshot_id)
        return Response(payload, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{filename}-processing-evidence.zip"',
            "Cache-Control": "no-store",
        })

    @app.get("/inzicht/document/diagnostiek", response_class=JSONResponse)
    def review_processing_diagnostics(request: Request, document: str = "") -> JSONResponse:
        account = require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        if not snapshot_id:
            raise ConsoleError("unknown_snapshot")
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        envelope = state._processing_history_envelope(snapshot_id)
        objects = state.snapshot_objects(snapshot_id)
        pre_review_blocked = envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED
        processing = state.processing_status(snapshot_id, actor_id=account["account_id"])
        blocker = processing.get("error_code") or processing.get("reason_code") or str(envelope.get("processing_blocker") or "")
        blocker = blocker if blocker in ERROR_COPY else None
        payload = {
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": state.objects_revision(snapshot_id),
            "processing_attempts": envelope.get("processing_attempts", []),
            "processing_recovery": envelope.get("processing_recovery"),
            "processing": processing,
            "diagnostics": processing_diagnostics(objects),
            "pre_review": {
                "blocked": pre_review_blocked,
                "reason_code": blocker if pre_review_blocked else None,
                "message": (ERROR_COPY.get(blocker, "De voorcontrole is geblokkeerd; laat de beheerder de oorzaak onderzoeken.")
                            if pre_review_blocked else "Geen opgeslagen voorcontroleblokkade. Dit is geen bewijs van geslaagde verwerking."),
                "object_count": len(objects),
                "diagnostics_scope": "stored_objects_only",
                "note": "De kandidaattellers beschrijven alleen opgeslagen objecten. Nul kandidaten betekent niet dat de voorcontrole is geslaagd. Nieuwe herstelpogingen bewaren hun uitkomst, veilige foutcode en eventuele validatiereden en verwerkingsreferentie. Historische ontbrekende gegevens worden niet achteraf ingevuld.",
            },
        }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/inzicht/document/detaildiagnostiek", response_class=JSONResponse)
    def review_processing_diagnostics_detail(request: Request, document: str = "") -> JSONResponse:
        account = require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        if not snapshot_id:
            raise ConsoleError("unknown_snapshot")
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        objects = state.snapshot_objects(snapshot_id)
        payload = {
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": state.objects_revision(snapshot_id),
            "rows": processing_diagnostic_rows(objects),
        }
        return JSONResponse(payload)
