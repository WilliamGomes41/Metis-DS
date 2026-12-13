"""Atomic activation of the first processing attempt on both production consoles.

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


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
@pytest.mark.parametrize("interrupt", [False, True], ids=["success", "rollback"])
def test_initial_activation_after_restart(production_console, tmp_path, monkeypatch, azure, interrupt):
    source = ImmutableBlobFixture()
    calls = []

    def start(root):
        console = production_console(root=tmp_path / root, azure=azure, immutable_source_store=source,
                                     processing_binder=bind_fixture_selections)
        prepare = console._fragments_and_spec

        def counted(*args, **kwargs):
            calls.append(1)
            return prepare(*args, **kwargs)

        monkeypatch.setattr(console, "_fragments_and_spec", counted)
        return console

    console = start("first")
    author, reviewer = accounts(console)
    upload = command(author, reviewer)
    before = console.workflow_review_store.read_events()
    if interrupt:
        write = console._write_prepared_document_state
        def fail_activation(**kwargs):
            write(**kwargs)
            if kwargs.get("objects") and kwargs["objects"][1]:
                raise RuntimeError("activation interrupted")
        monkeypatch.setattr(console, "_write_prepared_document_state", fail_activation)
        with pytest.raises(RuntimeError, match="activation interrupted"):
            console.ingest(**upload)
    else:
        console.ingest(**upload)
    assert calls
    count = len(calls)
    restarted = start("second")
    sid = restarted.ingest(**upload)["snapshot_id"]
    assert len(calls) == count
    history = restarted._processing_history_envelope(sid)
    assert [a["state"] for a in history["processing_attempts"]] == ["failed" if interrupt else "succeeded"]
    assert bool(restarted.snapshot_objects(sid)) == (not interrupt)
    assert restarted.workflow_review_store.read_events() == before
