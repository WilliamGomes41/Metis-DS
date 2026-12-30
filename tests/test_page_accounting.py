"""Status and page accounting across a PostgreSQL restart.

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
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_docling_contract_v1 import _unresolved_pdf


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_accounting_is_atomic_and_authorized(tmp_path, production_console, monkeypatch, azure):
    source = ImmutableBlobFixture()

    def start(**kwargs):
        return production_console(azure=azure, immutable_source_store=source, **kwargs)

    create, sid, _, _, reviewer, outsider = _unresolved_pdf(tmp_path, monkeypatch, start)
    console = create()
    actor = reviewer["account_id"]
    with pytest.raises(ConsoleError, match="reviewer_not_named_on_snapshot"):
        console.processing_status(sid, actor_id=outsider["account_id"])
    status = console.processing_status(sid, actor_id=actor)
    assert status["state"] == "failed"
    events = console.workflow_review_store.read_events()
    command = dict(snapshot_id=sid, page=2, category="colofon_of_copyright",
                   note="Alleen copyrighttekst, geen kennis.")
    with pytest.raises(ConsoleError, match="reviewer_not_named_on_snapshot"):
        console.account_source_page(actor_id=outsider["account_id"], **command)
    commit = console._commit_prepared_store

    def interrupt(**kwargs):
        commit(**kwargs)
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(console, "_commit_prepared_store", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            console.account_source_page(actor_id=actor, **command)
    restarted = create()
    assert not restarted._envelope(sid).get("source_page_accountings")
    assert restarted.workflow_review_store.read_events() == events
    row = restarted.account_source_page(actor_id=actor, **command)
    final = create()
    envelope = final._processing_history_envelope(sid)
    assert envelope["source_page_accountings"] == [row]
    assert row["source_sha256"] == envelope["sha256"]
    assert row["actor_id"] == actor
    assert row["attempt_id"] == envelope["processing_attempts"][-1]["attempt_id"]
    with pytest.raises(ConsoleError, match="already_recorded"):
        final.account_source_page(actor_id=actor, **command)
