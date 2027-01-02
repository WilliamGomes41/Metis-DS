"""Final local-authority removal regressions.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.document_admission_support import admit_test_document
import json
from pathlib import Path

import pytest

from scripts.migrate_workflow_remaining_postgres import _migrate_class_history
from src.operations_console_v1 import ConsoleError
from src.workflow_store_configuration import POSTGRES_STORE_SETTINGS, validate_workflow_store_configuration
from src.workflows.workflow_remaining_cutover_v1 import PostgresAuditRegistry
from tests.production_support import restart_production
from tests.test_publication_chain_recovery_v1 import FakeBlobStore
from tests.test_workflow_transaction_v1 import _envelope

ROOT = Path(__file__).resolve().parents[1]


class _FakeRemainingStore:
    def __init__(self) -> None:
        self.audits: dict[str, dict] = {}

    def list_audits(self):
        return sorted(self.audits.values(), key=lambda row: (row["created_at"], row["audit_id"]), reverse=True)

    def get_audit(self, audit_id):
        return self.audits.get(audit_id)

    def create_audit(self, record):
        if record["audit_id"] in self.audits:
            raise RuntimeError("duplicate")
        self.audits[record["audit_id"]] = dict(record)
        return dict(record)


def test_audit_registry_uses_shared_store_not_runtime_files() -> None:
    store = _FakeRemainingStore()
    registry = PostgresAuditRegistry(store)  # type: ignore[arg-type]
    created = registry.create(
        audit_type="experiment",
        title="Passage experiment",
        actor_id="acc-researcher",
        payload={"state": "setup"},
    )
    assert registry.get_audit(created["audit_id"]) == created
    assert registry.list_audits() == [created]



def _refused_partial_configurations(monkeypatch, setting):
    """#718/D6b: a retired selector never chooses a topology; PostgreSQL is always required."""
    assert setting in POSTGRES_STORE_SETTINGS
    monkeypatch.delenv("WEBSITE_SITE_NAME", raising=False)
    for name in (*POSTGRES_STORE_SETTINGS, "METIS_CANONICAL_DB_DSN", "METIS_CANONICAL_DB_HOST",
                 "METIS_CANONICAL_DB_NAME", "METIS_CANONICAL_DB_USER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(setting, "postgres")
    with pytest.raises(RuntimeError, match="^postgres_authority_configuration_required$"):
        validate_workflow_store_configuration()
    monkeypatch.setenv("METIS_CANONICAL_DB_DSN", "postgresql://unused.invalid/metis")
    for value in ("", "postgres"):
        monkeypatch.setenv(setting, value)
        validate_workflow_store_configuration()
    monkeypatch.setenv(setting, "file")
    with pytest.raises(RuntimeError, match="^unsupported_"):
        validate_workflow_store_configuration()
    asgi = (ROOT / "src" / "console_asgi.py").read_text(encoding="utf-8")
    assert "validate_workflow_store_configuration()" in asgi


def test_remaining_store_is_explicit_and_requires_previous_cutovers(monkeypatch) -> None:
    _refused_partial_configurations(monkeypatch, "METIS_WORKFLOW_REMAINING_STORE")
    source = (ROOT / "src" / "console_asgi.py").read_text(encoding="utf-8")
    assert "migrate_workflow_remaining_postgres" not in source


def test_class_history_and_publication_state_no_longer_depend_on_local_files() -> None:
    remaining_source = (ROOT / "src" / "workflows" / "workflow_remaining_cutover_v1.py").read_text(encoding="utf-8")
    document_source = (ROOT / "src" / "workflows" / "workflow_documents_cutover_v1.py").read_text(encoding="utf-8")
    # Class history is no longer written (cross-model changes use a successor);
    # recorded history stays readable from the envelope only.
    assert "_archive_prior_objects" not in remaining_source
    assert "workflow_class_history_cutover_not_prepared" in remaining_source
    assert "workflow_document_store.write_bundle(envelope=current)" in document_source
    assert "read_events(self._ledger_path)" in remaining_source


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_prior_object_history_survives_migration_and_restart(production_console, azure):
    console = production_console(azure=azure, immutable_source_store=FakeBlobStore() if azure else None)
    author = console.create_account(username="author", password=__name__, roles=("researcher",))
    reviewer = console.create_account(username="reviewer", password=__name__, roles=("reviewer",))
    snapshot_id = "snap-historical-class-changes"
    envelope = _envelope(snapshot_id, author["account_id"], reviewer["account_id"])
    first = {
        "reason": "document_class_changed", "from_class": "richtlijn", "to_class": "beslisboom",
        "changed_at": "2026-09-19T10:00:00Z", "object_count": 1, "object_ids": ["obj-1"],
        "history_file": "", "objects": [{"object_id": "obj-1", "object_version": "1.0"}],
    }
    second = {
        "reason": "document_class_changed", "from_class": "beslisboom", "to_class": "richtlijn",
        "changed_at": "2026-09-20T10:00:00Z", "object_count": 2, "object_ids": ["obj-B", "obj-A"],
        "history_file": "second.jsonl",
    }
    rows = [
        {"object_id": "obj-B", "object_version": "2.0", "content": {"clean_text": "Tweede versie."}},
        {"object_id": "obj-A", "object_version": "1.0", "provenance": {"source_fragments": [{"raw_object_id": "fragment-1"}]}},
    ]
    envelope["prior_processing_history"] = [first, second]
    documents = console.workflow_document_store
    admit_test_document(documents, envelope=envelope)
    archive = console.runtime / "class_change_history" / second["history_file"]
    archive.parent.mkdir(exist_ok=True)
    archive.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    with pytest.raises(ConsoleError, match="^workflow_class_history_cutover_not_prepared$"):
        console.prior_object_audit_history(snapshot_id)
    assert _migrate_class_history(console.runtime, documents) == 1
    archive.unlink()
    expected = [first, {**second, "history_file": "", "objects": rows}]
    restarted = restart_production(console)
    history = restarted.prior_object_audit_history(snapshot_id)
    assert history == expected
    history[1]["objects"][0]["content"].clear()
    assert restarted.prior_object_audit_history(snapshot_id) == expected


def test_pg_release_files_are_unused_and_not_recovery_sources() -> None:
    docs = (ROOT / "docs" / "RUNTIME_DATA_RECOVERY.md").read_text(encoding="utf-8")
    assert "release manifests" in docs.lower()
    assert "zonder runtime-bestanden" in docs.lower()
    assert "ongebruikt" in docs.lower()
    assert "geen workflow-authority" in docs.lower()
