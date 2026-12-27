"""Inject an unavailable identity store only on marked browser requests."""

from src.console_error import ConsoleError
from tests.browser_human_annotation_fixture import app

console = app.state.operations_kernel
session_account = console.session_account


def session_with_outage(token):
    if token == "test-identity-outage":
        raise ConsoleError("workflow_identity_unavailable")
    return session_account(token)


console.session_account = session_with_outage
