"""Nox: a read-only page companion for signed-in console pages.

It explains the current page and visible errors, lists existing diagnostics
(``/inzicht/api/documents``) and starts the existing view check. It owns no
durable state: every action goes through the existing routes and their
authorization; a report is composed in the browser and never stored here.
"""
from __future__ import annotations

import os
from functools import lru_cache
from hashlib import sha256
from html import escape
from pathlib import Path
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash

SCRIPT = Path(__file__).resolve().parents[1] / "assets" / "brand" / "care-companion.js"
NOX = SCRIPT.parent / "nox.png"
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
STATES = ("queued", "running", "completed", "failed", "cancelled")


def _script_url() -> str:
    # Static files keep fixed mtimes in the deploy package; version by content.
    try:
        return "/brand/care-companion.js?v=" + sha256(SCRIPT.read_bytes()).hexdigest()[:16]
    except OSError:
        return "/brand/care-companion.js"


@lru_cache(maxsize=1)
def _nox_url(path: Path, _revision: tuple[int, int, int]) -> str:
    # File metadata invalidates the local cache. ZIP deployments have fixed
    # timestamps, so only the content hash belongs in the browser URL.
    return "/brand/nox.png?v=" + sha256(path.read_bytes()).hexdigest()[:16]


def _nox_markup() -> str:
    try:
        info = NOX.stat()
        url = _nox_url(NOX, (info.st_ino, info.st_mtime_ns, info.st_ctime_ns))
    except OSError:
        url = "/brand/nox.png"
    return (
        f'<img class="care-nox" src="{url}" alt="" width="1024" height="1536" '
        'aria-hidden="true">'
    )


def markup(current: str = "") -> str:
    """Companion shell for authenticated navigation; content is built client side."""
    from src.request_diagnostics_v1 import deployed_commit
    from src.console_release_v1 import console_release
    disabled = ' '.join(name for name in ('speech', 'commands', 'follow')
                        if os.getenv('METIS_NOX_' + name.upper()) == '0')
    disabled_attr = f' data-disabled="{disabled}"' if disabled else ''
    room = escape(current or "page", quote=True)
    commit = escape(deployed_commit() or "", quote=True)
    version = escape(console_release()["version"] or "", quote=True)
    return f'''<div class="care-companion" data-care-companion{disabled_attr} data-room="{room}" data-commit="{commit}" data-version="{version}">
  <div class="care-panel" id="care-panel" role="dialog" aria-modal="false" aria-labelledby="care-title" hidden>
    <div class="care-panel-head">
      <h2 id="care-title">Nox</h2>
      <button class="care-close quiet" type="button" data-care-close aria-label="Sluit Nox">×</button>
    </div>
    <div class="care-panel-body" data-care-body></div>
  </div>
  <button class="care-toggle" type="button" data-care-toggle aria-expanded="false" aria-controls="care-panel"
          title="Nox" aria-label="Open Nox: hulp, meldingen en weergavecontrole">{_nox_markup()}<span class="care-dot" data-care-dot hidden></span></button>
</div>
<script src="/brand/page-readiness.js?v={sha256((SCRIPT.parent / "page-readiness.js").read_bytes()).hexdigest()[:16]}" defer></script>
<script src="{_script_url()}" defer></script>'''


def _check_summary(row: dict) -> dict:
    result = row.get("result") or {}
    verdicts = [check.get("verdict") for check in result.get("checks") or []]
    return {
        "id": row["id"], "state": row["state"] if row["state"] in STATES else "failed",
        "created_at": str(row.get("created_at") or ""),
        "reason": str(result.get("reason") or ""),
        "passed": verdicts.count("pass"), "differences": verdicts.count("fail"),
        "not_established": verdicts.count("not_established"),
        "evidence": bool(result.get("evidence")),
    }


def install(app, state, require) -> None:
    @app.get("/raad/meldingen")
    def companion_notices(request: Request, offset: int = 0) -> JSONResponse:
        from src.settings.insight_v1 import MAX_SCAN, documents_projection
        page = documents_projection(state, require(request), state_filter="attention", limit=8, scan_limit=MAX_SCAN, offset=offset, partial_on_error=True)
        return JSONResponse({"documents": page["documents"],
                             "complete": page["next_offset"] is None and not page["telemetry_partial"] and not page["metadata_partial"] and not page["diagnostic_partial"],
                             "next_offset": page["next_offset"]}, headers=HEADERS)

    @app.get("/raad/weergavecontrole")
    def companion_view_check(request: Request, document: str = "", attempt: str = "") -> JSONResponse:
        from src.settings.view_check import ViewCheckAccessDenied, context
        account = require(request)
        if not document or len(document) > 200 or len(attempt) > 200:
            return JSONResponse({"available": False, "reason": "no_document"}, headers=HEADERS)
        service = getattr(app.state, "view_checks", None)
        if service is None:
            return JSONResponse({"available": False, "reason": "not_configured"}, headers=HEADERS)
        body: dict = {"available": True, "document": document, "attempt": attempt, "form": None}
        pinned = None
        try:
            # The worker's context builder checks the current named reviewer first.
            pinned = context(state, account["account_id"], document, attempt)
        except ViewCheckAccessDenied:
            return JSONResponse({"available": False, "reason": "not_named_reviewer"}, headers=HEADERS)
        except ConsoleError:
            return JSONResponse({"available": False, "reason": "not_available"}, headers=HEADERS)
        except ValueError as error:
            body["reason"] = "not_supported"
            if str(error) != "scenario_not_supported":
                body["checks"] = []
                return JSONResponse(body, headers=HEADERS)
        else:
            pinned["origin"] = service.config.origin
            body["form"] = {"document": document, "attempt": attempt,
                            "expected_revision": pinned["revision"], "expected_context": stable_hash(pinned),
                            "request_key": uuid4().hex}
        history = service.store.companion_history(account["account_id"], document, attempt, pinned)
        body["checks"] = [_check_summary(row) for row in history]
        return JSONResponse(body, headers=HEADERS)
