"""De gecombineerde import van lokale workflowbestanden is beëindigd."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.workflows.workflow_identity_postgres_v1 import PostgresWorkflowIdentityStore


def _instant(value: object) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _verify_identity_snapshot(
    store: PostgresWorkflowIdentityStore,
    accounts: dict[str, dict],
    sessions: dict[str, dict],
) -> dict[str, int]:
    from src.workflows.workflow_identity_postgres_v1 import migratable_legacy_sessions

    valid_sessions = migratable_legacy_sessions(accounts, sessions)
    expected_accounts = sorted([
        {
            "account_id": str(row["account_id"]),
            "username": str(row["username"]),
            "display_name": str(row["display_name"]),
            "roles": list(row["roles"]),
            "password_salt": str(row["password_salt"]),
            "password_hash": str(row["password_hash"]),
            "created_at": _instant(row["created_at"]),
        }
        for row in accounts.values()
    ], key=lambda row: row["account_id"])
    actual_accounts = sorted(
        ({**row, "created_at": _instant(row["created_at"]) } for row in store.list_accounts()),
        key=lambda row: row["account_id"],
    )
    if actual_accounts != expected_accounts:
        raise RuntimeError("workflow_identity_migration_conflict")

    expected_sessions = sorted([
        {
            "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "account_id": str(row["account_id"]),
            "created_at": _instant(row["created_at"]),
            "expires_at": _instant(row["expires_at"]),
        }
        for token, row in valid_sessions.items()
    ], key=lambda row: row["token_hash"])
    try:
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT token_hash,account_id,created_at,expires_at,revoked_at "
                "FROM workflow.sessions ORDER BY token_hash"
            ).fetchall()
    except Exception as exc:
        raise RuntimeError("workflow_identity_session_verification_failed") from exc
    actual_sessions = {
        str(row["token_hash"]): {
            "token_hash": str(row["token_hash"]),
            "account_id": str(row["account_id"]),
            "created_at": _instant(row["created_at"]),
            "expires_at": _instant(row["expires_at"]),
            "revoked": row.get("revoked_at") is not None,
        }
        for row in rows
    }
    revoked_legacy = 0
    for expected in expected_sessions:
        actual = actual_sessions.get(expected["token_hash"])
        if actual is None:
            raise RuntimeError("workflow_identity_session_migration_conflict")
        actual_identity = {key: actual[key] for key in expected}
        if actual_identity != expected:
            raise RuntimeError("workflow_identity_session_migration_conflict")
        revoked_legacy += int(actual["revoked"])
    return {
        "accounts": len(expected_accounts),
        "sessions": len(expected_sessions),
        "skipped_sessions": len(sessions) - len(valid_sessions),
        "active_legacy_sessions": len(expected_sessions) - revoked_legacy,
        "revoked_legacy_sessions": revoked_legacy,
        "additional_sessions": len(actual_sessions) - len(expected_sessions),
    }


def main() -> int:
    print(json.dumps({
        "status": "BLOCKED",
        "error": "legacy_document_import_retired",
        "message": (
            "Import van oude documenten is beëindigd. Herstel een gecontroleerde 1/1-database "
            "of upload vervangbare testdocumenten opnieuw. Er is niets gewijzigd."
        ),
    }, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
