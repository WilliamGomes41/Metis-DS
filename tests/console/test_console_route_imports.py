"""Anonymous access through the console route installers.

# release-control-evidence: toegang
"""
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.console.console_accounts_ui_v1 import install_account_routes, install_session_routes
from src.console.console_help_ui_v1 import install_task_instructions
from src.console.console_home_ui_v1 import install_home_routes


def test_anonymous_home_uses_login_and_protected_routes_require_identity():
    app = FastAPI()

    def require(request):
        raise HTTPException(status_code=401)

    install_session_routes(app, None, None)
    install_account_routes(app, None, None, require=require)
    install_task_instructions(app, require=require)
    install_home_routes(app, None, None, current=lambda request: None,
                        document_error=RuntimeError, publication_error=RuntimeError)
    with TestClient(app) as client:
        login = client.get("/login")
        assert login.status_code == 200
        home = client.get("/")
        assert home.status_code == 200 and home.content == login.content
        for path in ("/accounts", "/help/ingest", "/mijn-werk/status"):
            assert client.get(path).status_code == 401
