"""Authorized quality table and report history in Inzicht; no workflow authority."""
from copy import deepcopy
from datetime import datetime, timezone
from html import escape
import logging
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import HTMLResponse

from src.console_error import ConsoleError
from src.settings.quality_evidence_v1 import instant
from src.settings.quality_metrics_v1 import REVIEW_DEFINITION, build_report
from src.settings.quality_metrics_store_v1 import quality_store
from src.settings.quality_scope_v1 import QualityViewError, current_quality_scope, quality_documents, validate_filters
from src.publication.publish_authorization_v1 import current_review_bindings
from src.request_diagnostics_v1 import diagnostic_phase
from src.review.review_ledger import read_events
from src.review.revision_workflow import current_revisions
from src.workflows.workflow_transaction_v1 import workflow_read_transaction

LOG = logging.getLogger(__name__)


def capture(state, account, *, include_fragments=True):
    """Own metadata, then freeze assigned SQL inputs before external work.

    Metadata and detail capture share one SQL snapshot. No consumer or
    source computation runs with an open read transaction.
    """
    owner = state.workflow_document_store
    with state.document_read_operation():
        with workflow_read_transaction(owner):
            cards = state.list_document_cards()
            ids = [row["snapshot_id"] for row in quality_documents(cards, account["account_id"])]
            envelopes = owner.get_envelopes(ids)
            with diagnostic_phase("objects_read"):
                histories = owner.list_object_histories_batch(ids)
            from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError
            try:
                bindings = state.workflow_review_store.read_bindings(ids)
            except WorkflowReviewStoreError as exc:
                raise ConsoleError("workflow_review_unavailable", str(exc)) from exc
            # Attribution needs IDs only; never fetch another source's object payloads.
            with owner._connect() as con:
                object_ids = con.execute("SELECT DISTINCT snapshot_id,object_id FROM workflow.document_objects").fetchall()
        ownership = {e["snapshot_id"]: {e["snapshot_id"]} for e in cards}
        for obj in object_ids:
            ownership.setdefault(obj["object_id"], set()).add(obj["snapshot_id"])
        # Source verification/reconstruction may touch disk/Blob or extract data.
        # Ledger dispatch may also be file-backed. Neither belongs in a SQL read.
        docs = []
        for envelope in envelopes:
            sid = envelope["snapshot_id"]
            objects = current_revisions(histories[sid], snapshot_id=sid)
            docs.append({"envelope": state._receipt(envelope), "objects": objects, "events": [],
                         "bindings": current_review_bindings(objects, bindings.get(sid, [])), "fragments": None})
        by_id = {d["envelope"]["snapshot_id"]: d for d in docs}
        for doc in docs if include_fragments else ():
            doc["fragments"] = state.review_source_fragments(doc["envelope"]["snapshot_id"], envelope=doc["envelope"])
        for event in read_events(state._ledger_path):
            payload = event.get("details") or {}
            sid = payload.get("snapshot_id") or (payload.get("review_interaction") or {}).get("snapshot_id")
            if not sid:
                candidates = ownership.get(event.get("object_id"), set())
                sid = next(iter(candidates)) if len(candidates) == 1 else None
            if sid in by_id:
                by_id[sid]["events"].append(deepcopy(event))
        return {"documents": docs, "observed_at": instant()}


def quality_view(state, store, account, filters, requested_id=None):
    """The one quality measurement for both the table page and Inzicht charts.

    Same capture, authorization scope and immutable report store as before.
    """
    try:
        if requested_id:
            record = store.get_measurement(requested_id, owner=account['account_id'])
            if record is None or not record['definition_version'].startswith('quality-workprocess-'):
                raise QualityViewError(404, "Dit rapport is niet beschikbaar voor jou.")
        else:
            inputs = capture(state, account, include_fragments=False)
            inputs["filters"] = filters
            inputs["observation_day"] = inputs["observed_at"][:10]
            record = store.calculate(owner=account["account_id"], inputs=inputs, definition=REVIEW_DEFINITION,
                build=lambda i: build_report(i["documents"], as_of=i["observed_at"], filters=i["filters"],
                                             definition=REVIEW_DEFINITION))
        allowed = current_quality_scope(state, account)
        if not {d["envelope"]["snapshot_id"] for d in record["inputs"]["documents"]} <= allowed:
            raise QualityViewError(404 if requested_id else 409, "Dit rapport is niet beschikbaar voor jou.")
        history = store.history_headers(owner=account["account_id"], allowed_scope=allowed, legacy_only=True)
    except QualityViewError:
        raise
    except Exception as exc:
        LOG.exception("Quality report unavailable")
        raise QualityViewError(503, "De meting is niet beschikbaar. Je werk blijft behouden. Vernieuw de pagina om opnieuw te proberen; eerdere rapporten blijven bewaard.") from exc
    return {"record": record, "report": record["report"], "history": history}


def install_quality_routes(app, state, require, page, *, nav, tabs=lambda current: ""):
    store = quality_store(state)
    app.state.quality_store = store

    def quality(request: Request):
        account = require(request)
        context = {k: v for k, v in request.query_params.items() if k not in {"tab", "view"}}
        graph_url = escape('/inzicht?' + urlencode({**context, 'tab': 'kwaliteit'}), quote=True)
        body = (nav(account, "settings") + '<section class="room">' + tabs("kwaliteit") + '<h1>Kwaliteit &amp; werkproces</h1>'
                '<p>Automatisch afgeleid uit bestaande verwerking en review, voor bronnen waarvan je uploader of aangewezen reviewer bent.</p>'
                f'<nav aria-label="Kwaliteitsweergave"><a href="{graph_url}">Grafieken</a> · <strong aria-current="page">Tabel en rapporthistorie</strong></nav>')
        try:
            filters = validate_filters(request.query_params)
            view = quality_view(state, store, account, filters, request.query_params.get("report"))
        except QualityViewError as exc:
            if exc.status == 400:
                return HTMLResponse(page('<h1>Ongeldige periode</h1><a href="/inzicht?tab=kwaliteit&amp;view=table">Terug</a>'), status_code=400)
            return HTMLResponse(page(body + f'<p>{escape(exc.reason)}</p></section>'), status_code=exc.status)
        report, history = view["report"], view["history"]
        filters = report["filters"]
        esc = lambda value: escape(str(value))
        body += '<form method="get" action="/inzicht"><input type="hidden" name="tab" value="kwaliteit"><input type="hidden" name="view" value="table"><input type="hidden" name="analysis" value="review"><p>Ingestcohort (UTC; activiteit tot gegevensgrens)</p>'
        for key, label, typ in (("from", "Vanaf", "date"), ("to", "Tot en met", "date"), ("kind", "Inhoudstype", "text"), ("ingest", "Ingesttype", "text")):
            body += f'<label>{label} <input type="{typ}" name="{key}" value="{esc(filters.get(key, ""))}"></label> '
        body += '<label>Verwerkingsroute <select name="route">'
        for value, label in (("", "Alle routes"), ("deterministic", "Deterministisch"), ("semantic", "Semantisch"), ("mixed", "Gemengd"), ("remainder", "Resterende bronpassages"), ("unknown", "Onbekend")):
            selected = " selected" if filters.get("route", "") == value else ""
            body += f'<option value="{value}"{selected}>{label}</option>'
        body += '</select></label> <button class="btn-primary" type="submit">Verversen</button></form>'
        completed = view["record"]["completed_at"]
        display_time = datetime.fromisoformat(completed).astimezone(timezone.utc).strftime("%d-%m-%Y %H:%M UTC")
        body += f'<p>Berekend op <time datetime="{esc(completed)}">{display_time}</time> · gegevensgrens {esc(report["as_of"])} · definitie {esc(report["definition_version"])} · {report["cohort_size"]} bronnen</p>'
        body += '<h2>Hoe vaak zijn voorstellen direct bruikbaar?</h2><table><thead><tr><th>Route van het voorstel</th><th>Direct / eerste besluiten</th><th>Vergelijkbaar</th><th>Percentage</th><th>Herstelverzoeken</th><th>Correcties</th></tr></thead><tbody>'
        labels = {"deterministic": "Deterministisch", "semantic": "Semantisch", "remainder": "Resterende bronpassages", "unknown": "Onbekend"}
        for route, row in report["routes"].items():
            rate = f'{row["direct_rate"]:.0%}' if row["direct_rate"] is not None else 'Niet volledig meetbaar'
            body += f'<tr><td>{labels[route]}</td><td>{row["direct"]} / {row["first_decisions"]}</td><td>{row["known_comparisons"]} / {row["first_decisions"]}</td><td>{rate}</td><td>{row["repair_requests"]}</td><td>{row["corrections"]}</td></tr>'
        burden = report["burden"]
        body += f'</tbody></table><h2>Menselijke handelingen</h2><p>{burden["review_interactions"]} vastgelegde beslisinteracties; {burden["object_decisions"]} objectbesluiten. Legacy-besluiten zonder interactiebewijs: {burden["legacy_unmeasured_decisions"]}. Een batch telt als één interactie.</p>'
        if 'open_passages' in report:
            body += '<h2>Oorspronkelijke passagetelling</h2><table><thead><tr><th>Bron</th><th>Route</th><th>Open passages</th><th>Leeftijd onafgehandelde bron</th><th>Verwerkingsblokkade</th></tr></thead><tbody>'
            for doc in report["documents"]:
                age = f'{doc["source_age_days"]:.1f} dagen' if doc["source_age_days"] is not None else 'Niet van toepassing / onbekend'
                body += f'<tr><td>{esc(doc["title"])}</td><td>{esc(doc["route"])}</td><td>{doc["open_passages"]}</td><td>{age}</td><td>{esc(doc["processing_blocker"] or "—")}</td></tr>'
            body += '</tbody></table>'
        body += '<h2>Doorlooptijd en inhoudelijke problemen</h2>'
        duration = report["publication_duration_seconds"]
        body += f'<p>Ingest tot eerste publicatie: {duration["samples"]} waarnemingen. Mediaan: {round(duration["median"] / 86400, 1) if duration["median"] is not None else "onbekend"} dagen.</p>'
        body += '<table><thead><tr><th>Route</th><th>Afwijzingen</th><th>Correcties na goedkeuring</th><th>Gewijzigde inhoud</th></tr></thead><tbody>'
        field_labels = {"text": "tekst", "type": "type", "relations": "relaties", "semantics": "aanbevelingsbetekenis"}
        for route, row in report["routes"].items():
            changes = ', '.join(f'{field_labels.get(k, k)}: {v}' for k, v in row['changed_fields'].items()) or 'Geen vastgelegd verschil'
            body += f'<tr><td>{labels[route]}</td><td>{row["rejections"]}</td><td>{row["corrections_after_approval"]}</td><td>{esc(changes)}</td></tr>'
        body += '</tbody></table><p>Dit zijn waargenomen review- en herstelsignalen. Een wijziging bewijst op zichzelf geen inhoudelijke fout.</p>'
        body += '<p>' + esc(report["readiness_duration"]["reason"]) + '</p><p>' + esc(report["clinical_errors"]["reason"]) + '</p>'
        discrepancies = report.get("source_discrepancies")  # absent in reports of definition 1.0.0
        if discrepancies is not None:
            from src.review.source_discrepancy_v1 import CATEGORIES
            body += ('<h2>Gemelde discrepanties met de originele tekst</h2>'
                     f'<p>{discrepancies["reports"]} gemelde discrepanties, waarvan {discrepancies["critical"]} kritiek '
                     '(tekst of bronplek wijkt af). Melden is optioneel; geen melding bewijst geen overeenstemming.</p>'
                     '<table><thead><tr><th>Soort</th><th>Meldingen</th></tr></thead><tbody>')
            for code, label in CATEGORIES.items():
                body += f'<tr><td>{esc(label)}</td><td>{discrepancies["categories"].get(code, 0)}</td></tr>'
            body += '</tbody></table><table><thead><tr><th>Vormingsroute</th><th>Model</th><th>Meldingen</th></tr></thead><tbody>'
            for row in discrepancies["by_formation"]:
                body += f'<tr><td>{esc(row["formation_mode"])}</td><td>{esc(row["model"])}</td><td>{row["reports"]}</td></tr>'
            body += '</tbody></table>'
        body += '<details><summary>Meetdefinities en beperkingen</summary>' + ''.join('<p>' + esc(v) + '</p>' for v in [*report["definitions"].values(), *report["limitations"]]) + '</details>'
        body += '<h2>Rapporthistorie</h2><p>Eerdere beschikbare metingen blijven ongewijzigd bewaard.</p><ul>'
        for old in history[:20]:
            r = old["report"]
            body += f'<li><a href="/inzicht?tab=kwaliteit&amp;view=table&amp;report={esc(old["calculation_id"])}">{esc(r["as_of"])}</a> · {esc(r["definition_version"])} · {r["cohort_size"]} bronnen · {old["attempt_count"]} poging(en)</li>'
        body += '</ul>'
        return HTMLResponse(page(body + '</section>', title='Kwaliteit & werkproces — Inzicht — Metis'), headers={"Cache-Control": "no-store"})

    from src.settings.quality_workprocess_ui_v1 import install_workprocess_routes
    fresh_table = install_workprocess_routes(app, state, require, page, nav, tabs)
    app.state.insight_quality_table = lambda request: (
        quality(request) if request.query_params.get('report') or request.query_params.get('analysis') == 'review'
        else fresh_table(request))
