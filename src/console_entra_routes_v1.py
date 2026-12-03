"""HTTP handshake and emergency deny control for the console Entra boundary."""
import os
from urllib.parse import urlencode, urlsplit

from fastapi import Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from src.console_entra_v1 import FLOW_COOKIE, SESSION_SECONDS, MicrosoftLogin
from src.operations_console_v1 import ConsoleError
from src.product_security_v1 import SlidingWindowRateLimiter
from src.request_diagnostics_v1 import note_handled_error, note_handled_exception


SESSION_COOKIE = "console_session"
# Secret-bearing dotfile names no Metis route serves; answered before any session
# or Entra work so scanners cannot start authentication flows through them.
_DENIED_SEGMENTS = (".env", ".git", ".aws", ".kube", ".ssh", ".svn", ".docker", ".npmrc")


# Every flow start writes a handshake record to the identity store. One ceiling
# for all clients: forwarded client addresses are not trusted at this boundary.
# The limiter is per worker; the supported topology is at most two workers.
DEFAULT_FLOW_STARTS_PER_MINUTE = 120


def flow_starts_per_minute(environ=os.environ):
    try:
        value = int(environ.get("METIS_AUTH_FLOW_STARTS_PER_MINUTE", DEFAULT_FLOW_STARTS_PER_MINUTE))
    except ValueError:
        return DEFAULT_FLOW_STARTS_PER_MINUTE
    return value if value >= 1 else DEFAULT_FLOW_STARTS_PER_MINUTE


def _denied_path(path):
    # The ASGI path is already percent-decoded; ".." is not resolved, so every
    # segment counts (/app/.env, /x/../.ENV, /.env.local).
    return any(segment.lower().startswith(_DENIED_SEGMENTS) for segment in path.split("/"))


def identity_unavailable_response(render_page):
    """Deny access during an identity outage without discarding the session."""
    return HTMLResponse(render_page(
        '<section class="room login-card"><h1>Metis is tijdelijk niet beschikbaar</h1>'
        '<p>Je toegang kan nu niet worden gecontroleerd. Probeer het over enkele ogenblikken opnieuw.</p>'
        '<p><a href="/">Opnieuw proberen</a></p></section>'
    ), status_code=503, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def install_entra_routes(app, console, identity, *, render_page):
    provider = MicrosoftLogin(identity.config)
    app.state.microsoft_login = provider
    flow_limiter = SlidingWindowRateLimiter()
    flow_limit = flow_starts_per_minute()

    def failure(status=403):
        if status == 503:
            return identity_unavailable_response(render_page)
        response = HTMLResponse(render_page(
            '<section class="room login-card"><h1>Aanmelden niet gelukt</h1>'
            '<p>Controleer of je werkaccount toegang heeft tot Metis. Neem anders contact op met je Metis-beheerder.</p>'
            '<p>Bij een tijdelijke storing kun je het opnieuw proberen.</p>'
            '<a href="/login">Terug naar aanmelden</a></section>'
        ), status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        response.delete_cookie(FLOW_COOKIE, secure=True, httponly=True, samesite="lax")
        response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
        return response

    @app.middleware("http")
    async def renew_on_navigation(request: Request, call_next):
        if _denied_path(request.url.path):
            note_handled_error("route_denied")
            return HTMLResponse("Not Found", status_code=404, headers={"Cache-Control": "no-store"})
        public = request.url.path in {"/", "/login", "/wat-is-nieuw", "/health", "/auth/microsoft", "/auth/microsoft/callback", "/session/status", "/mcp", "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"} or request.url.path.startswith("/brand/")
        passive_read = request.url.path in {"/source-selection/progress", "/annotations/source-status", "/mijn-werk/status"}
        if request.method == "GET" and not public and not passive_read:
            from starlette.concurrency import run_in_threadpool
            try:
                await run_in_threadpool(identity.renew_session, request.cookies.get(SESSION_COOKIE))
            except ConsoleError as exc:
                note_handled_error(exc.code)
                if exc.code == "workflow_identity_unavailable":
                    return failure(503)
                return RedirectResponse("/auth/microsoft?" + urlencode({"next": request.url.path + ("?" + request.url.query if request.url.query else "")}), status_code=303)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/session/status")
    def session_status(request: Request):
        try:
            status = identity.session_status(request.cookies.get(SESSION_COOKIE))
            return JSONResponse(status, headers={"Cache-Control": "no-store"})
        except ConsoleError as exc:
            note_handled_error(exc.code)
            if exc.code == "workflow_identity_unavailable":
                return JSONResponse({"error": "temporarily_unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
            return JSONResponse({"error": "not_authenticated"}, status_code=401, headers={"Cache-Control": "no-store"})

    @app.post("/session/renew")
    def session_renew(request: Request):
        try:
            status = identity.renew_session(request.cookies.get(SESSION_COOKIE))
            return JSONResponse(status, headers={"Cache-Control": "no-store"})
        except ConsoleError as exc:
            note_handled_error(exc.code)
            if exc.code == "workflow_identity_unavailable":
                return JSONResponse({"error": "temporarily_unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
            return JSONResponse({"error": "not_authenticated"}, status_code=401, headers={"Cache-Control": "no-store"})

    @app.get("/auth/microsoft")
    def begin(request: Request):
        allowed, retry_after = flow_limiter.allow("auth:flow_start", flow_limit)
        if not allowed:
            note_handled_error("rate_limit_exceeded")
            return HTMLResponse(render_page(
                '<section class="room login-card"><h1>Te veel aanmeldpogingen</h1>'
                '<p>Er worden nu te veel aanmeldingen tegelijk gestart. Probeer het over een minuut opnieuw.</p>'
                '<p><a href="/login">Terug naar aanmelden</a></p></section>'
            ), status_code=429, headers={"Retry-After": str(retry_after), "Cache-Control": "no-store",
                                         "Referrer-Policy": "no-referrer"})
        try:
            # Replacing an abandoned handshake consumes its record, if any.
            if request.cookies.get(FLOW_COOKIE):
                try:
                    identity.consume_flow(request.cookies[FLOW_COOKIE])
                except ConsoleError:
                    pass
            flow = app.state.microsoft_login.begin()
            target = request.query_params.get("next", "/")
            parsed = urlsplit(target)
            if (not target.startswith("/") or target.startswith("//") or "\\" in target
                    or parsed.netloc or parsed.scheme or any(ord(c) < 32 for c in target)
                    or parsed.path.startswith("/auth/") or parsed.path == "/logout"):
                target = "/"
            flow["metis_return_to"] = target
            handle = identity.save_flow(flow)
            response = RedirectResponse(flow["auth_uri"], status_code=303)
            response.set_cookie(FLOW_COOKIE, handle, max_age=600, secure=True, httponly=True, samesite="lax", path="/")
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response
        except Exception as exc:
            # Fail closed, but keep the cause: this 503 must be explainable afterwards.
            note_handled_exception(exc)
            return failure(503)

    @app.get("/auth/microsoft/callback")
    def callback(request: Request):
        try:
            flow = identity.consume_flow(request.cookies.get(FLOW_COOKIE))
            supplied = dict(request.query_params)
            # Fail before network exchange for missing/duplicate/mismatched state.
            if (len(request.query_params.getlist("state")) != 1
                    or not supplied.get("state") or supplied["state"] != flow.get("state")):
                note_handled_error("entra_state_mismatch")
                return failure()
            claims = app.state.microsoft_login.finish(flow, supplied)
            session = identity.sign_in(claims)
            # Session rotation: a successful sign-in invalidates this browser's previous session.
            console.logout(request.cookies.get(SESSION_COOKIE))
            response = RedirectResponse(flow.get("metis_return_to", "/"), status_code=303)
            response.set_cookie(SESSION_COOKIE, session["token"], max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="lax")
            response.delete_cookie(FLOW_COOKIE, secure=True, httponly=True, samesite="lax")
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response
        except (ConsoleError, ValueError) as exc:
            note_handled_exception(exc)
            return failure()
        except Exception as exc:
            note_handled_exception(exc)
            return failure(503)

    @app.post("/accounts/access")
    def access(request: Request, account_id: str = Form(...), blocked: str = Form(...)):
        if blocked not in {"true", "false"}:
            raise ConsoleError("entra_access_denied")
        identity.set_blocked(actor_token=request.cookies.get(SESSION_COOKIE, ""), account_id=account_id, blocked=blocked == "true")
        return RedirectResponse("/accounts", status_code=303)
