"""Current-account authorization for an existing source selection."""

from src.console_error import ConsoleError


def authorize(console, actor_id, envelope):
    return authorize_account(console._account(actor_id, current=True), envelope)


def authorize_account(account, envelope):
    """The existing selection rule over explicitly supplied current identity/data."""
    actor_id = account["account_id"]
    if account.get("retirement"):
        raise ConsoleError("not_authenticated")
    if not {"researcher", "reviewer"}.intersection(account["roles"]):
        raise ConsoleError("researcher_role_required")
    if "researcher" not in account["roles"] and actor_id not in envelope.get("named_reviewers", []):
        raise ConsoleError("reviewer_not_named_on_snapshot")
    return account
