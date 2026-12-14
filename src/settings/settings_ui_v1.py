"""Settings pages and API access forms for the operations console."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_error import ConsoleError
from src.console_presentation_v1 import _esc, _nav, _page
from src.operations_console_v1 import OperationsConsole
from src.settings.api_access_v1 import (
    DEFAULT_SCOPES, VALID_SCOPES, ApiAccessConflict, ApiAccessError, ApiAccessStoreError,
)
from src.vorming.llm_provider_v1 import load_llm_provider_config
from src.vorming.passage_formation_policy_v1 import SEMANTIC_MODE, SEMANTIC_V2_MODE, SEMANTIC_V3_MODE


def _passage_formation_status_html(state: OperationsConsole) -> str:
    reader = getattr(state, "_passage_formation_mode_reader", None)
    mode = reader() if callable(reader) else ""
    if mode in {SEMANTIC_MODE, SEMANTIC_V2_MODE, SEMANTIC_V3_MODE}:
        label = "Semantisch met bronbewijs" if mode in {SEMANTIC_V2_MODE, SEMANTIC_V3_MODE} else "Semantisch"
        detail = (
            "Deze modus geldt voor de modelverwerking van bronpassages. "
            "Richtlijnen worden handmatig geannoteerd. Review blijft verplicht."
        )
    else:
        label = "Configuratiefout"
        detail = (
            "De passage-formation configuratie is ongeldig. Nieuwe verwerking wordt "
            "fail-closed geblokkeerd."
        )
    return (
        '<div class="banner formation-mode-status" role="status">'
        f'<strong>Actieve verwerkingsmodus: {_esc(label)}</strong>'
        f'<p class="field-help">{_esc(detail)}</p>'
        "</div>"
    )


def install_settings_routes(
    app: FastAPI, *, state: OperationsConsole, require: Callable[[Request], dict[str, Any]],
    access_store: Any | None, access_store_error: str,
) -> None:
    @app.get("/settings", response_class=HTMLResponse)
    def settings_home(request: Request) -> str:
        account = require(request)
        cards = """
          <h2>Inzicht</h2>
          <p class="field-help">Eén plek met vier tabbladen: wat er gebeurt, waar werk blijft liggen en wat de volgende stap is.</p>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/inzicht?tab=systeem" style="text-decoration:none;"><p class="doc-title">Systeem</p><p>Verzoeken, fouten, fasen en deploys, tot op de milliseconde.</p></a>
            <a class="doc-card" href="/inzicht?tab=kwaliteit" style="text-decoration:none;"><p class="doc-title">Kwaliteit &amp; werkproces</p><p>Bruikbaarheid van voorstellen, herstelwerk en open werk.</p></a>
            <a class="doc-card" href="/inzicht?tab=documenten" style="text-decoration:none;"><p class="doc-title">Documenten</p><p>Verwerking, blokkades en systeemfouten per document.</p></a>
            <a class="doc-card" href="/inzicht?tab=controles" style="text-decoration:none;"><p class="doc-title">Controles</p><p>Bekijk signalen uit de review.</p></a>
          </div>
          <div style="height:18px" aria-hidden="true"></div>
          <h2>Beheer</h2>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/accounts" style="text-decoration:none;">
              <p class="doc-title">Accounts</p>
              <p>Beheer interne gebruikers en rollen.</p>
            </a>
            <a class="doc-card" href="/settings/llm" style="text-decoration:none;"><p class="doc-title">Modelconfiguratie</p><p>Bekijk de ingestelde provider en het model.</p></a>
            <a class="doc-card" href="/settings/api-access" style="text-decoration:none;"><p class="doc-title">API-toegang</p><p>Beheer koppelingen en toegangsgegevens.</p></a>
            <a class="doc-card" href="/settings/chatgpt" style="text-decoration:none;"><p class="doc-title">ChatGPT-koppeling</p><p>Verbindingsstatus en toegang tot alleen-lezen onderzoek vanuit ChatGPT.</p></a>
          </div>
          <div style="height:18px" aria-hidden="true"></div>
          <h2>Uitleg</h2>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/over-console" style="text-decoration:none;">
              <p class="doc-title">Over Metis</p>
              <p>Lees hoe Metis werkt, welke begrippen het gebruikt en waar de grenzen liggen.</p>
            </a>
          </div>
        """
        return _page(
            f"""
            {_nav(account, "settings")}
            <section class="room">
              <h1>Instellingen</h1>
              <p class="lead">Inzicht in systeem en werk, beheer van accounts en techniek, en uitleg over Metis.</p>
              {cards}
            </section>
            """,
            title="Instellingen — Metis",
        )

    @app.get("/settings/api-access", response_class=HTMLResponse)
    def settings_api_access(request: Request) -> str:
        account = require(request)
        if access_store is None:
            reason = access_store_error or "API Access is nog niet geactiveerd voor deze omgeving."
            return _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings">← Terug naar Instellingen</a></p>
                  <p class="eyebrow">Instellingen · API Access</p>
                  <h1>API Access</h1>
                  <div class="banner warn">{_esc(reason)}</div>
                </section>
                """,
                title="API Access — Metis",
            )

        try:
            consumers = access_store.list_consumers()
        except ApiAccessStoreError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <p><a href="/settings">← Terug naar Instellingen</a></p>
                      <h1>API Access</h1>
                      <div class="banner err">De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """,
                    title="API Access — Metis",
                ),
                status_code=503,
            )

        def _scope_boxes(name: str, selected: list[str]) -> str:
            chosen = set(selected or [])
            return "".join(
                f'<label class="check"><input type="checkbox" name="{_esc(name)}" value="{_esc(scope)}"'
                + (" checked" if scope in chosen else "")
                + f'> {_esc(scope)}</label>'
                for scope in sorted(VALID_SCOPES)
            )

        def _scope_option(current: str, value: str, label: str) -> str:
            selected = " selected" if current == value else ""
            return f'<option value="{value}"{selected}>{_esc(label)}</option>'

        cards = ""
        for row in consumers:
            credentials = row.get("credentials") or []
            credential_rows = "".join(
                f"""
                <div class="meta">
                  <span><b>{_esc(item.get("credential_id"))}</b></span>
                  <span>{_esc(item.get("state"))}</span>
                  {
                    f'<form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/credentials/{_esc(item.get("credential_id"))}/revoke" style="display:inline"><button type="submit">Revoken</button></form>'
                    if "publisher" in account["roles"] and item.get("state") == "ACTIVE"
                    else ""
                  }
                </div>
                """
                for item in credentials
            ) or '<p class="muted">Geen credentials.</p>'

            publisher_controls = ""
            if "publisher" in account["roles"]:
                tenant_docs = "\n".join(row.get("tenant_document_ids") or [])
                app_docs = "\n".join(row.get("application_document_ids") or [])
                tenant_state_button = (
                    "SUSPEND"
                    if row.get("tenant_state") == "ACTIVE"
                    else "ACTIVATE"
                )
                app_state = str(row.get("application_state") or "")
                application_buttons = ""
                if app_state != "RETIRED":
                    app_toggle = "SUSPEND" if app_state == "ACTIVE" else "ACTIVATE"
                    application_buttons = f"""
                      <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/state">
                        <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                        <input type="hidden" name="target_state" value="{app_toggle}">
                        <button type="submit">{"Pauzeren" if app_toggle == "SUSPEND" else "Heractiveren"}</button>
                      </form>
                      <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/state">
                        <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                        <input type="hidden" name="target_state" value="RETIRE">
                        <button type="submit">Definitief retireren</button>
                      </form>
                    """

                publisher_controls = f"""
                  <details>
                    <summary>Klanttoegang wijzigen</summary>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/policy" class="stack">
                      <input type="hidden" name="expected_version" value="{int(row.get("tenant_policy_version") or 0)}">
                      <label>Content scope</label>
                      <select name="content_scope">
                        {_scope_option(str(row.get("tenant_content_scope")), "ALL_PUBLISHED", "Alle gepubliceerde kennis")}
                        {_scope_option(str(row.get("tenant_content_scope")), "RESOURCE_SET", "Specifieke documenten")}
                      </select>
                      <label>Document-id's</label>
                      <textarea name="document_ids">{_esc(tenant_docs)}</textarea>
                      <fieldset><legend>Capabilities</legend>{_scope_boxes("scopes", row.get("tenant_scopes") or [])}</fieldset>
                      <label>Requests per minuut</label>
                      <input type="number" name="requests_per_minute" min="1" value="{int(row.get("tenant_requests_per_minute") or 1)}" required>
                      <label>Max top_k</label>
                      <input type="number" name="max_top_k" min="1" value="{int(row.get("tenant_max_top_k") or 1)}" required>
                      <button type="submit">Klanttoegang opslaan</button>
                    </form>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/state">
                      <input type="hidden" name="expected_version" value="{int(row.get("tenant_policy_version") or 0)}">
                      <input type="hidden" name="target_state" value="{tenant_state_button}">
                      <button type="submit">{"Klant pauzeren" if tenant_state_button == "SUSPEND" else "Klant heractiveren"}</button>
                    </form>
                  </details>

                  <details>
                    <summary>Applicatietoegang wijzigen</summary>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/grant" class="stack">
                      <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                      <label>Content scope</label>
                      <select name="content_scope">
                        {_scope_option(str(row.get("application_content_scope")), "ALL_PUBLISHED", "Volledige klanttoegang")}
                        {_scope_option(str(row.get("application_content_scope")), "RESOURCE_SET", "Specifieke documenten")}
                      </select>
                      <label>Document-id's</label>
                      <textarea name="document_ids">{_esc(app_docs)}</textarea>
                      <fieldset><legend>Capabilities</legend>{_scope_boxes("scopes", row.get("application_scopes") or [])}</fieldset>
                      <label>Requests per minuut</label>
                      <input type="number" name="requests_per_minute" min="1" value="{int(row.get("application_requests_per_minute") or 1)}" required>
                      <label>Max top_k</label>
                      <input type="number" name="max_top_k" min="1" value="{int(row.get("application_max_top_k") or 1)}" required>
                      <button type="submit">Applicatietoegang opslaan</button>
                    </form>
                    <div class="actions">{application_buttons}</div>
                  </details>

                  <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/credentials">
                    <button type="submit"{" disabled" if app_state != "ACTIVE" or row.get("tenant_state") != "ACTIVE" else ""}>Nieuwe credential genereren</button>
                  </form>
                """

            cards += f"""
              <article class="doc-card">
                <p class="doc-title">{_esc(row.get("tenant_name"))} · {_esc(row.get("application_name"))}</p>
                <p class="meta">
                  <span>omgeving <b>{_esc(row.get("environment"))}</b></span>
                  <span>tenant <b>{_esc(row.get("tenant_state"))}</b> · v{int(row.get("tenant_policy_version") or 0)}</span>
                  <span>app <b>{_esc(row.get("application_state"))}</b> · v{int(row.get("application_policy_version") or 0)}</span>
                  <span>actieve credentials <b>{int(row.get("active_credentials") or 0)}</b></span>
                </p>
                {publisher_controls}
                <h4>Credentials</h4>
                {credential_rows}
              </article>
            """
        cards = cards or '<p class="muted">Nog geen API-consumers.</p>'

        form = ""
        if "publisher" in account["roles"]:
            scope_boxes = _scope_boxes("application_scopes", sorted(DEFAULT_SCOPES))
            tenant_scope_boxes = _scope_boxes("tenant_scopes", sorted(DEFAULT_SCOPES))
            form = f"""
              <form method="post" action="/settings/api-access/provision" class="stack">
                <div class="sections">
                  <div class="section">
                    <h3>Klant en maximale toegang</h3>
                    <label>Klantnaam</label>
                    <input name="tenant_name" required>
                    <label>Content scope</label>
                    <select name="tenant_content_scope">
                      <option value="ALL_PUBLISHED">Alle gepubliceerde kennis</option>
                      <option value="RESOURCE_SET">Specifieke documenten</option>
                    </select>
                    <label>Document-id's (één per regel, alleen bij specifieke documenten)</label>
                    <textarea name="tenant_document_ids"></textarea>
                    <fieldset><legend>Maximale API-capabilities</legend>{tenant_scope_boxes}</fieldset>
                    <label>Requests per minuut</label>
                    <input type="number" name="tenant_requests_per_minute" value="600" min="1" required>
                    <label>Max top_k</label>
                    <input type="number" name="tenant_max_top_k" value="20" min="1" required>
                  </div>
                  <div class="section">
                    <h3>Consumer-applicatie</h3>
                    <label>Naam</label>
                    <input name="application_name" required>
                    <label>Omgeving</label>
                    <input name="environment" value="PRODUCTION" required>
                    <label>Content scope</label>
                    <select name="application_content_scope">
                      <option value="ALL_PUBLISHED">Binnen de volledige klanttoegang</option>
                      <option value="RESOURCE_SET">Specifieke documenten</option>
                    </select>
                    <label>Document-id's (één per regel)</label>
                    <textarea name="application_document_ids"></textarea>
                    <fieldset><legend>API-capabilities</legend>{scope_boxes}</fieldset>
                    <label>Requests per minuut</label>
                    <input type="number" name="application_requests_per_minute" value="600" min="1" required>
                    <label>Max top_k</label>
                    <input type="number" name="application_max_top_k" value="20" min="1" required>
                    <button class="btn-primary" type="submit">Consumer aanmaken en key genereren</button>
                  </div>
                </div>
              </form>
            """

        return _page(
            f"""
            {_nav(account, "settings")}
            <section class="room">
              <p><a href="/settings">← Terug naar Instellingen</a></p>
              <p class="eyebrow">Instellingen · API Access</p>
              <h1>API Access</h1>
              <p class="lead">Een credential identificeert een consumer-applicatie; tenant- en applicatiebeleid bepalen de effectieve toegang.</p>
              {form}
              <div class="doc-list">{cards}</div>
            </section>
            """,
            title="API Access — Metis",
        )

    @app.post("/settings/api-access/provision", response_class=HTMLResponse)
    def settings_api_access_provision(
        request: Request,
        tenant_name: str = Form(...),
        tenant_content_scope: str = Form(...),
        tenant_document_ids: str = Form(""),
        tenant_scopes: list[str] = Form(default=[]),
        tenant_requests_per_minute: int = Form(...),
        tenant_max_top_k: int = Form(...),
        application_name: str = Form(...),
        environment: str = Form(...),
        application_content_scope: str = Form(...),
        application_document_ids: str = Form(""),
        application_scopes: list[str] = Form(default=[]),
        application_requests_per_minute: int = Form(...),
        application_max_top_k: int = Form(...),
    ) -> HTMLResponse:
        account = require(request)
        if "publisher" not in account["roles"]:
            raise ConsoleError("publisher_role_required")
        if access_store is None:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">API Access is in deze omgeving niet beschikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """
                ),
                status_code=503,
            )

        parse_ids = lambda raw: [part.strip() for line in raw.splitlines() for part in line.split(",") if part.strip()]
        try:
            result = access_store.provision_consumer(
                actor_id=str(account["account_id"]),
                tenant_name=tenant_name,
                tenant_content_scope=tenant_content_scope,
                tenant_document_ids=parse_ids(tenant_document_ids),
                tenant_scopes=tenant_scopes,
                tenant_requests_per_minute=tenant_requests_per_minute,
                tenant_max_top_k=tenant_max_top_k,
                application_name=application_name,
                environment=environment,
                application_content_scope=application_content_scope,
                application_document_ids=parse_ids(application_document_ids),
                application_scopes=application_scopes,
                application_requests_per_minute=application_requests_per_minute,
                application_max_top_k=application_max_top_k,
            )
        except ApiAccessError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">De toegang kon niet worden aangemaakt. Controleer de ingevulde grenzen en probeer opnieuw.</div>
                      <p><a href="/settings/api-access">Terug</a></p>
                    </section>
                    """
                ),
                status_code=400,
            )
        except ApiAccessStoreError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """
                ),
                status_code=503,
            )

        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <p class="eyebrow">Credential uitgegeven</p>
                  <h1>Bewaar deze API-key nu</h1>
                  <div class="banner warn">Deze plaintext key wordt na deze pagina niet opnieuw getoond.</div>
                  <article class="doc-card">
                    <p>Tenant <b>{_esc(result.tenant_id)}</b></p>
                    <p>Applicatie <b>{_esc(result.application_id)}</b></p>
                    <p>Credential <b>{_esc(result.credential_id)}</b></p>
                    <label>API-key</label>
                    <input value="{_esc(result.credential)}" readonly>
                  </article>
                </section>
                """,
                title="API-key uitgegeven — Metis",
            ),
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    def _api_access_parse_ids(raw: str) -> list[str]:
        return [
            part.strip()
            for line in str(raw or "").splitlines()
            for part in line.split(",")
            if part.strip()
        ]

    def _api_access_publisher(request: Request) -> dict[str, Any]:
        account = require(request)
        if "publisher" not in account["roles"]:
            raise ConsoleError("publisher_role_required")
        return account

    def _api_access_error_response(
        account: dict[str, Any],
        message: str,
        *,
        status_code: int,
    ) -> HTMLResponse:
        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <h1>API Access</h1>
                  <div class="banner err">{_esc(message)}</div>
                </section>
                """,
                title="API Access — Metis",
            ),
            status_code=status_code,
        )

    @app.post("/settings/api-access/tenants/{tenant_id}/policy")
    def settings_api_access_tenant_policy(
        tenant_id: str,
        request: Request,
        expected_version: int = Form(...),
        content_scope: str = Form(...),
        document_ids: str = Form(""),
        scopes: list[str] = Form(default=[]),
        requests_per_minute: int = Form(...),
        max_top_k: int = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.set_tenant_entitlement(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                expected_version=expected_version,
                content_scope=content_scope,
                document_ids=_api_access_parse_ids(document_ids),
                scopes=scopes,
                requests_per_minute=requests_per_minute,
                max_top_k=max_top_k,
            )
        except ApiAccessConflict:
            return _api_access_error_response(
                account,
                "De klanttoegang is intussen gewijzigd. Herlaad de pagina en probeer opnieuw.",
                status_code=409,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "De klanttoegang kan niet zo worden gewijzigd. Bestaande applicatiegrants moeten binnen de nieuwe grens blijven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/grant")
    def settings_api_access_application_grant(
        tenant_id: str,
        application_id: str,
        request: Request,
        expected_version: int = Form(...),
        content_scope: str = Form(...),
        document_ids: str = Form(""),
        scopes: list[str] = Form(default=[]),
        requests_per_minute: int = Form(...),
        max_top_k: int = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.set_application_grant(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                expected_version=expected_version,
                content_scope=content_scope,
                document_ids=_api_access_parse_ids(document_ids),
                scopes=scopes,
                requests_per_minute=requests_per_minute,
                max_top_k=max_top_k,
            )
        except ApiAccessConflict:
            return _api_access_error_response(
                account,
                "De applicatietoegang is intussen gewijzigd. Herlaad de pagina en probeer opnieuw.",
                status_code=409,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "De applicatietoegang moet volledig binnen de klanttoegang blijven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/state")
    def settings_api_access_tenant_state(
        tenant_id: str,
        request: Request,
        expected_version: int = Form(...),
        target_state: str = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        target = {"SUSPEND": "SUSPENDED", "ACTIVATE": "ACTIVE"}.get(str(target_state).upper())
        if target is None:
            return _api_access_error_response(account, "Ongeldige tenanttransitie.", status_code=400)
        try:
            access_store.set_tenant_state(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                expected_version=expected_version,
                target_state=target,
            )
        except ApiAccessConflict:
            return _api_access_error_response(account, "De tenant is intussen gewijzigd. Herlaad de pagina.", status_code=409)
        except ApiAccessError:
            return _api_access_error_response(account, "Deze tenanttransitie is niet toegestaan.", status_code=400)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/state")
    def settings_api_access_application_state(
        tenant_id: str,
        application_id: str,
        request: Request,
        expected_version: int = Form(...),
        target_state: str = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        target = {
            "SUSPEND": "SUSPENDED",
            "ACTIVATE": "ACTIVE",
            "RETIRE": "RETIRED",
        }.get(str(target_state).upper())
        if target is None:
            return _api_access_error_response(account, "Ongeldige applicatietransitie.", status_code=400)
        try:
            access_store.set_application_state(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                expected_version=expected_version,
                target_state=target,
            )
        except ApiAccessConflict:
            return _api_access_error_response(account, "De applicatie is intussen gewijzigd. Herlaad de pagina.", status_code=409)
        except ApiAccessError:
            return _api_access_error_response(account, "Deze applicatietransitie is niet toegestaan.", status_code=400)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/credentials")
    def settings_api_access_issue_credential(
        tenant_id: str,
        application_id: str,
        request: Request,
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            result = access_store.issue_credential(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "Een nieuwe credential kan alleen voor een actieve tenant en actieve applicatie worden uitgegeven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <p class="eyebrow">Credential uitgegeven</p>
                  <h1>Bewaar deze API-key nu</h1>
                  <div class="banner warn">Deze plaintext key wordt na deze pagina niet opnieuw getoond.</div>
                  <article class="doc-card">
                    <p>Tenant <b>{_esc(result.tenant_id)}</b></p>
                    <p>Applicatie <b>{_esc(result.application_id)}</b></p>
                    <p>Credential <b>{_esc(result.credential_id)}</b></p>
                    <label>API-key</label>
                    <input value="{_esc(result.credential)}" readonly>
                  </article>
                </section>
                """,
                title="API-key uitgegeven — Metis",
            ),
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/credentials/{credential_id}/revoke")
    def settings_api_access_revoke_credential(
        tenant_id: str,
        application_id: str,
        credential_id: str,
        request: Request,
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.revoke_credential(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                credential_id=credential_id,
            )
        except ApiAccessError:
            return _api_access_error_response(account, "Credential niet gevonden binnen deze tenant/applicatie.", status_code=404)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.get("/settings/llm", response_class=HTMLResponse)
    def settings_llm(request: Request) -> str:
        account = require(request)
        provider = load_llm_provider_config()
        key_status = "Geconfigureerd" if provider.api_key else "Niet geconfigureerd"
        model = provider.model or "Niet geconfigureerd"
        return _page(
            f"""
            {_nav(account, "llm-settings")}
            <section class="room">
              <p><a href="/settings">← Terug naar Instellingen</a></p>
              <p class="eyebrow">Instellingen · LLM</p>
              <h1>LLM-instellingen</h1>
              {_passage_formation_status_html(state)}
              <p class="lead">Metis gebruikt één gedeelde deploymentconfiguratie voor alle toegestane LLM-capabilities.</p>
              <div class="doc-list">
                <article class="doc-card">
                  <p class="doc-title">Model</p>
                  <p><b>{_esc(model)}</b></p>
                </article>
                <article class="doc-card">
                  <p class="doc-title">API-key</p>
                  <p><b>{key_status}</b></p>
                  <p class="muted">De sleutel wordt nooit in de console getoond.</p>
                </article>
              </div>
              <div class="banner warn">Wijzigingen aan providercredential of model worden buiten de console als deploymentconfiguratie beheerd.</div>
            </section>
            """,
            title="LLM-instellingen — Metis",
        )
