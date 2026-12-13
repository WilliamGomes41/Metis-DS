"""Unpublished deletion on both production consoles, including restart.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest

from tests.test_availability_repair import accounts
from tests.test_bounded_processing_lifecycle import command
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_azure_source_processing import ImmutableBlobFixture
from src.console_error import ConsoleError


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_unpublished_deletion_after_restart(production_console, tmp_path, monkeypatch, azure):
    source = ImmutableBlobFixture()
    removed = []

    def remove(locator):
        removed.append(locator)
        return bool(source.blobs.pop(locator))

    source.delete_verified = remove

    def start(root):
        return production_console(root=tmp_path / root, azure=azure, immutable_source_store=source,
                                  processing_binder=bind_fixture_selections)

    console = start("first")
    author, reviewer = accounts(console)
    upload = command(author, reviewer)
    sid = console.ingest(**upload)["snapshot_id"]
    envelope = console.workflow_document_store.get_envelope(sid)
    locator = envelope["immutable_storage_locator"]
    before = console.workflow_review_store.read_events()
    args = dict(snapshot_id=sid, confirmed=True, confirm_title=upload["title"])
    with pytest.raises(ConsoleError, match="unpublished_delete_not_permitted"):
        console.delete_unpublished_snapshot(actor_id=reviewer, **args)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit interrupted")

    with monkeypatch.context() as patch:
        patch.setattr("src.ingest.unpublished_deletion_v1.append_event", fail_audit)
        with pytest.raises(RuntimeError, match="audit interrupted"):
            console.delete_unpublished_snapshot(actor_id=author, **args)

    retry = start("retry")
    assert retry.workflow_document_store.get_envelope(sid) == envelope
    assert retry.workflow_review_store.read_events() == before
    assert removed == []
    assert source.blobs[locator] == upload["data"]
    result = retry.delete_unpublished_snapshot(actor_id=author, **args)
    assert result["deleted"] and result["freeze_bytes_removed"]
    assert result["g2"] == "BLOCKED"
    assert result["capture_is_publication"] is False
    assert removed == [locator]
    restarted = start("after")
    assert restarted.workflow_document_store.get_envelope(sid) is None
    events = [row for row in restarted.workflow_review_store.read_events()
              if row["event_type"] == "unpublished_snapshot_deleted" and row["object_id"] == sid]
    assert len(events) == 1
    assert events[0]["details"]["actor_id"] == author
