"""Access decisions are part of the same recoverable lifecycle snapshot.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
import json
import zipfile

import pytest

from src.console_error import ConsoleError
from src.settings.api_access_v1 import ApiAccessError, PostgresApiAccessStore
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError
from src.workflows import workflow_chain_recovery_v1 as recovery
from tests.test_api_access_lifecycle_v1 import _provision
from tests.test_api_access_product_v1 import DOC, _client
from tests.test_publication_chain_recovery_v1 import FakeBlobStore
from tests.test_workflow_chain_recovery_v1 import (
    SOURCE_BYTES, SOURCE_LOCATOR, expected_restored_workflow, _install_schema, _seed_workflow, recovery_postgres,
)


def _adapter(config):
    return recovery.PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))


def assert_restored_access(before, after):
    expected = deepcopy(before["api_access_tables"])
    actual = after["api_access_tables"]
    old_events = expected.pop("audit_events")
    for event in old_events:
        assert event in actual["audit_events"]
    added = [event for event in actual["audit_events"] if event not in old_events]
    assert all(event["actor_id"] == "system:workflow-restore" for event in added)
    suspended, revoked = [], []
    for app in expected["applications"]:
        if app["state"] == "ACTIVE":
            app["state"] = "SUSPENDED"
            app["policy_version"] += 1
            suspended.append(app["application_id"])
    for key in expected["credentials"]:
        if key["state"] == "ACTIVE":
            [event] = [e for e in added if e["credential_id"] == key["credential_id"]]
            assert event["event_type"] == "credential.revoked" and event["event_at"]
            key.update(state="REVOKED", revoked_at=event["event_at"])
            revoked.append(key["credential_id"])
    assert sorted(e["application_id"] for e in added if e["event_type"] == "application.suspended") == sorted(suspended)
    assert len(added) == len(suspended) + len(revoked)
    assert {k: v for k, v in actual.items() if k != "audit_events"} == expected


def test_access_archive_restore_preserves_http_decisions_and_exact_evidence(recovery_postgres, tmp_path):
    _seed_workflow(recovery_postgres)
    access = PostgresApiAccessStore(recovery_postgres)
    active = _provision(access, name="Active", tenant_docs=(DOC, "other"), app_docs=(DOC,))
    restricted = _provision(access, name="Restricted", tenant_docs=("other",), app_docs=("other",))
    suspended = _provision(access, name="Suspended")
    revoked = _provision(access, name="Revoked")
    access.set_application_grant(
        actor_id="publisher-test", tenant_id=active.tenant_id, application_id=active.application_id,
        expected_version=1, content_scope="RESOURCE_SET", document_ids=[DOC],
        scopes=["documents:read"], requests_per_minute=80, max_top_k=4,
    )
    access.set_tenant_state(
        actor_id="publisher-test", tenant_id=suspended.tenant_id,
        expected_version=1, target_state="SUSPENDED",
    )
    access.revoke_credential(
        actor_id="publisher-test", tenant_id=revoked.tenant_id,
        application_id=revoked.application_id, credential_id=revoked.credential_id,
    )
    consumers = [active, restricted, suspended, revoked]

    def responses(path, consumers):
        with _client(path, PostgresApiAccessStore(recovery_postgres)) as client:
            output = []
            for item in consumers:
                response = client.get("/v1/documents", headers={"Authorization": f"Bearer {item.credential}"})
                output.append((response.status_code, [d["document_id"] for d in response.json().get("documents", [])]))
            return output

    before_http = responses(tmp_path / "before", consumers)
    assert before_http == [(200, [DOC]), (200, []), (401, []), (401, [])]
    adapter = _adapter(recovery_postgres)
    before = adapter.export_state()
    archive = tmp_path / "complete.zip"
    recovery.backup_workflow_chain(
        archive, database=adapter, source_store=FakeBlobStore({SOURCE_LOCATOR: SOURCE_BYTES}),
    )
    with zipfile.ZipFile(archive) as zipf:
        data = zipf.read("database.json").decode()
        assert all(item.credential not in data for item in consumers)
        assert set(json.loads(data)["api_access_tables"]) == set(recovery.API_ACCESS_TABLES)
    _install_schema(recovery_postgres.dsn)
    result = recovery.restore_workflow_chain(archive, database=_adapter(recovery_postgres), source_store=FakeBlobStore())
    assert result["ok"] is True
    after = _adapter(recovery_postgres).export_state()
    assert after["workflow_tables"] == expected_restored_workflow(before)
    assert after["tables"] == before["tables"]
    assert_restored_access(before, after)
    assert responses(tmp_path / "after", consumers) == [(401, [])] * 4
    renewed = []
    for item, version in ((active, 3), (restricted, 2), (suspended, 2)):
        scope = dict(actor_id="publisher-test", tenant_id=item.tenant_id, application_id=item.application_id)
        access.set_application_state(**scope, expected_version=version, target_state="ACTIVE")
        if item is suspended:
            with pytest.raises(ApiAccessError, match="tenant_not_active"):
                access.issue_credential(**scope)
        else:
            renewed.append(access.issue_credential(**scope))
    assert responses(tmp_path / "renewed", [*renewed, suspended, revoked]) == before_http
    assert responses(tmp_path / "original", consumers) == [(401, [])] * 4


def test_access_only_nonempty_target_is_never_overwritten(recovery_postgres):
    access = PostgresApiAccessStore(recovery_postgres)
    _provision(access, name="Original")
    state = _adapter(recovery_postgres).export_state()
    _install_schema(recovery_postgres.dsn)
    other = _provision(access, name="Existing destination")
    with pytest.raises(PublicationChainRecoveryError, match="target_not_empty.*api_access"):
        _adapter(recovery_postgres).restore_state(state)
    assert access.authenticate(other.credential) is not None
    assert [r["tenant_id"] for r in _adapter(recovery_postgres).export_state()["api_access_tables"]["tenants"]] == [other.tenant_id]


@pytest.mark.parametrize("fault", ["missing_table", "missing_hash", "orphan", "duplicate", "legacy"])
def test_incomplete_access_archive_is_rejected_before_restore(recovery_postgres, fault):
    _provision(PostgresApiAccessStore(recovery_postgres), name="Source")
    state = _adapter(recovery_postgres).export_state()
    tables = state["api_access_tables"]
    if fault == "missing_table":
        del tables["tenant_resources"]
    elif fault == "missing_hash":
        del tables["credentials"][0]["secret_sha256"]
    elif fault == "orphan":
        tables["applications"][0]["tenant_id"] = "absent"
    elif fault == "duplicate":
        tables["credentials"].append(dict(tables["credentials"][0]))
    else:
        state["workflow_recovery_version"] = 2
        del state["api_access_tables"]
    _install_schema(recovery_postgres.dsn)
    with pytest.raises(PublicationChainRecoveryError, match="api_access"):
        _adapter(recovery_postgres).restore_state(state)
    _adapter(recovery_postgres).assert_empty()


def test_access_import_failure_rolls_back_workflow_and_access_together(recovery_postgres, monkeypatch):
    _seed_workflow(recovery_postgres)
    _provision(PostgresApiAccessStore(recovery_postgres), name="Source")
    state = _adapter(recovery_postgres).export_state()
    _install_schema(recovery_postgres.dsn)
    original = recovery._insert_rows

    def fail_during_access(con, **kwargs):
        original(con, **kwargs)
        if kwargs["schema"] == "api_access" and kwargs["table"] == "audit_events":
            raise RuntimeError("interrupted access import")

    monkeypatch.setattr(recovery, "_insert_rows", fail_during_access)
    with pytest.raises(PublicationChainRecoveryError, match="workflow_database_restore_failed"):
        _adapter(recovery_postgres).restore_state(state)
    _adapter(recovery_postgres).assert_empty()
    monkeypatch.setattr(recovery, "_insert_rows", original)
    _adapter(recovery_postgres).restore_state(state)
    assert_restored_access(state, _adapter(recovery_postgres).export_state())


def test_access_export_uses_same_snapshot_despite_concurrent_revocation(recovery_postgres, monkeypatch):
    _seed_workflow(recovery_postgres)
    access = PostgresApiAccessStore(recovery_postgres)
    issued = _provision(access, name="Snapshot")
    before = _adapter(recovery_postgres).export_state()["api_access_tables"]
    original = recovery._json_safe
    changed = False

    def revoke_after_workflow_read(row):
        nonlocal changed
        if not changed and isinstance(row, dict) and "account_id" in row:
            changed = True
            access.revoke_credential(
                actor_id="publisher-test", tenant_id=issued.tenant_id,
                application_id=issued.application_id, credential_id=issued.credential_id,
            )
        return original(row)

    monkeypatch.setattr(recovery, "_json_safe", revoke_after_workflow_read)
    exported = _adapter(recovery_postgres).export_state()
    assert changed
    assert exported["api_access_tables"] == before
    assert access.authenticate(issued.credential) is None


def test_restore_never_reports_success_when_access_roundtrip_differs(recovery_postgres, tmp_path, monkeypatch):
    _provision(PostgresApiAccessStore(recovery_postgres), name="Source")
    adapter = _adapter(recovery_postgres)
    archive = tmp_path / "access.zip"
    recovery.backup_workflow_chain(archive, database=adapter, source_store=FakeBlobStore())
    _install_schema(recovery_postgres.dsn)
    original = adapter.export_state

    def different_access(**kwargs):
        if kwargs:
            return original(**kwargs)
        state = original()
        state["api_access_tables"]["tenants"][0]["policy_version"] += 1
        return state

    monkeypatch.setattr(adapter, "export_state", different_access)
    with pytest.raises(PublicationChainRecoveryError, match="api_access_tables_restore_roundtrip_mismatch"):
        recovery.restore_workflow_chain(archive, database=adapter, source_store=FakeBlobStore())


def test_api_revocation_after_export_is_absent_from_the_restored_snapshot(recovery_postgres):
    access = PostgresApiAccessStore(recovery_postgres)
    issued = _provision(access, name="Synthetic after export")
    adapter = _adapter(recovery_postgres)
    snapshot = adapter.export_state()
    access.revoke_credential(
        actor_id="publisher-test", tenant_id=issued.tenant_id,
        application_id=issued.application_id, credential_id=issued.credential_id,
    )
    assert access.authenticate(issued.credential) is None
    _install_schema(recovery_postgres.dsn)
    adapter.restore_state(snapshot)
    assert PostgresApiAccessStore(recovery_postgres).authenticate(issued.credential) is None


def test_restore_requires_fresh_local_sign_in(recovery_postgres, tmp_path, production_console):
    _seed_workflow(recovery_postgres)
    source = production_console(root=tmp_path / "source")
    owner = source.create_account("local", "synthetic-password", ["reviewer"])

    def sign_in(console):
        return console.authenticate("local", "synthetic-password")["token"]

    previous = sign_in(source)
    source.logout(previous)
    revoked = sign_in(source)
    active = sign_in(source)
    assert source.session_account(revoked)["account_id"] == owner["account_id"]
    adapter = _adapter(recovery_postgres)
    snapshot = adapter.export_state()["workflow_tables"]
    archive = tmp_path / "sessions.zip"
    recovery.backup_workflow_chain(
        archive, database=adapter, source_store=FakeBlobStore({SOURCE_LOCATOR: SOURCE_BYTES}),
    )
    source.logout(revoked)
    with pytest.raises(ConsoleError, match="not_authenticated"):
        source.session_account(revoked)
    assert source.session_account(active)["account_id"] == owner["account_id"]
    _install_schema(recovery_postgres.dsn)
    recovery.restore_workflow_chain(archive, database=adapter, source_store=FakeBlobStore())
    fresh = production_console(root=tmp_path / "restored")
    for old in (revoked, active, previous):
        with pytest.raises(ConsoleError, match="not_authenticated"):
            fresh.session_account(old)
    restored = adapter.export_state()["workflow_tables"]
    assert snapshot["review_events"]
    assert restored["review_events"] == snapshot["review_events"]
    assert restored["accounts"] == snapshot["accounts"]
    assert len(restored["sessions"]) == 1
    assert restored["sessions"] == [s for s in snapshot["sessions"] if s["revoked_at"] is not None]
    new = sign_in(fresh)
    restart = production_console(root=tmp_path / "restored")
    assert restart.session_account(new)["account_id"] == owner["account_id"]
    with pytest.raises(ConsoleError, match="not_authenticated"):
        restart.session_account(revoked)


def test_restore_detects_an_unexpected_session_in_readback(recovery_postgres, tmp_path, monkeypatch):
    _seed_workflow(recovery_postgres)
    adapter = _adapter(recovery_postgres)
    archive = tmp_path / "session-readback.zip"
    recovery.backup_workflow_chain(
        archive, database=adapter, source_store=FakeBlobStore({SOURCE_LOCATOR: SOURCE_BYTES}),
    )
    export = adapter.export_state
    sessions = export()["workflow_tables"]["sessions"]
    assert sessions and sessions[0]["revoked_at"] is None
    _install_schema(recovery_postgres.dsn)

    def wrong_readback(**kwargs):
        if kwargs:
            return export(**kwargs)
        snapshot = export()
        snapshot["workflow_tables"]["sessions"] = sessions
        return snapshot

    monkeypatch.setattr(adapter, "export_state", wrong_readback)
    with pytest.raises(PublicationChainRecoveryError, match="workflow_tables_restore_roundtrip_mismatch"):
        recovery.restore_workflow_chain(archive, database=adapter, source_store=FakeBlobStore())


@pytest.mark.parametrize("fault", ["missing", "extra"])
def test_restore_validates_session_columns_before_filtering(recovery_postgres, fault):
    _seed_workflow(recovery_postgres)
    adapter = _adapter(recovery_postgres)
    state = adapter.export_state()
    row = state["workflow_tables"]["sessions"][0]
    if fault == "missing":
        del row["revoked_at"]
    else:
        row["unexpected"] = True
    _install_schema(recovery_postgres.dsn)
    with pytest.raises(PublicationChainRecoveryError, match="workflow_session_columns_invalid"):
        adapter.restore_state(state)
    adapter.assert_empty()


def test_restore_validates_unrevoked_session_expiry_before_discarding_it(recovery_postgres):
    _seed_workflow(recovery_postgres)
    adapter = _adapter(recovery_postgres)
    state = adapter.export_state()
    row = state["workflow_tables"]["sessions"][0]
    assert row["revoked_at"] is None
    row["expires_at"] = row["created_at"]
    _install_schema(recovery_postgres.dsn)
    with pytest.raises(PublicationChainRecoveryError, match="workflow_database_restore_failed"):
        adapter.restore_state(state)
    adapter.assert_empty()


def test_interrupted_recovery_suspension_rolls_back_revocation_and_audit(recovery_postgres, monkeypatch):
    item = _provision(PostgresApiAccessStore(recovery_postgres), name="Interrupted")
    adapter = _adapter(recovery_postgres)
    snapshot = adapter.export_state()
    _install_schema(recovery_postgres.dsn)
    original = PostgresApiAccessStore._audit
    written = []

    def interrupted(con, **event):
        original(con, **event)
        written.append(event["event_type"])
        if event["event_type"] == "application.suspended":
            raise RuntimeError("interrupted audit")

    monkeypatch.setattr(PostgresApiAccessStore, "_audit", staticmethod(interrupted))
    with pytest.raises(PublicationChainRecoveryError, match="workflow_database_restore_failed"):
        adapter.restore_state(snapshot)
    assert written == ["credential.revoked", "application.suspended"]
    adapter.assert_empty()
    assert PostgresApiAccessStore(recovery_postgres).authenticate(item.credential) is None


def test_repeated_recovery_preserves_retired_and_suspended_apps_and_all_revocations(recovery_postgres):
    access = PostgresApiAccessStore(recovery_postgres)
    adapter = _adapter(recovery_postgres)
    for state in ("SUSPENDED", "RETIRED"):
        item = _provision(access, name=state)
        scope = dict(actor_id="publisher-test", tenant_id=item.tenant_id, application_id=item.application_id)
        access.issue_credential(**scope)
        access.set_application_state(**scope, expected_version=1, target_state=state)
    snapshot = adapter.export_state()
    _install_schema(recovery_postgres.dsn)
    adapter.restore_state(snapshot)
    first = adapter.export_state()
    assert_restored_access(snapshot, first)
    _install_schema(recovery_postgres.dsn)
    adapter.restore_state(first)
    assert adapter.export_state()["api_access_tables"] == first["api_access_tables"]


def test_missing_recovery_audit_prevents_commit(recovery_postgres, monkeypatch):
    _provision(PostgresApiAccessStore(recovery_postgres), name="Missing audit")
    adapter = _adapter(recovery_postgres)
    snapshot = adapter.export_state()
    _install_schema(recovery_postgres.dsn)
    monkeypatch.setattr(PostgresApiAccessStore, "_audit", staticmethod(lambda con, **event: None))
    with pytest.raises(PublicationChainRecoveryError, match="api_access_tables_restore_roundtrip_mismatch"):
        adapter.restore_state(snapshot)
    adapter.assert_empty()
