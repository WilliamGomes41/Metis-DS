"""Access to the account, Review and publication pages on both console variants.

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
