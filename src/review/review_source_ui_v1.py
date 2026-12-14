"""Review access to the selected section, passage and frozen original."""
from __future__ import annotations

from collections.abc import Callable
import html
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response

from src.console_error import ConsoleError
from src.console_presentation_v1 import _nav, _page, requested_review_task
from src.operations_console_v1 import OperationsConsole
from src.review.ko_document_context_ui_v1 import render_source_section
from src.review.open_original_v1 import (
    OpenOriginalError, full_document_segments, parse_page_bbox, researcher_visible_prose,
)


def install_review_source_routes(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.get("/review/context-section", response_class=HTMLResponse)
    def review_context_section(request: Request, document: str, object: str, task: str = ""):
        safe_task = requested_review_task(task)
        return HTMLResponse(render_source_section(state, require(request), document, object,
            task=safe_task), headers={'Cache-Control': 'no-store'})

    @app.get("/review/bronpassage", response_class=HTMLResponse)
    def review_bronpassage(request: Request, document: str = "", object: str = "", task: str = "") -> str:
        safe_task = requested_review_task(task)
        account = require(request)
        chosen = document.strip()
        object_id = object.strip()
        if not chosen or not object_id:
            raise ConsoleError("unknown_object")
        opened = state.open_source_passage(
            snapshot_id=chosen, object_id=object_id, include_document=True,
        )
        source_url = html.escape(
            f"/review/brondocument?document={quote(chosen, safe='')}&object={quote(object_id, safe='')}",
            quote=True,
        )
        back_params = {"document": chosen, "object": object_id}
        if safe_task:
            back_params["task"] = safe_task
        back_url = html.escape("/review?" + urlencode(back_params), quote=True)
        passage = html.escape(researcher_visible_prose(opened.get("passage") or ""), quote=True)
        if opened["content_kind"] == "pdf":
            page, _ = parse_page_bbox(opened["locator_value"])
            document_html = (
                f'<p>De PDF opent op pagina {page}. Alle bronfragmenten van de geselecteerde passage zijn gemarkeerd.</p>'
                f'<object data="{source_url}#page={page}" type="application/pdf" '
                'style="width:100%;height:80vh" aria-label="Volledige richtlijn">'
                '<p>De PDF kan hier niet worden weergegeven. Gebruik de downloadlink hieronder.</p>'
                '</object>'
            )
        else:
            try:
                segments = full_document_segments(
                    opened["freeze_bytes"], opened["content_kind"],
                    opened.get("locators") or [{"locator_type": opened["locator_type"], "locator_value": opened["locator_value"]}],
                )
            except OpenOriginalError as exc:
                raise ConsoleError(exc.code) from exc
            found = any(selected and text.strip() for text, selected in segments)
            marked = "".join(
                '<mark class="broncontext-marked">' + html.escape(text, quote=True) + '</mark>'
                if selected else html.escape(text, quote=True)
                for text, selected in segments
            )
            warning = "" if found else (
                '<p class="muted">De geselecteerde passage staat hierboven; '
                'deze kon niet eenduidig in de volledige tekst worden gemarkeerd.</p>'
            )
            document_html = (
                '<p class="muted">Veilige tekstweergave van het volledige brondocument. Afbeeldingen en oorspronkelijke opmaak staan in de download.</p>' + warning + '<div class="full-source-text" style="white-space:pre-wrap">'
                + marked + '</div>'
            )
        return _page(
            f"""
            {_nav(account, "review")}
            <section class="room">
              <h1>Volledige richtlijn</h1>
              <p class="lead">Het vastgelegde origineel dat bij deze bronpassage hoort.</p>
              <article class="object">
                <h2>Geselecteerde bronpassage</h2>
                <p class="bronpassage-prose">{passage}</p>
              </article>
              <section aria-label="Volledig brondocument" data-full-source>
                {document_html}
              </section>
              <p><a class="btn-secondary" href="{source_url}&amp;download=true">Download volledig origineel</a></p>
              <p><a class="btn-secondary" href="{back_url}">Terug naar review</a></p>
            </section>
            """
        )

    @app.get("/review/brondocument")
    def review_brondocument(
        request: Request, document: str = "", object: str = "", download: bool = False,
    ) -> Response:
        require(request)
        opened = state.open_source_passage(
            snapshot_id=document.strip(), object_id=object.strip(), include_document=True,
        )
        kind = opened["content_kind"]
        # Only PDF is displayed inline. Uploaded HTML is always an attachment;
        # the console displays an escaped, inert text projection instead.
        extension = {"pdf": "pdf", "html": "html", "boom": "json", "json": "json"}.get(kind, "txt")
        inline_pdf = kind == "pdf" and not download
        disposition = "inline" if inline_pdf else "attachment"
        display_bytes = opened["freeze_bytes"]
        if inline_pdf:
            import fitz

            # Highlight every contributing fragment on a disposable display
            # copy; the immutable source and original download are unchanged.
            locators = opened.get("locators") or [{"locator_value": opened["locator_value"]}]
            with fitz.open(stream=display_bytes, filetype="pdf") as pdf:
                for locator in locators:
                    page, bbox = parse_page_bbox(locator["locator_value"])
                    pdf_page = pdf[page - 1]
                    pdf_page.draw_rect(
                        fitz.Rect(bbox), color=(1, 0.55, 0), fill=(1, 1, 0),
                        fill_opacity=0.25, overlay=True,
                    )
                display_bytes = pdf.tobytes()
        return Response(
            display_bytes,
            media_type="application/pdf" if inline_pdf else "application/octet-stream",
            headers={
                "Content-Disposition": f'{disposition}; filename="richtlijn.{extension}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
            },
        )
