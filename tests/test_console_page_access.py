"""Access to the Review and publication pages on both console variants.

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
