"""Availability of the prior document when successor comparison fails.

# release-control-evidence: beschikbaarheid
"""
import pytest

from src.ingest import initial_formation_v1
from tests.test_operations_console_mvp import HTML_FIXTURE, _accounts, _console, _ingest_html


def test_failed_comparison_preserves_previous_document_after_restart(tmp_path, production_console, monkeypatch):
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    first = _ingest_html(console, accounts)
    original = console.snapshot_objects(first["snapshot_id"])

    def fail_comparison(previous, current):
        assert previous == original
        raise RuntimeError("comparison failed")

    monkeypatch.setattr(initial_formation_v1, "diff_objects", fail_comparison)
    with pytest.raises(RuntimeError, match="comparison failed"):
        console.ingest(
            actor_id=accounts["researcher"]["account_id"], filename="continentie-v2.html",
            data=HTML_FIXTURE.read_bytes() + b"\n", content_type="text/html",
            ingest_kind="new_version", title="Continentie fixture", version="2.0",
            date="2026-01-01", live_url="https://example.test/continentie",
            class_="richtlijn", family="continentie",
            named_reviewers=[accounts["reviewer"]["account_id"]],
            replaces_snapshot_id=first["snapshot_id"],
        )

    restarted = _console(tmp_path, production_console=production_console)
    live = restarted.live_snapshot(family="continentie", class_="richtlijn")
    assert live["snapshot_id"] == first["snapshot_id"]
    assert restarted.snapshot_objects(live["snapshot_id"]) == original
