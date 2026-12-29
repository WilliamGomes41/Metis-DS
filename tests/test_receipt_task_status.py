"""The receipt is not an authoritative processing outcome.

# release-control-evidence: scope/belofte opslag concurrent stale recovery
# release-control-evidence: toegang beschikbaarheid kwaliteit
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
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", layout)
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", "v1")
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
