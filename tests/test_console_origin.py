"""Origin enforcement precedes input validation, authentication and writes."""
import ast
import json
from pathlib import Path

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


def _origin_reads(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            headers, key = node.func.value, node.args[0]
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            headers, key = node.value, node.slice
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            headers, key = node.comparators[0], node.left
        else:
            continue
        if not isinstance(key, ast.Constant) or not isinstance(key.value, (str, bytes)):
            continue
        if key.value.lower() not in ('origin', b'origin'):
            continue
        if (isinstance(headers, ast.Attribute) and headers.attr == "headers"
                or isinstance(headers, ast.Name) and headers.id == "headers"):
            yield node.lineno


def test_origin_header_is_read_only_in_policy_module():
    src = Path(__file__).resolve().parents[1] / "src"
    policy = src / "console" / "origin_policy.py"
    examples = ast.parse("""request.headers.get('Origin')
request.headers['ORIGIN']
'origin' in request.headers
metadata.get('origin')
""")
    assert sorted(_origin_reads(examples)) == [1, 2, 3]
    assert policy.is_file()
    assert list(_origin_reads(ast.parse(policy.read_text(encoding="utf-8"))))
    violations = []
    for path in sorted(src.rglob("*.py")):
        if path == policy:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        violations.extend(f"{path.relative_to(src)}:{line}" for line in _origin_reads(tree))
    assert not violations, f"Use the Origin policy instead of reading headers in {violations}"
