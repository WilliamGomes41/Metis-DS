"""Identity predicates shared by review configuration and approval checks."""
from typing import Any

FORBIDDEN_REVIEWER_IDENTITIES = frozenset(
    {
        "ai",
        "grok bot",
        "grok",
        "metis",
        "implementation engineer",
        "auditor",
    }
)


def _norm(value: str) -> str:
    return " ".join(str(value or "").split()).strip().lower()


def is_forbidden_reviewer(value: str) -> bool:
    return _norm(value) in FORBIDDEN_REVIEWER_IDENTITIES


def reviewer_is_agent(binding_or_account: dict[str, Any]) -> bool:
    for key in ("reviewer", "username", "display_name", "reviewer_id", "reviewer_account_id", "account_id"):
        if is_forbidden_reviewer(str(binding_or_account.get(key) or "")):
            return True
    return False
