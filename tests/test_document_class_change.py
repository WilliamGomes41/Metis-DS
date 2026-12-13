"""Atomic document reclassification with verified source bytes.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest

from src.console_error import ConsoleError
from tests.semantic_fixture_support import bind_fixture_selections
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_v226_klasse_wijzigen import _accounts, _ingest_richtlijn


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_class_change_rollback_and_retry(production_console, tmp_path, monkeypatch, azure):
    source = ImmutableBlobFixture()

    def start(root):
        return production_console(root=tmp_path / root, azure=azure, immutable_source_store=source,
                                  processing_binder=bind_fixture_selections)

    console = start("before")
    accounts = _accounts(console)
    original = _ingest_richtlijn(console, accounts)
    sid = original["snapshot_id"]
    reviewer = accounts["reviewer"]["account_id"]
    change = dict(snapshot_id=sid, new_class="artikel")
    rows = console.snapshot_objects(sid, include_blocked=True)
    events = console.workflow_review_store.read_events()
    bindings = console.object_review_bindings(sid)
    with pytest.raises(ConsoleError, match="reviewer_role_required"):
        console.promote_class(actor_id=accounts["publisher"]["account_id"], **change)

    with monkeypatch.context() as patch:
        patch.setattr(console, "objects_revision", lambda snapshot_id: "concurrent-revision")
        with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
            console.promote_class(actor_id=reviewer, **change)

    commit = console._commit_prepared_store

    def interrupt(**kwargs):
        record = kwargs["ledger_fn"]

        def after_audit():
            record()
            raise RuntimeError("interrupted class change")

        commit(**{**kwargs, "ledger_fn": after_audit})

    with monkeypatch.context() as patch:
        patch.setattr(console, "_commit_prepared_store", interrupt)
        with pytest.raises(RuntimeError, match="interrupted class change"):
            console.promote_class(actor_id=reviewer, **change)

    retry = start("retry")
    assert retry._envelope(sid)["class"] == original["class"]
    assert retry.snapshot_objects(sid, include_blocked=True) == rows
    assert retry.object_review_bindings(sid) == bindings
    assert retry.workflow_review_store.read_events() == events
    changed = retry.promote_class(actor_id=reviewer, **change)
    assert changed["sha256"] == original["sha256"]

    restarted = start("after")
    assert restarted._envelope(sid)["class"] == "artikel"
    current = restarted.snapshot_objects(sid)
    assert current and all(row["governance"]["validation_status"] == "needs_review" for row in current)
    changes = [e for e in restarted.workflow_review_store.read_events()
               if e["event_type"] == "document_class_changed" and e["object_id"] == sid]
    assert len(changes) == 1
    assert changes[0]["details"]["actor_id"] == reviewer
