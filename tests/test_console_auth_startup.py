"""MET-324. No implicit password access, including during startup and restore.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: opslag recovery
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import hashlib
import json
import secrets
import traceback

import pytest
from fastapi.testclient import TestClient

from src import console_asgi
from src.console_entra_v1 import EntraConfig
from src.console_error import ConsoleError
from src.deploy_identity_v1 import (
    PRODUCTION_APP,
    PRODUCTION_IDENTITY,
    TEST_APP,
    TEST_IDENTITY,
)
from src.publication.canonical_publication_postgres_v1 import (
    PostgresCanonicalPublicationStore,
)
from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
from tests.test_console_entra_v1 import (
    CLIENT,
    ORIGIN,
    TENANT,
    USER,
    FakeMicrosoft,
    claims,
    login,
)
from tests.test_workflow_chain_recovery_v1 import _install_schema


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
    ("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", f'{{"{USER}":"a","{USER}":"b"}}'),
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
        with pytest.raises(ConsoleError, match="entra_local_auth_disabled"):
            kernel.authenticate("anne", "local-password")
        with pytest.raises(ConsoleError, match="entra_local_auth_disabled"):
            kernel.create_account("unexpected-local", "synthetic", ["reviewer"])
        store = kernel.workflow_identity_store
        assert store.account_by_username("unexpected-local") is None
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


def test_local_bootstrap_survives_restart_without_password_reset(production_environment, monkeypatch):
    monkeypatch.setenv("CONSOLE_BOOTSTRAP_USERNAME", "local-owner")
    monkeypatch.setenv("CONSOLE_BOOTSTRAP_PASSWORD", "synthetic-original")
    first = console_asgi.build_app().state.operations_kernel
    owner = first.authenticate("local-owner", "synthetic-original")["account_id"]

    monkeypatch.setenv("CONSOLE_BOOTSTRAP_PASSWORD", "synthetic-replacement")
    restarted = console_asgi.build_app().state.operations_kernel
    assert [a["account_id"] for a in restarted.list_accounts()] == [owner]
    with pytest.raises(ConsoleError, match="invalid_credentials"):
        restarted.authenticate("local-owner", "synthetic-replacement")
    assert restarted.authenticate("local-owner", "synthetic-original")["account_id"] == owner


def test_local_account_storage_and_public_projection(production_environment):
    kernel, _ = console_asgi.compose_console()
    store = kernel.workflow_identity_store
    password = "synthetic-same-input"
    owner = kernel.create_account("owner", password, ["publisher"])
    managed = kernel.create_managed_account(
        actor_id=owner["account_id"], username="managed", password=password, roles=["reviewer"],
    )
    for public in [owner, managed, *kernel.list_accounts()]:
        assert not {"password", "password_salt", "password_hash"}.intersection(public)
    records = [store.account_by_id(a["account_id"]) for a in (owner, managed)]
    assert len({r["password_salt"] for r in records if r["password_salt"]}) == 2
    assert len({r["password_hash"] for r in records if r["password_hash"]}) == 2

    # Independent legacy fixture. A change to the default must not lock out existing accounts.
    salt = secrets.token_bytes(16)
    store.create_account({
        "account_id": "acc-synthetic", "username": "legacy", "display_name": "Legacy",
        "roles": ["reviewer"], "created_at": "2026-01-01T00:00:00Z",
        "password_salt": salt.hex(),
        "password_hash": hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 80_000).hex(),
    })
    with pytest.raises(ConsoleError, match="invalid_credentials"):
        kernel.authenticate("legacy", "synthetic-other")
    assert kernel.authenticate("legacy", password)["account_id"] == "acc-synthetic"


def test_local_restore_before_and_after_retirement(production_environment, complete_postgres):
    from src.workflows.account_retirement_v1 import retire_account

    kernel, _ = console_asgi.compose_console()
    owner = kernel.create_account("owner", "synthetic-owner", ["publisher"])
    reviewer = kernel.create_account("reviewer", "synthetic-review", ["reviewer"])["account_id"]
    token = kernel.authenticate("reviewer", "synthetic-review")["token"]
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(complete_postgres))
    before = adapter.export_state()
    with kernel.workflow_identity_store._connect() as con:
        retire_account(con, account_id=reviewer, actor_id=owner["account_id"], reason="Test complete", apply=True)
    after = adapter.export_state()

    for snapshot, retired in ((before, False), (after, True)):
        _install_schema(complete_postgres.dsn)
        adapter.restore_state(snapshot)
        restored = console_asgi.build_app().state.operations_kernel
        with pytest.raises(ConsoleError, match="not_authenticated"):
            restored.session_account(token)
        record = restored.workflow_identity_store.account_by_id(reviewer)
        assert bool(record["retirement"]) is retired
        if retired:
            assert record["password_salt"] == record["password_hash"] == ""
            with pytest.raises(ConsoleError, match="invalid_credentials"):
                restored.authenticate("reviewer", "synthetic-review")
        else:
            assert restored.authenticate("reviewer", "synthetic-review")["account_id"] == reviewer
