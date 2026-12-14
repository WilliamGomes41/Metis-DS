"""Ingest, review and publication on both PostgreSQL production compositions.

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
from tests.production_support import restart_production
from tests.test_console_publication_c5 import _ready_console


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_only_reviewed_selection_survives_publication_and_restart(tmp_path, production_console, azure):
    def start(**kwargs):
        return production_console(azure=azure, **kwargs)

    console, accounts, receipt, source = _ready_console(tmp_path, production_console=start)
    sid = receipt["snapshot_id"]
    reviewer = accounts["reviewer"]["account_id"]
    publisher = accounts["publisher"]["account_id"]
    query = dict(family=receipt["family"], asked_class=receipt["class"])
    selected = console.select_for_question(**query)
    assert len(selected) == 1
    assert selected[0]["sha256"] == receipt["sha256"]
    assert console.waiting_task_counts(reviewer)["review"] == 0
    revision = console.objects_revision(sid)
    audit = console.workflow_review_store.read_events()
    assert audit

    with pytest.raises(ConsoleError) as denied:
        console.publish(actor_id=reviewer, snapshot_id=sid)
    assert denied.value.code == "publisher_role_required"
    locator = receipt["immutable_storage_locator"]
    original = source.blobs[locator]
    source.blobs[locator] = b"changed after review"
    check = console.consider_publish(actor_id=publisher, snapshot_id=sid)
    assert not check["publish_allowed"]
    assert "g2_source_checksum_mismatch" in check["blockers"]
    assert console.canonical_publication_store.release_for_snapshot(sid) is None
    assert console.objects_revision(sid) == revision
    assert console.workflow_review_store.read_events() == audit

    source.blobs[locator] = original
    ready = restart_production(console)
    assert ready.consider_publish(actor_id=publisher, snapshot_id=sid)["publish_allowed"]
    result = ready.publish(actor_id=publisher, snapshot_id=sid)
    assert result["status"] == "PASS"

    fresh = restart_production(ready)
    release = fresh.canonical_publication_store.release_for_snapshot(sid)
    assert release["release_id"] == result["release_id"] == fresh._envelope(sid)["release_id"]
    assert release["source_sha256"] == receipt["sha256"]
    assert [item["object_id"] for item in release["objects"]] == [selected[0]["object_id"]]
    assert fresh.snapshot_is_published(sid)
    assert fresh.waiting_task_counts(publisher)["publish"] == 0
    assert fresh.select_for_question(**query) == selected
