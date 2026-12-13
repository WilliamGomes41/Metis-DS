"""One durable document per upload command, including an uncertain commit.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from hashlib import sha256

import pytest

from src.console_error import ConsoleError
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
@pytest.mark.parametrize("committed", [False, True], ids=["rollback", "lost_ack"])
def test_registration_retry_after_interrupted_write(production_console, tmp_path, monkeypatch, azure, committed):
    source = MemorySourceStore()

    def start(root):
        return production_console(root=tmp_path / root, azure=azure, immutable_source_store=source)

    console = start("first")
    author = console.create_account("author", "fixture-author-only", roles=("researcher",))
    reviewer = console.create_account("reviewer", "fixture-review-only", roles=("reviewer",))
    data = b"<html><body>Bron</body></html>"
    command = dict(
        actor_id=author["account_id"], named_reviewers=[reviewer["account_id"]],
        ingest_kind="new", title="Bron", version="1.0", date="2026-10-15", live_url="",
        class_="richtlijn", family="Broncontrole", command_id="register-once",
        data=data, filename="bron.html", content_type="text/html",
    )
    before = console.workflow_review_store.read_events()
    # Interrupt inside the transaction or after its successful return.
    method = "_commit_prepared_store" if committed else "_write_prepared_document_state"
    write = getattr(console, method)
    writes = []

    def interrupted(**kwargs):
        write(**kwargs)
        writes.append(kwargs["objects"][0])
        raise ConsoleError("registration_interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(console, method, interrupted)
        if committed:
            receipt = console.receive_source(**command)
            assert writes == [receipt["snapshot_id"]]
        else:
            with pytest.raises(ConsoleError, match="registration_interrupted"):
                console.receive_source(**command)
            assert len(writes) == 1
            assert console.list_document_cards() == []
    assert list(source.blobs.values()) == [data]

    restarted = start("second")
    receipt = restarted.receive_source(**command)
    sid = receipt["snapshot_id"]
    assert writes == [sid]
    assert receipt["sha256"] == sha256(data).hexdigest()
    assert receipt["processing_blocker"] == "source_selection_not_started"
    assert not receipt.get("processing_attempts")
    assert restarted.snapshot_objects(sid) == []
    assert restarted.receive_source(**command) == receipt
    with pytest.raises(ConsoleError, match="ingest_command_conflict"):
        restarted.receive_source(**{**command, "data": b"<html>Anders</html>"})
    assert list(source.blobs.values()) == [data]
    assert [row["snapshot_id"] for row in restarted.list_document_cards()] == [sid]
    assert restarted.workflow_review_store.read_events() == before
