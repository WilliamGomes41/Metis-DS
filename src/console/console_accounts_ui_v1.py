"""Local sign-in, sign-out and account administration for the console."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_entra_v1 import EntraIdentity
from src.console_error import ConsoleError
from src.console_presentation_v1 import COOKIE, _esc, _nav, _page
from src.operations_console_v1 import OperationsConsole
from src.product_security_v1 import SlidingWindowRateLimiter


def _beeldmerk() -> str:
    return (
        '<img class="beeldmerk" src="/brand/venvn-beeldmerk.png" '
        'width="94" height="32" alt="v&amp;vn">'
    )


def _metis_wordmark() -> str:
    return (
        '<img class="metis-wordmark" src="/brand/metis-wordmark.jpg" '
        'width="1000" height="363" alt="Metis — V&amp;VN Data Services">'
    )


def login_brand() -> str:
    return f"""
    <div class="login-brand">
      <a class="login-wordmark" href="/login" aria-label="Metis — V&amp;VN Data Services">
        {_metis_wordmark()}
      </a>
      <div class="venvn-endorsement">
        <span>Een dienst van</span>
        {_beeldmerk()}
      </div>
    </div>
    """


def render_login(entra: EntraIdentity | None) -> str:
    if entra is not None:
        return _page(f"""
                <section class="room login-card">{login_brand()}
                <h1>Aanmelden bij Metis</h1>
                <p class="lead">Lever documenten in, review of publiceer.</p>
                <p>Gebruik je werkaccount. Je organisatie bepaalt of je toegang hebt.</p>
                <a class="btn-primary" href="/auth/microsoft">Inloggen met Microsoft</a>
                <p>Je hebt geen apart Metis-wachtwoord nodig. Geen toegang? Neem contact op met je Metis-beheerder.</p>
                </section>""", light=True)
    return _page(
        f"""
            <section class="room login-card">
              {login_brand()}
              <h1>Aanmelden</h1>
              <p class="lead">Interne account. Geen open registratie.</p>
              <form method="post" action="/login">
                <label for="gebruikersnaam">Gebruikersnaam</label>
                <input id="gebruikersnaam" name="username" autocomplete="username" required>
                <label for="wachtwoord">Wachtwoord</label>
                <input id="wachtwoord" type="password" name="password" autocomplete="current-password" required>
                <button class="btn-primary" type="submit">Aanmelden</button>
              </form>
            </section>
            """, light=True
    )


def install_session_routes(app: FastAPI, state: OperationsConsole, entra: EntraIdentity | None) -> None:
    login_limiter = SlidingWindowRateLimiter()
    login_attempts_per_minute = 10

    @app.get("/login", response_class=HTMLResponse)
    def login_form() -> str:
        return render_login(entra)

    @app.post("/login")
    def login(username: str = Form(...), password: str = Form(...)):
        if entra is not None:
            raise ConsoleError("entra_local_auth_disabled")
        login_key = str(username or "").strip()
        allowed, retry_after = login_limiter.allow(login_key, login_attempts_per_minute)
        if not allowed:
            body = _page(
                """
                <section class="room login-card">
                  <h1>Aanmelden tijdelijk begrensd</h1>
                  <div class="banner err">Te veel aanmeldpogingen. Probeer het later opnieuw.</div>
                  <p><a href="/login">Terug naar aanmelden</a></p>
                </section>
                """
            )
            return HTMLResponse(
                body,
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        session = state.authenticate(username, password)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, session["token"], httponly=True, samesite="lax", secure=True)
        return response

    @app.post("/logout")
    def logout(request: Request) -> RedirectResponse:
        state.logout(request.cookies.get(COOKIE))
        destination = "/login"
        if entra is not None:
            destination = entra.config.authority + "/oauth2/v2.0/logout?" + urlencode({"post_logout_redirect_uri": entra.config.origin + "/login"})
        response = RedirectResponse(destination, status_code=303)
        response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=True)
        return response


def install_account_routes(
    app: FastAPI, state: OperationsConsole, entra: EntraIdentity | None,
    *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.get("/accounts", response_class=HTMLResponse)
    def accounts_get(request: Request) -> str:
        account = require(request)
        rows = []
        access_rows = entra.access_rows() if entra is not None else {}
        for public in sorted(state.list_accounts(), key=lambda item: item["username"]):
            role_boxes = "".join(
                f'<label class="choice"><input type="checkbox" name="roles" value="{name}"'
                f'{" checked" if name in public["roles"] else ""}> {name}</label>'
                for name in ("researcher", "reviewer", "publisher")
            )
            role_form = ""
            if "publisher" in account["roles"] and entra is None:
                role_form = f"""
                  <form method="post" action="/accounts/roles">
                    <input type="hidden" name="account_id" value="{_esc(public["account_id"])}">
                    <fieldset class="account-roles">
                      <legend>Rollen</legend>
                      <div class="choice-row">{role_boxes}</div>
                    </fieldset>
                    <button class="btn-secondary" type="submit">Rollen wijzigen</button>
                  </form>
                """
            if entra is not None:
                blocked = access_rows.get(public["account_id"], True)
                role_form = '<p>' + ('Geblokkeerd in Metis' if blocked else 'Microsoft-aanmelding vereist') + '</p>'
                if "publisher" in account["roles"] and public["account_id"] != account["account_id"]:
                    role_form += f"""<form method="post" action="/accounts/access">
                    <input type="hidden" name="account_id" value="{_esc(public['account_id'])}">
                    <input type="hidden" name="blocked" value="{'false' if blocked else 'true'}">
                    <button class="btn-secondary" type="submit">{'Blokkering opheffen' if blocked else 'Toegang direct blokkeren'}</button></form>"""
            if public.get("retirement"):
                role_form = '<p><b>Historisch account — aanmelden uitgeschakeld</b></p><p>Behouden voor eerdere beoordelingen en auditgegevens. Niet beschikbaar voor nieuwe reviewertoewijzingen.</p>'
            rows.append(
                f"""
                <article class="doc-card">
                  <p class="doc-title">{_esc(public["display_name"])}</p>
                  <p class="meta">
                    <span>{"Microsoft-werkaccount" if entra is not None else "gebruikersnaam " + _esc(public["username"])}</span>
                    <span>rollen <b>{", ".join(_esc(r) for r in public["roles"])}</b></span>
                  </p>
                  {role_form}
                </article>
                """
            )
        form = ""
        if "publisher" in account["roles"] and entra is None:
            form = """
              <form method="post" action="/accounts" class="account-new">
                <div class="sections">
                  <div class="section">
                    <h3>Nieuwe gebruiker</h3>
                    <label for="username">Gebruikersnaam</label>
                    <input id="username" name="username" required>
                    <label for="display_name">Weergavenaam</label>
                    <input id="display_name" name="display_name" required>
                    <label for="password">Wachtwoord</label>
                    <input id="password" type="password" name="password" required>
                    <label for="roles">Rol</label>
                    <select id="roles" name="roles">
                      <option value="researcher">researcher</option>
                      <option value="reviewer">reviewer</option>
                      <option value="publisher">publisher</option>
                    </select>
                    <button class="btn-primary" type="submit">Gebruiker aanmaken</button>
                  </div>
                </div>
              </form>
            """
        account_lead = (
            "Toegang en rollen worden toegekend in Microsoft Entra. Gebruikers verschijnen hier na hun eerste aanmelding. "
            "Een blokkering in Metis beëindigt hun toegang direct; opheffen geeft alleen toegang als Microsoft die nog toestaat. "
            "Rollen hieronder zijn laatst gecontroleerd bij aanmelding; Microsoft-toegang wordt na maximaal vijf minuten opnieuw gecontroleerd."
            if entra is not None else "Interne gebruikers. Alleen een publisher maakt accounts en wijzigt rollen."
        )
        return _page(
            f"""
            {_nav(account, "accounts")}
            <section class="room">
              <h1>Accounts</h1>
              <p class="lead">{account_lead}</p>
              {form}
              <div class="doc-list">{"".join(rows) or '<p class="muted">Nog geen accounts.</p>'}</div>
            </section>
            """
        )

    @app.post("/accounts", response_class=HTMLResponse)
    def accounts_post(
        request: Request,
        username: str = Form(...),
        display_name: str = Form(...),
        password: str = Form(...),
        roles: str = Form(...),
    ) -> HTMLResponse:
        account = require(request)
        state.create_managed_account(
            actor_id=account["account_id"],
            username=username,
            display_name=display_name,
            password=password,
            roles=[item.strip() for item in roles.split(",") if item.strip()],
        )
        return RedirectResponse("/accounts", status_code=303)

    @app.post("/accounts/roles")
    def accounts_roles_post(
        request: Request,
        account_id: str = Form(...),
        roles: list[str] = Form(default=[]),
    ) -> RedirectResponse:
        account = require(request)
        chosen: list[str] = []
        if isinstance(roles, str):
            chosen = [roles]
        elif roles:
            chosen = list(roles)
        if not chosen:
            raise ConsoleError("unknown_role")
        state.assign_roles(
            actor_id=account["account_id"],
            account_id=account_id,
            roles=chosen,
        )
        return RedirectResponse("/accounts", status_code=303)
