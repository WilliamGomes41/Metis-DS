"""MET-324. No implicit password access, including during startup and restore.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: opslag recovery
# release-control-evidence: releasebewijs
"""
import json
import traceback

import pytest
from fastapi.testclient import TestClient

from src import console_asgi
from src.console_entra_v1 import EntraConfig
from src.deploy_identity_v1 import PRODUCTION_APP, PRODUCTION_IDENTITY, TEST_APP, TEST_IDENTITY
from tests.test_console_entra_v1 import CLIENT, TENANT, USER, ORIGIN, FakeMicrosoft, claims, login


@pytest.fixture
def production(monkeypatch):
    for name, value in {
        "WEBSITE_SITE_NAME": PRODUCTION_APP,
        "METIS_CONSOLE_AUTH": "entra",
        "METIS_ENTRA_CLIENT_ID": CLIENT,
        "METIS_ENTRA_TENANT_ID": TENANT,
        "METIS_ENTRA_CLIENT_SECRET": "synthetic-canary",
        "CONSOLE_PUBLIC_ORIGIN": ORIGIN,
        "CONSOLE_BOOTSTRAP_USERNAME": "unexpected",
        "CONSOLE_BOOTSTRAP_PASSWORD": "synthetic-canary",
        "CONSOLE_BOOTSTRAP_REVIEWER_USERNAME": "unexpected2",
        "CONSOLE_BOOTSTRAP_REVIEWER_PASSWORD": "synthetic-canary",
        "METIS_CANONICAL_DB_DSN": "postgresql://unused.invalid/metis",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("METIS_DEPLOY_IDENTITY", "METIS_DEPLOY_ENVIRONMENT", "METIS_ENTRA_ACCOUNT_BINDINGS_JSON"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("key,value", [
    ("METIS_CONSOLE_AUTH", mode) for mode in (None, "", " ", "synthetic-canary", "local")
] + [
    ("METIS_ENTRA_CLIENT_ID", None), ("METIS_ENTRA_TENANT_ID", "bad"),
    ("METIS_ENTRA_CLIENT_SECRET", "@Microsoft.KeyVault(SecretUri=synthetic-canary)"),
    ("METIS_ENTRA_CLIENT_SECRET", " "), ("CONSOLE_PUBLIC_ORIGIN", None),
    ("CONSOLE_PUBLIC_ORIGIN", "https://host:synthetic-canary"),
    ("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", "synthetic-canary"),
    ("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", json.dumps({USER: " "})),
    ("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", '{"%s":"a","%s":"b"}' % (USER, USER)),
    ("METIS_DEPLOY_IDENTITY", "synthetic-canary"),
    ("METIS_DEPLOY_ENVIRONMENT", "test"), ("METIS_DEPLOY_IDENTITY", TEST_IDENTITY),
])
def test_invalid_before_console_or_bootstrap(production, monkeypatch, key, value):
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(console_asgi, "compose_console", lambda: pytest.fail("reached storage"))
    with pytest.raises((ValueError, RuntimeError), match="console_|entra_|identity_") as exc:
        console_asgi.build_app()
    assert "synthetic-canary" not in "".join(traceback.format_exception(exc.value))


@pytest.mark.parametrize("site,environment,identity", [
    (None, None, None), (None, "production", None), (None, "test", PRODUCTION_IDENTITY),
    (PRODUCTION_APP, "test", TEST_IDENTITY), (TEST_APP, "production", PRODUCTION_IDENTITY),
    ("unknown", "test", None), ("", "development", None), (None, "unknown", None),
])
def test_no_implicit_or_conflicting_local_access(production, monkeypatch, site, environment, identity):
    monkeypatch.setenv("METIS_CONSOLE_AUTH", "local")
    for name, value in [("WEBSITE_SITE_NAME", site), ("METIS_DEPLOY_ENVIRONMENT", environment),
                        ("METIS_DEPLOY_IDENTITY", identity)]:
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    with pytest.raises((ValueError, RuntimeError)):
        EntraConfig.from_environ(ORIGIN)
    with pytest.raises((ValueError, RuntimeError)):
        console_asgi.bootstrap_accounts(object())


@pytest.mark.parametrize("environment", ["development", "test"])
def test_explicit_local_bootstrap_and_login(environment, production_console, production_app):
    kernel = production_console(environment={
        "METIS_DEPLOY_ENVIRONMENT": environment, "METIS_CONSOLE_AUTH": "local",
        "CONSOLE_BOOTSTRAP_USERNAME": "testuser", "CONSOLE_BOOTSTRAP_PASSWORD": "synthetic-canary",
    })
    client = TestClient(production_app(kernel))
    response = client.post("/login", data={"username": "testuser", "password": "synthetic-canary"},
                           follow_redirects=False)
    assert response.status_code == 303
    assert client.get("/accounts", follow_redirects=False).status_code == 200


@pytest.mark.parametrize("marker", ["WEBSITE_INSTANCE_ID", "WEBSITE_HOSTNAME"])
def test_azure_without_site_cannot_opt_into_local_auth(marker, production, monkeypatch):
    monkeypatch.delenv("WEBSITE_SITE_NAME")
    monkeypatch.setenv(marker, "synthetic")
    monkeypatch.setenv("METIS_DEPLOY_ENVIRONMENT", "test")
    monkeypatch.setenv("METIS_CONSOLE_AUTH", "local")
    with pytest.raises(ValueError, match="console_deploy_environment_required"):
        EntraConfig.from_environ(ORIGIN)


def test_production_restart_and_restore(production_environment, production, monkeypatch, complete_postgres, capfd):
    from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
    from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
    from tests.test_workflow_chain_recovery_v1 import _install_schema
    from tests.test_publication_chain_recovery_v1 import FakeBlobStore

    monkeypatch.setenv("METIS_CANONICAL_DB_DSN", complete_postgres.dsn)
    monkeypatch.setattr(console_asgi, "_immutable_source_store", lambda: FakeBlobStore({}))
    with monkeypatch.context() as local:
        local.delenv("WEBSITE_SITE_NAME")
        local.setenv("METIS_DEPLOY_ENVIRONMENT", "test")
        local.setenv("METIS_CONSOLE_AUTH", "local")
        local.delenv("CONSOLE_BOOTSTRAP_USERNAME")
        local.delenv("CONSOLE_BOOTSTRAP_REVIEWER_USERNAME")
        legacy = console_asgi.build_app().state.operations_kernel
        reviewer = legacy.create_account("anne", "local-password", ["reviewer"])["account_id"]
        old = legacy.authenticate("anne", "local-password")["token"]
    monkeypatch.setenv("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", json.dumps({USER: reviewer}))
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(complete_postgres))
    for phase in ("start", "restart", "restore"):
        if phase == "restore":
            snapshot = adapter.export_state()
            _install_schema(complete_postgres.dsn)
            adapter.restore_state(snapshot)
        app = console_asgi.build_app()
        kernel = app.state.operations_kernel
        assert [a["account_id"] for a in kernel.list_accounts()] == [reviewer]
        store = kernel.workflow_identity_store
        app.state.microsoft_login = provider = FakeMicrosoft()
        client = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        if phase == "start":
            # Even an unrevoked local session lacks proof of an Entra sign-in.
            with store._connect() as con:
                assert con.execute("UPDATE workflow.sessions SET revoked_at=NULL").rowcount == 1
        client.cookies.set("console_session", old)
        assert client.get("/accounts", follow_redirects=False).status_code == 303
        assert client.post("/session/renew").status_code == 401
        assert client.post("/login", data={"username": "anne", "password": "local-password"}).status_code >= 400
        client.cookies.clear()
        provider.claims = claims(roles=[])
        assert login(client, store).status_code == 403
        provider.claims = claims()
        assert login(client, store).status_code == 303
        token = client.cookies["console_session"]
        assert kernel.session_account(token)["account_id"] == reviewer
        second = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        provider.claims = claims(roles=["Metis.Researcher"])
        assert login(second, store).status_code == 303
        assert client.get("/session/status").status_code == 401
        assert "researcher" in kernel.session_account(second.cookies["console_session"])["roles"]

        def outage():
            raise RuntimeError("synthetic-canary")

        for target, name in [(provider, "begin"), (store, "_connect")]:
            with monkeypatch.context() as failed:
                failed.setattr(target, name, outage)
                response = second.get("/auth/microsoft", follow_redirects=False)
                assert response.status_code == 503
                assert "synthetic-canary" not in response.text
                assert 'type="password"' not in second.get("/login").text
    captured = capfd.readouterr()
    assert "synthetic-canary" not in captured.out + captured.err
    assert old not in captured.out + captured.err
    assert token not in captured.out + captured.err


@pytest.mark.parametrize("host", ["vvn-metis-console.azurewebsites.net", "metis.venvn.nl",
                                  "vvn-metis-console-test.invalid", ""])
def test_test_site_cannot_mask_conflicting_hostname(host, production, monkeypatch):
    monkeypatch.setenv("WEBSITE_SITE_NAME", TEST_APP)
    monkeypatch.setenv("WEBSITE_HOSTNAME", host)
    monkeypatch.setenv("METIS_CONSOLE_AUTH", "local")
    with pytest.raises(ValueError, match="console_deploy_environment_invalid"):
        EntraConfig.from_environ(ORIGIN)


@pytest.mark.parametrize("host", ["vvn-metis-console-test.azurewebsites.net",
                                  "vvn-metis-console-test-abc123.westeurope-01.azurewebsites.net"])
def test_recognised_test_site_with_matching_hostname(host, production, monkeypatch):
    monkeypatch.setenv("WEBSITE_SITE_NAME", TEST_APP)
    monkeypatch.setenv("WEBSITE_HOSTNAME", host)
    monkeypatch.setenv("METIS_CONSOLE_AUTH", "local")
    assert EntraConfig.from_environ(ORIGIN) is None
