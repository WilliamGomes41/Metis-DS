"""The receipt is not an authoritative processing outcome.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest
from fastapi.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from tests.test_availability_repair import accounts, bind, login, state, upload
from tests.test_review_formation_problems import execute


@pytest.mark.parametrize("layout", ["v1", "legacy"])
def test_task_failure_replaces_receipt_status(tmp_path, production_console, production_app, monkeypatch, layout):
    from tests.historical_receipt_support import historical_receipt
    if layout == "legacy":
        historical_receipt(monkeypatch, tasks=True)
    console = state(tmp_path, production_console=production_console)
    author, reviewer = accounts(console)

    def unavailable(*args):
        raise ConsoleError("pre_review_llm_provider_unavailable", "private-provider-response")

    bind(console, unavailable)
    with TestClient(production_app(console), base_url="https://testserver") as client:
        login(client)
        assert upload(client, reviewer).status_code == 303
        assert "Status: </span>nog niet gestart</span>" in client.get("/tree").text
        card, = console.list_document_cards()
        sid = card["snapshot_id"]
        with pytest.raises(ConsoleError, match="pre_review_llm_provider_unavailable"):
            execute(console, sid, author, "first")

    restarted = state(tmp_path, production_console=production_console)
    store = restarted.workflow_document_store
    summary, = store.list_document_summaries()
    assert summary["latest_processing_state"] == "failed"
    assert ("_document_inputs" in store.get_envelope(sid)) == (layout == "v1")
    before = restarted._processing_history_envelope(sid)
    assert before["processing_attempts"][-1]["error_code"] == "pre_review_llm_provider_unavailable"
    with TestClient(production_app(restarted), base_url="https://testserver") as client:
        login(client)
        page = client.get("/tree")
        assert page.status_code == 200
        assert "Status: </span>vastgelopen</span>" in page.text
        assert "nog niet gestart" not in page.text
        assert "private-provider-response" not in page.text
    assert restarted._processing_history_envelope(sid) == before


@pytest.mark.parametrize("layout", ["v1", "legacy", "unleased"])
def test_expired_receipt_uses_latest_attempt_after_restart(tmp_path, production_console, monkeypatch, layout):
    from datetime import datetime, timedelta

    from src.vorming.source_processing_dispatch_v1 import pending
    from tests.test_azure_source_processing import reserve
    from tests.test_source_dispatch_hardening import receive

    if layout == "legacy":
        from tests.historical_receipt_support import historical_receipt
        historical_receipt(monkeypatch, tasks=True)
    console = state(tmp_path, production_console=production_console)
    calls = []
    author, reviewer = accounts(console)
    if layout == "v1":
        bind(console, lambda *args: calls.append(args))
    else:
        from src.vorming.pre_review_semantic_v1 import bind_pre_review_semantic_processing
        bind_pre_review_semantic_processing(console, environ={
            "METIS_PASSAGE_FORMATION_MODE": "semantic-source-bound-v1",
            "METIS_LLM_API_KEY": "fixture", "METIS_LLM_MODEL": "fixture"},
            post_json=lambda *args: pytest.fail("unexpected provider call"))
    sid = receive(console, author, reviewer, "expiry-restart")
    attempt, _ = reserve(console, author, sid)
    assert (attempt["dispatch"]["version"] == "source-dispatch-v1") == (layout != "v1")
    future = datetime.fromisoformat(attempt["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr("src.vorming.source_processing_dispatch_v1.now", lambda: future)
    monkeypatch.setattr("src.vorming.processing_retry_v1.now", lambda: future)
    assert pending(console) == []
    restarted = state(tmp_path, production_console=production_console)
    expected = "failed" if layout == "v1" else "interrupted"
    store = restarted.workflow_document_store
    assert store.list_document_summaries()[0]["latest_processing_state"] == expected
    card, = store.list_document_cards([sid])
    assert "processing_blocker" not in card
    assert "processing_attempts" not in card and "receipt_attempt_state" not in card
    assert calls == []
