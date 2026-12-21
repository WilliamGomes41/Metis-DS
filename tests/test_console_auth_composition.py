"""Access must already be correct for the read-only inventory console."""
import json
from uuid import uuid4

import pytest

from src import console_asgi
from src.console_error import ConsoleError
from tests.test_console_entra_v1 import CLIENT, ORIGIN, TENANT, USER, claims


def _entra(patch, bindings):
    patch.setenv("CONSOLE_PUBLIC_ORIGIN", ORIGIN)
    patch.setenv("METIS_CONSOLE_AUTH", "entra")
    patch.setenv("METIS_ENTRA_TENANT_ID", TENANT)
    patch.setenv("METIS_ENTRA_CLIENT_ID", CLIENT)
    patch.setenv("METIS_ENTRA_CLIENT_SECRET", "test-only-secret")
    patch.setenv("METIS_ENTRA_ACCOUNT_BINDINGS_JSON", json.dumps(bindings))


def test_read_only_composition(production_environment, monkeypatch):
    local, _ = console_asgi.compose_console()
    reviewer = local.create_account("anne", "pw", ["reviewer"])["account_id"]
    token = local.authenticate("anne", "pw")["token"]
    _entra(monkeypatch, {USER: reviewer})
    monkeypatch.setenv("PGOPTIONS", "-c default_transaction_read_only=on")
    state, _ = console_asgi.compose_console()
    with pytest.raises(ConsoleError, match="not_authenticated"):
        state.session_account(token)
    assert local.session_account(token)["account_id"] == reviewer
    with state.workflow_identity_store._connect() as con:
        assert con.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
        assert not con.execute("SELECT 1 FROM workflow.entra_identities").fetchone()


def _shared(state, token, reviewer):
    operations = {
        "authenticate", "create_account", "create_managed_account", "assign_roles",
        "session_account", "logout", "list_accounts", "list_reviewer_accounts", "public_signup",
    }
    assert not vars(state).keys() & operations
    assert {name for name in dir(type(state)) if not name.startswith("_") and name != "account_source_page"
            and set(name.split("_")) & {"account", "accounts", "session", "authenticate", "logout",
                                        "roles", "signup", "password"}} == operations
    with pytest.raises(ConsoleError, match="public_signup_forbidden"):
        state.public_signup()
    account = state.session_account(token)
    assert set(account) == {"account_id", "username", "display_name", "roles"}
    assert account["account_id"] == reviewer
    assert reviewer in {r["account_id"] for r in state.list_accounts()}
    assert state.list_reviewer_accounts() == [
        row for row in state.list_accounts() if "reviewer" in row["roles"] and not row.get("retirement")
    ]
    assert reviewer in {r["account_id"] for r in state.list_reviewer_accounts()}
    state.logout(token)
    with pytest.raises(ConsoleError, match="not_authenticated"):
        state.session_account(token)


def test_console_operations_before_and_after_installation(production_environment, monkeypatch):
    local, _ = console_asgi.compose_console()
    for phase in ("before", "after"):
        if phase == "after":
            console_asgi.build_console_app(local)
        admin = local.create_account("admin-" + phase, "pw", ["publisher"])["account_id"]
        reviewer = local.create_managed_account(actor_id=admin, username=phase, password="pw", roles=["publisher"])["account_id"]
        local.assign_roles(actor_id=admin, account_id=reviewer, roles=["reviewer"])
        _shared(local, local.authenticate(phase, "pw")["token"], reviewer)
    token = local.authenticate(phase, "pw")["token"]
    _entra(monkeypatch, {str(uuid4()): row["account_id"] for row in local.list_accounts()})
    with pytest.raises(ValueError, match="console_auth_configuration_changed"):
        console_asgi.build_console_app(local, trusted_origin=ORIGIN)
    state, _ = console_asgi.compose_console()
    identity = state.console_auth
    for installed in (False, True):
        if installed:
            console_asgi.build_console_app(state, trusted_origin=ORIGIN)
        assert state.console_auth is identity
        with pytest.raises(ConsoleError, match="not_authenticated"):
            state.session_account(token)
        for operation in (
            lambda: state.authenticate("after", "pw"),
            lambda: state.create_account("new", "pw", []),
            lambda: state.create_managed_account(actor_id=admin, username="new", password="pw", roles=["publisher"]),
            lambda: state.assign_roles(actor_id=admin, account_id=reviewer, roles=["publisher"]),
        ):
            with pytest.raises(ConsoleError, match="entra_local_auth_disabled"):
                operation()
        session = identity.sign_in(claims())
        _shared(state, session["token"], session["account_id"])
