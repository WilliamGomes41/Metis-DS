"""Document evidence presentation using the existing export owners."""
from html import escape
from urllib.parse import urlencode


def _attempt_evidence_html(envelope: dict, document: str, *, attempt: str | None,
                           origin_request: str | None) -> tuple[str, dict[str, str]]:
    from src.vorming.processing_trace_v1 import MAX_ATTEMPTS, attempt_id, select_processing_attempt, timestamp

    selection = select_processing_attempt(envelope, attempt=attempt, origin_request=origin_request)
    selected = selection.get("attempt") or {}
    selected_id = selected.get("attempt_id")
    options = []
    for row in reversed((envelope.get("processing_attempts") or [])[-MAX_ATTEMPTS:]):
        value = attempt_id(row.get("attempt_id")) if isinstance(row, dict) else None
        if value is None:
            continue
        started = timestamp(row.get("started_at")) or "Tijd niet vastgelegd"
        selected_attr = " selected" if value == selected_id else ""
        options.append(f'<option value="{value}"{selected_attr}>{escape(started)} · {value[-8:]}</option>')
    hidden = f'<input type="hidden" name="document" value="{escape(document, quote=True)}">'
    controls = ""
    if options:
        placeholder = '<option value="" disabled selected>Kies een poging</option>' if not selected_id else ""
        controls = f'''<form method="get" action="/tree#bewijs">{hidden}
          <label>Verwerkingspoging <select name="attempt" required>{placeholder}{"".join(options)}</select></label>
          <button type="submit" class="btn-secondary">Bekijk poging</button></form>
          <details><summary>Zoeken op verzoek-ID</summary>
            <form method="get" action="/tree#bewijs">{hidden}
              <label>Oorspronkelijk verzoek-ID <input name="origin_request" type="text" required
                minlength="32" maxlength="32" pattern="[0-9a-f]{{32}}"></label>
              <button type="submit" class="btn-secondary">Zoek poging</button></form>
          </details>'''
    if selected:
        rows = (
            ("Poging-ID", selected_id),
            ("Oorspronkelijk verzoek-ID", selected.get("origin_request_id")),
            ("Verwachte bronrevisie (SHA-256)", selected.get("expected_revision_sha256")),
            ("Gereserveerd contract (SHA-256)", selected.get("reserved_contract_sha256")),
            ("Gebruikt contract (SHA-256)", selected.get("executed_contract_sha256")),
        )
        details = "".join(
            f'<dt>{escape(label)}</dt><dd>{f"<code>{escape(value)}</code>" if value else "Niet vastgelegd"}</dd>'
            for label, value in rows)
        contract = selected.get("executed_contract_version")
        version = (f'<details><summary>Volledige versie van het gebruikte contract</summary>'
                   f'<p><code>{escape(contract)}</code></p></details>' if contract else "")
        evidence = f'<dl>{details}</dl>{version}'
    else:
        reason = {
            "empty": "Er is geen verwerkingspoging vastgelegd.",
            "invalid_selector": "Kies een poging of vul één geldig oorspronkelijk verzoek-ID in.",
            "ambiguous": "Meer dan één poging komt overeen. Kies de poging uit de lijst.",
            "history_truncated": "De beschikbare poginghistorie is begrensd. Deze selectie kan niet worden vastgesteld.",
            "not_found": "Voor dit document is geen poging gevonden met deze selectie.",
        }[selection["status"]]
        evidence = f'<p role="status">{escape(reason)}</p>'
    params = {"document": document}
    if selected_id:
        params["attempt"] = selected_id
    elif attempt is not None or origin_request is not None:
        # Do not place unvalidated selector input in page links.
        from src.section_incident_v1 import identifier
        if attempt_id(attempt):
            params["attempt"] = attempt
        if identifier(origin_request):
            params["origin_request"] = origin_request
    return f'<div><h4>Bewijs per verwerkingspoging</h4>{controls}{evidence}</div>', params


def document_evidence_panel(app, state, account, envelope, *, attempt=None, origin_request=None):
    """Render evidence for a snapshot already authorized by the processing owner."""
    from src.settings.view_check import panel as view_check_panel
    from src.vorming.source_selection_ui_v1 import _source_pages_html

    document = envelope["snapshot_id"]
    query = escape(urlencode({"document": document}), quote=True)
    attempt_html, params = _attempt_evidence_html(
        envelope, document, attempt=attempt, origin_request=origin_request,
    )
    # Reuse the blocker and page evidence from the existing processing history.
    attempts = envelope.get("processing_attempts") or []
    latest = attempts[-1] if attempts else {}
    diagnostic = latest.get("diagnostic") or {}
    # The blocker message points here for the pages without usable source text.
    unverified = [str(page) for page in diagnostic.get("unverified_pages") or [] if type(page) is int]
    pages = (f'<p>Pagina’s zonder verwerkbare brontekst: {escape(", ".join(unverified))}</p>'
             if unverified else "")
    pages += _source_pages_html(envelope, diagnostic, document)
    attempt_query = escape(urlencode(params), quote=True)
    blockage_query = escape(urlencode({key: value for key, value in params.items() if key != "origin_request"}), quote=True)
    exports = [
        f'<a href="/inzicht/document/verwerkingsspoor?{attempt_query}">Verwerkingsspoor (JSON)</a>',
        f'<a href="/inzicht/document/blokkade?{blockage_query}">Blokkaderapport</a>',
    ]
    reviewer = "reviewer" in account["roles"] and account["account_id"] in envelope.get("named_reviewers", [])
    checks = ""
    findings = ""
    source_work = ""
    if reviewer:
        from src.vorming.processing_diagnostics_v1 import processing_diagnostic_rows

        source_path = '/source-selection' if envelope['class'] == 'beslisboom' else '/review'
        source_work = f'<p><a href="{source_path}?{query}&amp;task=disposition">Bekijk bronafhandeling</a></p>'
        rows = processing_diagnostic_rows(
            obj for obj in state._read_current_objects(document) if obj.get("object_id")
        )
        if rows:
            passages = []
            for row in rows:
                owner = "/review?" + urlencode({"document": document, "object": row["object_id"], "task": "inventory"})
                passages.append(f'<li><a href="{escape(owner, quote=True)}">{escape(row["candidate_text"] or "Passage bekijken")}</a></li>')
            findings = '<details><summary>Passages met controlepunten</summary><ul>' + "".join(passages) + '</ul></details>'
        exports.extend((
            f'<a href="/inzicht/document/passages?{query}&amp;format=csv">Bronpassages (CSV)</a> · '
            f'<a href="/inzicht/document/passages?{query}&amp;format=json">Bronpassages (JSON)</a>',
            f'<a href="/inzicht/document/diagnostiek?{query}">Diagnostiek (JSON)</a>',
            f'<a href="/inzicht/document/detaildiagnostiek?{query}">Detaildiagnostiek (JSON)</a>',
            f'<a href="/inzicht/document/verwerkingsbewijs?{query}">Verwerkingsbewijs (CSV-pakket)</a>',
        ))
        checked_attempt = attempt or (params.get("attempt", "") if origin_request else "")
        checks = view_check_panel(app, state, account, document, checked_attempt)
    links = "".join(f"<li>{link}</li>" for link in exports)
    reasons = dict.fromkeys(filter(None, (
        latest.get("error_code") or envelope.get("processing_blocker"),
        latest.get("validation_code") or diagnostic.get("reason_code"),
    )))
    details = ""
    if reasons:
        codes = ", ".join(f"<code>{escape(reason)}</code>" for reason in reasons)
        details = f'<p>Vastgelegde verwerkingsredenen {codes}</p>'
    recovery = ""
    if envelope["class"] == "beslisboom" and reasons:
        recovery = f'<p><a href="/source-selection?{query}#processing-recovery">Open verwerking in Vorming</a></p>'
    return ('<section id="bewijs" class="document-evidence"><h3>Bewijs en downloads</h3>'
            f'<ul>{links}</ul>{attempt_html}{details}{recovery}{source_work}{findings}{pages}</section>{checks}')
