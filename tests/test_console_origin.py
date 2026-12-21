"""Origin enforcement precedes input validation, authentication and writes."""
import json

from fastapi.testclient import TestClient


PUBLICATION = {
    "/publish/document-release",
    "/publish/document-release/withdraw",
    "/publish/knowledge-object",
    "/publish/knowledge-object/bundle",
    "/publish/knowledge-object/withdraw",
}
LOCAL = "https://testserver"
PUBLIC = "https://console.example.test"


def _app(production_app, production_console, origin):
    catalog = {"a" * 64: {"license": "Synthetic", "author": "Metis", "persistent_id": "urn:test:origin"}}
    console = production_console(
        environment={"CONSOLE_TEST_KO_RELEASE_SOURCES": json.dumps(catalog)},
    )
    return production_app(console, trusted_origin=origin)


def test_publish_requires_origin_with_or_without_configuration(production_app, production_console):
    for trusted in (None, PUBLIC):
        app = _app(production_app, production_console, trusted)
        expected = trusted or LOCAL
        wrong = LOCAL if trusted else PUBLIC
        with TestClient(app, base_url=LOCAL, follow_redirects=False) as client:
            for path in sorted(PUBLICATION):
                data = {"snapshot_id": "example"}
                for headers in ({}, {"Origin": wrong}):
                    response = client.post(path, headers=headers, data=data)
                    assert response.status_code == 403, (path, trusted)
                    assert response.text == "Cross-origin request blocked."
                # Valid origin reaches the actual session gate, even behind a proxy.
                response = client.post(path, headers={"Origin": expected.upper() + "/"}, data=data)
                assert response.status_code == 401, (path, trusted)


def test_all_mutations_except_mcp_check_origin_before_dispatch(production_app, production_console):
    app = _app(production_app, production_console, PUBLIC)
    mutations = {
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", ())
        if method in {"POST", "PUT", "PATCH", "DELETE"}
    }
    assert {path for method, path in mutations if path.startswith("/publish/")} == PUBLICATION
    assert ("POST", "/mcp") in mutations
    with TestClient(app, follow_redirects=False) as client:
        for method, path in sorted(mutations):
            if path == "/mcp":
                continue
            for headers in ({}, {"Origin": "https://other.invalid"}):
                response = client.request(method, path, headers=headers)
                assert response.status_code == 403, (method, path)
                assert response.text == "Cross-origin request blocked.", (method, path)
