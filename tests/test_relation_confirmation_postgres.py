"""Relation changes must preserve revision, approval and transaction boundaries.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest

from src.console_error import ConsoleError
from tests.production_support import production_application
from tests.test_human_annotation_review_postgres import approve
from tests.test_publish_knowledge_object_postgres import _build_case


pytestmark = [
    pytest.mark.release_control_scope_belofte, pytest.mark.release_control_opslag,
    pytest.mark.release_control_toegang, pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop, pytest.mark.release_control_releasebewijs,
]


def _state(console, sid):
    return (
        console.snapshot_objects(sid),
        console.objects_revision(sid),
        console.workflow_review_store.read_bindings()[sid],
        console.workflow_review_store.read_events(),
    )


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_parent_confirmation_is_atomic_and_invalidates_both_approvals(
    production_console, tmp_path, monkeypatch, azure,
):
    console, sid, parent, child, publisher, reviewer, settings, _ = _build_case(
        production_console, tmp_path, azure=azure,
    )
    pid, cid = parent["object_id"], child["object_id"]
    approve(console, sid, cid, reviewer)
    other = console.create_account("unassigned", "unassigned-test-password", roles=("reviewer",))
    before = _state(console, sid)
    assert {pid, cid} <= {b["object_id"] for b in before[2] if b["valid"]}

    def confirm(actor=reviewer, revision=before[1]):
        return console.confirm_relations(
            actor_id=actor, snapshot_id=sid, object_id=pid, expected_revision=revision,
            relations=[{"relation_type": "parent", "target_object_id": cid}],
        )

    with pytest.raises(ConsoleError, match="reviewer_role_required"):
        confirm(actor=publisher)
    with pytest.raises(ConsoleError, match="reviewer_not_named_on_snapshot"):
        confirm(actor=other["account_id"])
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        confirm(revision="stale")
    assert _state(console, sid) == before

    write = console._write_prepared_document_state

    def fail_after_write(**kwargs):
        write(**kwargs)
        raise RuntimeError("interrupted relation confirmation")

    with monkeypatch.context() as patch:
        patch.setattr(console, "_write_prepared_document_state", fail_after_write)
        with pytest.raises(RuntimeError, match="interrupted relation confirmation"):
            confirm()
    assert _state(console, sid) == before

    confirmed = confirm()
    after = _state(console, sid)
    current = {row["object_id"]: row for row in after[0]}
    assert after[1] != before[1]
    assert current[pid]["object_version"] == confirmed["object_version"]
    assert current[cid]["parent_object_id"] == pid
    for row in before[0]:
        if row["object_id"] in (pid, cid):
            assert current[row["object_id"]]["object_version"] != row["object_version"]
    assert {pid, cid} <= {b["object_id"] for b in after[2]}
    assert not any(b["valid"] for b in after[2] if b["object_id"] in (pid, cid))

    restarted = production_application(
        console.root, console.workflow_document_store.config, environment=settings, azure=azure,
        processing_binder=console._metis_test_processing_binder,
        immutable_source_store=console.immutable_source_store,
    ).state.operations_kernel
    assert _state(restarted, sid) == after
