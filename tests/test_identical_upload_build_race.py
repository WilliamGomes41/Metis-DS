"""Een identieke gelijktijdige upload start geen tweede bouwopdracht (#main-rood na #1283).

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.test_explicit_review_policy import policy
from tests.test_v225_beslisboom_path import _accounts, _console, _ingest_boom


def test_identical_upload_while_first_build_runs_reuses_the_snapshot(tmp_path, *, production_console, monkeypatch):
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    started = []
    execute = console.execute_source_selection

    def first_build_still_running(**kwargs):
        # De eerste upload heeft zijn bouwopdracht gereserveerd maar nog niet uitgevoerd.
        started.append(kwargs["attempt"])

    monkeypatch.setattr(console, "execute_source_selection", first_build_still_running)
    upload = {"command_id": "identical-upload", "named_reviewers": [], "review_policy": policy(accounts)}
    first = _ingest_boom(console, accounts, **upload)["snapshot_id"]
    assert len(started) == 1
    second = _ingest_boom(console, accounts, **upload)["snapshot_id"]
    assert second == first
    assert len(started) == 1, "De tweede identieke upload mag geen eigen bouwopdracht starten"
    monkeypatch.setattr(console, "execute_source_selection", execute)
    assert len(console.list_envelopes()) == 1
