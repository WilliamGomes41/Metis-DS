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
from src.ingest.document_registration_v1 import PROCESSING_NOT_STARTED
from src.vorming.decision_tree_contract_v1 import ANNOTATION_ROUTE
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_bounded_processing_lifecycle import command as upload_command
from tests.test_explicit_review_policy import policy
from tests.test_v225_beslisboom_path import _accounts, _boom_freeze_bytes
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


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
@pytest.mark.parametrize("storage", ["legacy", "v1"])
def test_direct_tree_ingest_only_registers_until_annotation(production_console, tmp_path, monkeypatch, azure, storage):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", storage)
    if storage == "v1":
        monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
    source = MemorySourceStore()
    console = production_console(root=tmp_path, azure=azure, immutable_source_store=source)
    accounts = _accounts(console)
    data = _boom_freeze_bytes()
    command = dict(
        actor_id=accounts["researcher"]["account_id"], command_id="tree-once",
        filename="tree.json", data=data, content_type="application/json",
        ingest_kind="new", title="Beslisboom", version="1.0", date="01-04-2025",
        live_url="", class_="beslisboom", family="valrisico",
        named_reviewers=[], review_policy=policy(accounts),
    )

    def unexpected_processing(*args, **kwargs):
        pytest.fail("Tree receipt must wait for an explicit annotation command")

    for name in ("reserve_source_selection", "execute_source_selection", "_fragments_and_spec"):
        monkeypatch.setattr(console, name, unexpected_processing)
    receipt = console.ingest(**command)
    sid = receipt["snapshot_id"]
    assert receipt["processing_blocker"] == PROCESSING_NOT_STARTED
    assert receipt["received_source"]["formation_route"] == ANNOTATION_ROUTE
    assert receipt["date"] == "2025-04-01"
    assert console.receive_source(**command)["snapshot_id"] == sid
    assert not console.snapshot_objects(sid, include_blocked=True)
    assert not console._envelope(sid).get("processing_attempts")
    assert list(source.blobs.values()) == [data]


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_operational_retry_does_not_repeat_processing(production_console, tmp_path, monkeypatch, azure):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", "v1")
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
    source = MemorySourceStore()

    def start(root):
        return production_console(root=tmp_path / root, azure=azure, immutable_source_store=source,
                                  processing_binder=bind_fixture_selections)

    console = start("first")
    accounts = _accounts(console)
    command = upload_command(accounts["researcher"]["account_id"], accounts["reviewer"]["account_id"])
    sid = console.ingest(**command)["snapshot_id"]
    assert console.snapshot_objects(sid)
    revision = console.objects_revision(sid)

    def unexpected_retry(*args, **kwargs):
        pytest.fail("A replay must not start another processing attempt")

    restarted = start("second")
    monkeypatch.setattr(restarted, "reserve_source_selection", unexpected_retry)
    monkeypatch.setattr(restarted, "execute_source_selection", unexpected_retry)
    assert restarted.ingest(**command)["snapshot_id"] == sid
    assert restarted.objects_revision(sid) == revision
