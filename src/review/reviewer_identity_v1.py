"""Identity predicates shared by review configuration and approval checks."""
import re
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


def is_forbidden_identity(value: str) -> bool:
    """Account fields must be strings. Never coerce malformed identities to an allowed name."""
    return re.sub(r"\s+", " ", value).strip().lower() in FORBIDDEN_REVIEWER_IDENTITIES


def is_forbidden_reviewer(value: str) -> bool:
    return is_forbidden_identity(str(value or ""))


def reviewer_is_agent(binding_or_account: dict[str, Any]) -> bool:
    for key in ("reviewer", "username", "display_name", "reviewer_id", "reviewer_account_id", "account_id"):
        if is_forbidden_reviewer(str(binding_or_account.get(key) or "")):
            return True
    return False
