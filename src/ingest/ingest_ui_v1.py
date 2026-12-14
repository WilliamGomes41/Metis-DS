"""Document submission form and receipt redirect for the operations console."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode
import uuid

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_error import ConsoleError
from src.console_presentation_v1 import _esc, _nav, _page, _task_links
from src.ingest.ingest_limits_v1 import read_upload_limited
from src.operations_console_v1 import ALLOWED_CLASSES, OperationsConsole
from src.review.review_configuration_v1 import CONTRACT_V2, FOUR_EYES_CHOICE_V2
from src.review.review_policy_v1 import CONTRACT

FILENAME_HINT = (
    "Bestandsnaam: letters, cijfers, punt, streepje of underscore. "
    "Spaties en accenten worden automatisch aangepast. "
    "De titel hieronder mag wél spaties bevatten."
)


def document_class_options(selected: str = "richtlijn") -> str:
    return "".join(
        f'<option value="{_esc(name)}"{" selected" if name == selected else ""}>{_esc(name)}</option>'
        for name in ALLOWED_CLASSES
    )


def _document_options(rows: list[dict[str, Any]], selected: str = "") -> str:
    options = ['<option value="">Kies een document</option>']
    for row in rows:
        label = f'{row["title"]} · {row["version"]} · {row["family"]}'
        snap = row["snapshot_id"]
        options.append(
            f'<option value="{_esc(snap)}"{" selected" if snap == selected else ""}>{_esc(label)}</option>'
        )
    return "".join(options)


def install_ingest_routes(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.get("/ingest", response_class=HTMLResponse)
    def ingest_get(request: Request) -> str:
        account = require(request)
        reviewers = state.list_reviewer_accounts()
        options = "".join(
            f'<option value="{_esc(row["account_id"])}">{_esc(row["display_name"])} ({_esc(row["username"])})</option>'
            for row in reviewers
        )
        documents = state.list_document_cards()
        family_options = "".join(
            f'<option value="{_esc(family)}"></option>'
            for family in sorted({str(row.get("family") or "") for row in documents if row.get("family")}, key=str.casefold)
        )
        return _page(
            f"""
            {_nav(account, "ingest")}
            <section class="room ingest-room">
              <h1>Document inleveren</h1>
              <p class="lead">Voeg een document toe voor beoordeling.</p>
              {_task_links("ingest")}
              <form method="post" action="/ingest" enctype="multipart/form-data" class="ingest-form">
                <input type="hidden" name="command_id" value="{uuid.uuid4().hex}">
                <div class="sections">
                  <div class="section">
                    <h2>Bron</h2>
                    <label for="file">Bronbestand (HTML, PDF of beslisboom)</label>
                    <input id="file" type="file" name="file" aria-describedby="filename-help">
                    <p id="filename-help" class="field-help">{_esc(FILENAME_HINT)}</p>
                    <label for="url">Of een link naar het PDF-bestand</label>
                    <input id="url" name="url" placeholder="https://...">
                  </div>
                  <div class="section">
                    <h2>Document</h2>
                    <div class="field-row">
                      <div>
                        <label for="title">Titel</label>
                        <input id="title" name="title" required>
                      </div>
                      <div>
                        <label for="version">Versienummer van het brondocument</label>
                        <input id="version" name="version" required pattern="[0-9]+(\\.[0-9]+)*" inputmode="numeric" placeholder="bijv. 2.13" autocomplete="off">
                        <p class="field-help">Alleen getallen met punten, bijvoorbeeld 1.0 of 2.13. Geen jaartal.</p>
                      </div>
                    </div>
                    <div class="field-row">
                      <div>
                        <label for="date">Publicatiedatum (colofon)</label>
                        <div class="date-nl-wrap">
                          <input id="date" name="date" type="date" required lang="nl" autocomplete="off">
                          <p class="date-nl-display" data-date-nl aria-live="polite">dd-mm-jjjj</p>
                        </div>
                        <p class="field-help">Datum uit het colofon / publicatiedatum, weergave dd-mm-jjjj. Leeg is niet toegestaan.</p>
                      </div>
                      <div>
                        <label for="class_">Documenttype</label>
                        <select id="class_" name="class_">{document_class_options()}</select>
                      </div>
                    </div>
                    <label for="family">Onderwerp</label>
                    <input id="family" name="family" required autocomplete="off" list="family-options" placeholder="Kies bestaand of typ nieuw onderwerp">
                    <datalist id="family-options">{family_options}</datalist>

                    <label for="ingest_kind">Nieuw of nieuwe versie</label>
                    <select id="ingest_kind" name="ingest_kind">
                      <option value="new">Nieuw document</option>
                      <option value="new_version">Nieuwe versie van een bestaand document</option>
                    </select>
                    <div id="replaces-row" hidden>
                      <label for="replaces_document">Bestaand document</label>
                      <select id="replaces_document" name="replaces_document">{_document_options(documents)}</select>
                    </div>
                    <label for="live_url">Link naar de online bron (optioneel)</label>
                    <input id="live_url" name="live_url">
                    <label for="source_status">Vaststellingsstatus volgens de bron</label>
                    <select id="source_status" name="source_status"><option value="unknown">Niet opgegeven</option><option value="established">Vastgesteld</option><option value="draft">Concept</option></select>
                  </div>
                  <div class="section">
                    <h2>Reviewers</h2>
                    <fieldset id="review-configuration">
                      <legend>Wie beoordeelt dit document?</legend>
                      <input type="hidden" name="review_mode" value="choice">
                      <div class="choice-row">
                        <label class="choice"><input type="radio" name="review_option" value="uploader_sole" required> Alleen ik</label>
                        <label class="choice"><input type="radio" name="review_option" value="one_other" required> Een collega</label>
                        <label class="choice"><input type="radio" name="review_option" value="uploader_and_other" required> Een collega en ik</label>
                        <label class="choice"><input type="radio" name="review_option" value="two_others" required> Twee collega's</label>
                      </div>
                      <div id="review-colleagues">
                        <label for="review_reviewers">Welke collega's (niet nodig bij Alleen ik)</label>
                        <select id="review_reviewers" name="review_reviewers" multiple size="6" aria-describedby="review-reviewers-help">{options}</select>
                        <p id="review-reviewers-help" class="field-help">Houd Ctrl (Mac: Cmd) ingedrukt om een tweede collega te kiezen.</p>
                      </div>
                    </fieldset>
                    <fieldset id="review-four-eyes">
                      <legend>Is het vierogenprincipe verplicht?</legend>
                      <div class="choice-row">
                        <label class="choice"><input type="radio" name="four_eyes" value="no"> Nee, één beoordeling is voldoende</label>
                        <label class="choice"><input type="radio" name="four_eyes" value="yes"> Ja, beide personen moeten goedkeuren</label>
                      </div>
                    </fieldset>
                    <fieldset>
                      <details id="review-more">
                        <summary>Meer opties</summary>
                        <label for="review_readers">Lezers (lezen mee, keuren niet goed)</label>
                        <select id="review_readers" name="review_readers" multiple size="6">{options}</select>
                      </details>
                    </fieldset>

                  </div>
                </div>
                <div class="form-submit">
                  <button class="btn-primary" type="submit" id="ingest-submit">Inleveren</button>
                  <p id="ingest-status" role="status" aria-live="polite" aria-atomic="true" hidden></p>
                </div>
              </form>
            </section>
            <script>
            (function () {{
              var button = document.getElementById("ingest-submit");
              var form = button.form;
              var status = document.getElementById("ingest-status");
              var submitting = false;
              form.addEventListener("submit", function (event) {{
                if (submitting) {{ event.preventDefault(); return; }}
                submitting = true;
                form.setAttribute("aria-busy", "true");
                button.disabled = true;
                button.textContent = "Bezig met inleveren…";
                status.hidden = false;
                status.textContent = "Je document wordt veilig opgeslagen. Daarna opent Vorming met je document geselecteerd. De bronverwerking start pas wanneer je op Starten klikt.";
              }});
              var fourEyes = document.getElementById("review-four-eyes");
              function showFourEyes() {{
                if (!fourEyes || !form.querySelectorAll) return;
                var picked = form.querySelector("[name=review_option]:checked");
                var two = !!picked && (picked.value === "uploader_and_other" || picked.value === "two_others");
                fourEyes.hidden = !two;
                fourEyes.disabled = !two;
                fourEyes.querySelectorAll("input").forEach(function (input) {{ input.required = two; }});
              }}
              if (form.querySelectorAll) form.querySelectorAll("[name=review_option]").forEach(function (input) {{
                input.addEventListener("change", showFourEyes);
              }});
              showFourEyes();
              window.addEventListener("pageshow", function () {{
                submitting = false;
                form.removeAttribute("aria-busy");
                button.disabled = false;
                button.textContent = "Inleveren";
                status.hidden = true;
                status.textContent = "";
              }});
              var kind = document.getElementById("ingest_kind");
              var row = document.getElementById("replaces-row");
              function sync() {{ row.hidden = kind.value !== "new_version"; }}
              kind.addEventListener("change", sync);
              sync();
              var date = document.getElementById("date");
              var out = document.querySelector("[data-date-nl]");
              function showNl() {{
                if (!date || !out) return;
                if (!date.value) {{ out.textContent = "dd-mm-jjjj"; return; }}
                var parts = date.value.split("-");
                if (parts.length !== 3) {{ out.textContent = "dd-mm-jjjj"; return; }}
                out.textContent = parts[2] + "-" + parts[1] + "-" + parts[0];
              }}
              if (date) {{
                date.addEventListener("input", showNl);
                date.addEventListener("change", showNl);
                showNl();
              }}
            }})();
            </script>
            <script>
            (function () {{
              // "Alleen ik" needs no colleagues: hide the list and send none.
              var colleagues = document.getElementById("review-colleagues");
              var list = document.getElementById("review_reviewers");
              var options = document.querySelectorAll('input[name="review_option"]');
              var label = colleagues.querySelector("label");
              var help = document.getElementById("review-reviewers-help");
              function syncColleagues() {{
                var chosen = document.querySelector('input[name="review_option"]:checked');
                var alone = !!chosen && chosen.value === "uploader_sole";
                var two = !!chosen && chosen.value === "two_others";
                // Ask for colleagues only once the chosen form of review needs them.
                colleagues.hidden = !chosen || alone;
                list.disabled = alone;
                if (label) label.textContent = two ? "Kies twee collega's" : "Kies een collega";
                if (help) help.hidden = !two;
              }}
              options.forEach(function (radio) {{ radio.addEventListener("change", syncColleagues); }});
              syncColleagues();
            }})();
            </script>
            """
        )

    @app.post("/ingest", response_class=HTMLResponse)
    async def ingest_post(
        request: Request,
        ingest_kind: str = Form(...),
        title: str = Form(...),
        version: str = Form(...),
        date: str = Form(...),
        live_url: str = Form(""),
        class_: str = Form(...),
        family: str = Form(...),
        url: str = Form(""),
        replaces_document: str = Form(""),
        named_reviewers: list[str] = Form(default=[]),
        review_mode: str = Form("legacy"),
        primary_reviewer: str = Form(""),
        review_option: str = Form(""),
        four_eyes: str = Form(""),
        review_reviewers: list[str] = Form(default=[]),
        review_readers: list[str] = Form(default=[]),
        source_status: str = Form("unknown"),
        command_id: str = Form(""),
        file: UploadFile | None = File(None),
    ) -> str:
        account = await asyncio.to_thread(require, request)
        filename = None
        data = None
        content_type = None
        if file is not None and file.filename:
            filename = file.filename
            data = await read_upload_limited(file)
            content_type = file.content_type
        if isinstance(named_reviewers, str):
            named_reviewers = [named_reviewers] if named_reviewers.strip() else []
        # The form names required reviewers once, in the B10 choice. Optional
        # participants are neither reviewers nor readers there, so only the
        # optional mode shows its own list.
        if not named_reviewers and review_mode == "required":
            named_reviewers = [i for i in review_reviewers if i.strip()]
        # H2-7 (a): het HTTP-uploadformulier MOET een B10-keuze meekrijgen.
        if not review_option.strip():
            raise ConsoleError("review_configuration_required")
        review_choice = {"option": review_option.strip(), "four_eyes_required": four_eyes == "yes",
                         "reviewers": [i for i in review_reviewers if i.strip()],
                         "readers": [i for i in review_readers if i.strip()]}
        policy = None
        if review_mode == "choice":
            # v2: wie beoordeelt en of vier ogen verplicht is zijn twee keuzes; de kernel
            # leidt de goedkeuringseis af. Bij twee personen MOET vier ogen expliciet gekozen zijn.
            if review_choice["option"] in FOUR_EYES_CHOICE_V2 and four_eyes not in {"yes", "no"}:
                raise ConsoleError("review_four_eyes_choice_required")
            review_choice["contract"] = CONTRACT_V2
        elif review_mode != "legacy":
            if review_mode not in {"single", "optional", "required"}:
                raise ConsoleError("invalid_review_policy")
            primary = primary_reviewer.strip() or account["account_id"]
            extras = [i for i in named_reviewers if i != primary]
            if (review_mode == "single" and extras) or (review_mode == "required" and not extras):
                raise ConsoleError("invalid_review_assignment")
            policy = {"contract": CONTRACT, "revision": 1, "primary": primary,
                      "assignments": [{"reviewer_id": i, "participation": review_mode} for i in extras]}
        receipt = await asyncio.to_thread(
            state.receive_source,
            actor_id=account["account_id"],
            filename=filename,
            data=data or None,
            content_type=content_type,
            url=url.strip() or None,
            ingest_kind=ingest_kind,
            title=title,
            version=version,
            date=date,
            live_url=live_url,
            class_=class_,
            family=family,
            named_reviewers=[] if policy else named_reviewers,
            review_policy=policy,
            review_choice=review_choice,
            source_status=source_status,
            command_id=command_id or None,
            replaces_snapshot_id=replaces_document.strip() or None,
        )
        target = "/annotations"
        return RedirectResponse(target + "?" + urlencode({"document": receipt["snapshot_id"], "received": "yes"}), status_code=303)
