"""Contract probes for MET-294, exercised through the production read boundaries.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from types import SimpleNamespace

import pytest

from src.console_error import ConsoleError
from src.console_read_operations_v1 import (
    read_current_document_objects, read_review_versions, review_command_heads,
)
from src.review.review_passage_read_v1 import read_review_bindings
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from tests.ko_review_fixture_support import affirmative_assessment
from tests.test_closed_review_loop_v1 import _system
from tests.test_console_navigation_performance import NavigationProbe
from tests.test_vsa_review_workboard_v1 import _QueueConsole, _obj


def check_bindings(reader, sid, objects):
    current = read_review_bindings(reader, sid)
    assert current and all(row["valid"] for row in current)
    assert read_review_bindings(reader, sid, objects=objects) == current
    assert read_review_bindings(reader, sid, objects=[]) == [
        {**row, "valid": False} for row in current
    ]
    assert read_review_bindings(reader, sid) == current


def test_navigation_reader():
    probe = NavigationProbe(count=1, documents=1)
    sid = next(iter(probe.objects))
    assert read_review_bindings(probe, sid) == []
    probe.approve("reviewer-1")
    check_bindings(probe, sid, probe.objects[sid])


def test_workboard_reader():
    assert read_review_bindings(_QueueConsole([]), "sid") == []
    rows = [_obj("approved", "recommendation", validation_status="approved")]
    check_bindings(_QueueConsole(rows), "sid", rows)


def test_production_reader(tmp_path, production_console):
    console, _, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    assert read_review_bindings(console, sid) == []
    console.batch_review_normal_risk(
        actor_id=reviewer["account_id"], snapshot_id=sid, object_ids=ids[:2],
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    rows = console.snapshot_objects(sid)
    check_bindings(console, sid, rows)
    check_documents(console.workflow_document_store, sid, rows)


def test_binding_contract_rejects_missing_or_incompatible_reader():
    with pytest.raises(ConsoleError, match="workflow_review_unavailable"):
        read_review_bindings(object(), "sid")
    legacy = SimpleNamespace(object_review_bindings=lambda sid: [])
    with pytest.raises(TypeError):
        read_review_bindings(legacy, "sid", objects=[])


def check_documents(store, sid, rows):
    def identities(items):
        assert isinstance(items, list)
        return sorted((row["object_id"], row["object_version"]) for row in items)

    expected = identities(rows)
    oid, version = expected[0]
    assert identities(read_current_document_objects(store, sid)) == expected
    assert identities(review_command_heads(store, sid, [oid])) == [(oid, version)]
    assert identities(read_review_versions(store, sid, [(oid, version)])) == [(oid, version)]
    assert review_command_heads(store, sid, []) == []
    assert read_review_versions(store, sid, []) == []
    assert read_review_versions(store, sid, [(oid, "missing-version")]) == []


def test_document_double():
    rows = [{"object_id": oid, "object_version": "1"} for oid in ("a", "b")]
    store = SimpleNamespace(
        current_document_objects=lambda sid: rows,
        review_command_current_heads=lambda sid, ids: [r for r in rows if r["object_id"] in ids],
        review_command_versions=lambda sid, keys: [
            r for r in rows if (r["object_id"], r["object_version"]) in keys
        ],
    )
    check_documents(store, "sid", rows)


@pytest.mark.parametrize("read, method, args", [
    (read_current_document_objects, "current_document_objects", ()),
    (review_command_heads, "review_command_current_heads", (["a"],)),
    (read_review_versions, "review_command_versions", ([("a", "1")],)),
])
def test_document_failures_are_distinct(read, method, args):
    with pytest.raises(ConsoleError, match="workflow_document_unavailable"):
        read(object(), "sid", *args)
    with pytest.raises(TypeError):
        read(SimpleNamespace(**{method: lambda: []}), "sid", *args)

    def fail(*args):
        raise failure

    store = SimpleNamespace(**{method: fail})
    failure = WorkflowDocumentStoreError("offline")
    with pytest.raises(ConsoleError, match="workflow_document_unavailable") as caught:
        read(store, "sid", *args)
    assert caught.value.__cause__ is failure
    failure = AttributeError("internal")
    with pytest.raises(AttributeError) as caught:
        read(store, "sid", *args)
    assert caught.value is failure
