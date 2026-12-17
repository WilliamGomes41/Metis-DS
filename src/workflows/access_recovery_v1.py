"""Close archived API access under the workflow restore transaction's locks."""
from collections import Counter
from copy import deepcopy

from src.integrity_kernel import stable_hash
from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError

_ACTOR = "system:workflow-restore"


def validate_archived_access(tables, *, columns_by_table, keys, nullable):
    for table, rows in tables.items():
        for row in rows:
            if set(row) != set(columns_by_table[table]):
                raise PublicationChainRecoveryError(f"api_access_backup_columns_invalid:{table}")
            for column in columns_by_table[table]:
                if row[column] is None and (table, column) not in nullable:
                    raise PublicationChainRecoveryError(f"api_access_backup_value_missing:{table}:{column}")
    for table, kind, columns, parent, parent_columns in keys:
        values = [tuple(row[column] for column in columns) for row in tables[table]]
        if kind in {"p", "u"}:
            if any(any(not isinstance(value, str) or not value for value in key) for key in values):
                raise PublicationChainRecoveryError(f"api_access_backup_key_invalid:{table}")
            if len(set(values)) != len(values):
                raise PublicationChainRecoveryError(f"api_access_backup_key_duplicate:{table}")
        elif kind == "f":
            targets = {tuple(row[column] for column in parent_columns) for row in tables[parent]}
            if any(key not in targets for key in values):
                raise PublicationChainRecoveryError(f"api_access_backup_reference_missing:{table}:{parent}")
    for row in tables["credentials"]:
        digest = row["secret_sha256"]
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise PublicationChainRecoveryError("api_access_backup_credential_hash_invalid")
    if any(not isinstance(row["details"], dict) for row in tables["audit_events"]):
        raise PublicationChainRecoveryError("api_access_backup_audit_details_invalid")


def close_archived_access(access, tables):
    # Reuse the online transitions and audit writer. Their nested transactions
    # are savepoints on the borrowed connection, never separate commits.
    tenants = {app["application_id"]: app["tenant_id"] for app in tables["applications"]}
    for key in tables["credentials"]:
        if key["state"] == "ACTIVE":
            access.revoke_credential(
                actor_id=_ACTOR, tenant_id=tenants[key["application_id"]],
                application_id=key["application_id"], credential_id=key["credential_id"],
            )
    for app in tables["applications"]:
        if app["state"] == "ACTIVE":
            access.set_application_state(
                actor_id=_ACTOR, tenant_id=app["tenant_id"], application_id=app["application_id"],
                expected_version=app["policy_version"], target_state="SUSPENDED",
            )


def verify_access_roundtrip(archived, restored):
    """Match all rows, allowing only the required changes and their audit records."""
    mismatch = PublicationChainRecoveryError("api_access_tables_restore_roundtrip_mismatch")
    expected = deepcopy(archived)
    original_ids = {row["event_id"] for row in archived["audit_events"]}
    history, added = [], []
    for event in restored["audit_events"]:
        if event["event_id"] in original_ids:
            history.append(event)
        else:
            added.append(event)

    # Existing audit IDs and times stay exact. Only fresh IDs and the shared
    # PostgreSQL transaction time are generated during recovery.
    moments = {event["event_at"] for event in added}
    if len(moments) > 1 or len({event["event_id"] for event in added}) != len(added):
        raise mismatch
    moment = next(iter(moments), None)
    events = []
    tenants = {app["application_id"]: app["tenant_id"] for app in expected["applications"]}
    for app in expected["applications"]:
        if app["state"] == "ACTIVE":
            version = app["policy_version"]
            app.update(state="SUSPENDED", policy_version=version + 1)
            events.append(dict(
                event_type="application.suspended", actor_id=_ACTOR, tenant_id=app["tenant_id"],
                application_id=app["application_id"], credential_id=None,
                details=dict(old_state="ACTIVE", new_state="SUSPENDED",
                             old_policy_version=version, new_policy_version=version + 1),
            ))
    for key in expected["credentials"]:
        if key["state"] == "ACTIVE":
            key.update(state="REVOKED", revoked_at=moment)
            events.append(dict(
                event_type="credential.revoked", actor_id=_ACTOR, tenant_id=tenants[key["application_id"]],
                application_id=key["application_id"], credential_id=key["credential_id"],
                details=dict(old_state="ACTIVE", new_state="REVOKED"),
            ))
    actual = [{k: v for k, v in e.items() if k not in ("event_id", "event_at")} for e in added]
    if (events and not moment) or Counter(map(stable_hash, events)) != Counter(map(stable_hash, actual)):
        raise mismatch
    if stable_hash(expected) != stable_hash({**restored, "audit_events": history}):
        raise mismatch
