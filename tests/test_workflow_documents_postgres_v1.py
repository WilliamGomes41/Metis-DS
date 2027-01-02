"""Workflow document-store migration regressions.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.workflows import workflow_documents_postgres_v1 as documents
from src.workflows.workflow_documents_cutover_v1 import PostgresWorkflowDocumentRuntimeStore
from src.workflows.workflow_documents_postgres_v1 import (
    PostgresWorkflowDocumentStore,
    json_text,
)

ROOT = Path(__file__).resolve().parents[1]


def test_workflow_json_preserves_exact_replay_format() -> None:
    value = {"z": [True, None, 2.5], "a": "café 💡"}
    expected = '{"a":"café 💡","z":[true,null,2.5]}'
    assert json_text(value) == expected
    assert json_text(dict(reversed(value.items()))) == expected
    assert json_text({"z": {"b": [], "a": {}}, "a": "  x  y\n"}) == '{"a":"  x  y\\n","z":{"a":{},"b":[]}}'
    assert json_text("") == '""'


def test_document_store_is_not_wired_into_console_yet() -> None:
    """Only direct wiring in the ASGI entrypoint is excluded. Runtime stores extend this store."""
    text = (ROOT / "src" / "console_asgi.py").read_text(encoding="utf-8")
    assert "workflow_documents_postgres_v1" not in text


def _assert_blocked(tmp_path: Path, script: str, *, confirmed: bool = False) -> None:
    runtime = tmp_path / "private-runtime"
    runtime.mkdir()
    args = ["--runtime", str(runtime)]
    if confirmed:
        args.extend(["--execute", "--confirm-runtime", str(runtime)])
    probe = """
import runpy, sys
sys.argv = sys.argv[1:]
runtime = sys.argv[2]
def reject_access(event, args):
    if event == "socket.connect" or (event in {"open", "os.listdir", "os.scandir"} and
                                     str(args[0]).startswith(runtime)):
        raise AssertionError(event)
sys.addaudithook(reject_access)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", probe, str(ROOT / "scripts" / script), *args],
        cwd=tmp_path, env={}, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2, result.stderr
    assert str(runtime) not in result.stdout + result.stderr
    response = json.loads(result.stdout)
    assert response["status"] == "BLOCKED"
    assert response["error"] == "legacy_document_import_retired"
    assert "1/1" in response["message"] and "upload" in response["message"].lower()
    assert not list(runtime.iterdir())


def test_migration_cli_is_explicit_not_startup_side_effect(tmp_path: Path) -> None:
    _assert_blocked(tmp_path, "migrate_workflow_documents_postgres.py")


def test_preparation_cli_stops_before_access(tmp_path: Path) -> None:
    _assert_blocked(tmp_path, "prepare_workflow_document_cutover.py")


@pytest.mark.parametrize("confirmed", [False, True], ids=["plan", "confirmed"])
def test_combined_import_stops_before_access(tmp_path: Path, confirmed: bool) -> None:
    _assert_blocked(tmp_path, "migrate_workflow_cutover_postgres.py", confirmed=confirmed)


def test_retired_document_import_is_unavailable() -> None:
    from scripts import migrate_workflow_cutover_postgres

    assert not hasattr(migrate_workflow_cutover_postgres, "execute")
    assert not hasattr(documents, "_read_legacy_runtime")
    assert not hasattr(PostgresWorkflowDocumentStore, "_normalized_database_document")
    assert not hasattr(PostgresWorkflowDocumentStore, "create_document_bundle")
    assert not hasattr(PostgresWorkflowDocumentStore, "get_document")
    assert not hasattr(PostgresWorkflowDocumentStore, "migrate_legacy_runtime")
    assert not hasattr(PostgresWorkflowDocumentRuntimeStore, "prepare_legacy_cutover")
