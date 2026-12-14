"""Explicit source preparation and passage reads across a PostgreSQL restart.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from contextlib import contextmanager

import pytest

from src.console_error import ConsoleError
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_review_source_records_v1 import source_records


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_authorized_pin_rollback_and_passage_after_restart(tmp_path, production_console, monkeypatch, azure):
    source = ImmutableBlobFixture()

    def start(**kwargs):
        return production_console(azure=azure, immutable_source_store=source, **kwargs)

    console, envelope, _, _, _ = source_records(tmp_path, start)
    sid = envelope["snapshot_id"]
    actor = envelope["uploader_account_id"]
    revision = console.objects_revision(sid)
    rows = console.snapshot_objects(sid)
    oid = next(row["object_id"] for row in rows if row["object_type"] != "document")
    passage = dict(snapshot_id=sid, object_id=oid)
    original = console.open_source_passage(**passage)
    assert "Interventie A" in original["passage"]
    outsider = console.create_account(username="outside", password="fixture-only", roles=("reviewer",))
    events = console.workflow_review_store.read_events()

    def reference(owner):
        with owner.workflow_document_store._connect() as con:
            return con.execute("SELECT review_source_ref FROM workflow.documents WHERE snapshot_id=%s",
                               (sid,)).fetchone()["review_source_ref"]

    with pytest.raises(ConsoleError, match="reviewer_not_named_on_snapshot"):
        console.prepare_review_source_views(actor_id=outsider["account_id"], snapshot_id=sid, expected_revision=revision)
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        console.prepare_review_source_views(actor_id=actor, snapshot_id=sid, expected_revision="stale")
    assert reference(console) is None
    transaction = console._reprocessing_transaction

    @contextmanager
    def interrupt(snapshot_id):
        with transaction(snapshot_id):
            yield
            assert reference(console) is not None
            raise RuntimeError("interrupted source pin")

    command = dict(actor_id=actor, snapshot_id=sid, expected_revision=revision)
    with monkeypatch.context() as patch:
        patch.setattr(console, "_reprocessing_transaction", interrupt)
        with pytest.raises(RuntimeError, match="interrupted source pin"):
            console.prepare_review_source_views(**command)
    assert reference(console) is None
    pinned = console.prepare_review_source_views(**command)
    restarted = start(root=tmp_path / "restart")
    assert reference(restarted) == pinned
    assert restarted.open_source_passage(**passage) == original
    assert restarted.review_source_fragments(sid) is not None
    assert restarted.objects_revision(sid) == revision
    assert restarted.snapshot_objects(sid) == rows
    assert restarted.workflow_review_store.read_events() == events
