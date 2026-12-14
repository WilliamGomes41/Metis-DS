"""Access to help, accounts, Review and publication on both console variants.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

import pytest
from fastapi.testclient import TestClient

from tests.test_azure_source_processing import ImmutableBlobFixture


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_review_and_publish_page_access(production_console, azure):
    console = production_console(azure=azure, immutable_source_store=ImmutableBlobFixture())
    origin = "https://console.example.test"
    app = production_console.apps[console]
    for role, review, publish in (
        (None, 401, 401),
        ("researcher", 403, 403),
        ("reviewer", 200, 403),
        ("publisher", 200, 200),
    ):
        with TestClient(app, base_url=origin, headers={"Origin": origin}, follow_redirects=False) as client:
            if role:
                credentials = {"username": f"probe{role}", "password": "fixture-only"}
                console.create_account(**credentials, roles=(role,))
                assert client.post("/login", data=credentials).status_code == 303
            assert client.get("/review").status_code == review, role
            assert client.get("/publish").status_code == publish, role


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_account_access_ends_on_logout(production_console, azure):
    console = production_console(azure=azure, immutable_source_store=ImmutableBlobFixture())
    credentials = {"username": "sessionprobe", "password": "fixture-only"}
    account = console.create_account(**credentials, roles=("researcher",))
    origin = "https://console.example.test"
    app = production_console.apps[console]
    with TestClient(app, base_url=origin, headers={"Origin": origin}, follow_redirects=False) as client:
        assert client.get("/accounts").status_code == 401
        login = client.post("/login", data=credentials)
        assert login.status_code == 303 and login.headers["location"] == "/"
        assert client.get("/accounts").status_code == 200
        denied = client.post("/accounts/roles", data={"account_id": account["account_id"], "roles": "publisher"})
        assert denied.status_code == 403
        assert client.get("/publish").status_code == 403

        old_session = client.cookies["console_session"]
        logout = client.post("/logout")
        assert logout.status_code == 303 and logout.headers["location"] == "/login"
        assert "console_session" not in client.cookies
        client.cookies.set("console_session", old_session)
        assert client.get("/accounts").status_code == 401


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_console_help_access(production_console, azure):
    console = production_console(azure=azure, immutable_source_store=ImmutableBlobFixture())
    origin = "https://console.example.test"
    app = production_console.apps[console]
    with TestClient(app, base_url=origin, headers={"Origin": origin}, follow_redirects=False) as client:
        assert client.get("/wat-is-nieuw").status_code == 200
        for path in ("/help/review", "/over-console", "/mijn-werk/status"):
            assert client.get(path).status_code == 401
        credentials = {"username": "helpprobe", "password": "fixture-only"}
        console.create_account(**credentials, roles=("reviewer",))
        assert client.post("/login", data=credentials).status_code == 303
        status = client.get("/mijn-werk/status")
        assert status.status_code == 200
        assert status.headers["cache-control"] == "no-store"
        for path in ("/", "/help/review", "/over-console", "/wat-is-nieuw"):
            page = client.get(path)
            assert page.status_code == 200
            assert '<details class="help">' not in page.text
        assert client.get("/help/unknown").status_code == 400
        assert client.get("/over-console?section=unknown").status_code == 404
