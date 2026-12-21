"""One UTC decision time for first review, including approval evidence.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable recovery retry
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from datetime import datetime
from unittest.mock import patch

from src import utc_clock
from src.integrity_kernel import exact_review_snapshot_hash
from src.review import review_workflow_v3
from src.review.knowledge_path_v1 import content_reviewable
from src.review.knowledge_relation_review_v1 import relation_choice_value
from tests import test_d4_3_human_relation_confirmation as relations
from tests.production_support import restart_production
from tests.test_ko_transitions_postgres import YES, _approval
from tests.test_protocol_v2 import CURRENT_SCHEMA, current_rows
from tests.test_t12_publication_readiness_authority import _console


def _validation_date(**dates):
    obj = current_rows()[1]
    decision = dict(object_id=obj["object_id"], decision="approve", reviewer="Reviewer",
                    reviewed_canonical_object_hash=exact_review_snapshot_hash(obj), **dates)
    (saved,), report = review_workflow_v3._apply_review_state(
        [obj], [decision], track=obj["governance"]["review_track"], schema_path=CURRENT_SCHEMA,
    )
    assert not report["errors"]
    return saved["governance"]["validation_date"]


def test_decision_day_matches_utc_across_midnight():
    for local, expected in (
        ("2030-01-01T00:59:59+01:00", "2029-12-31"),
        ("2029-12-31T19:00:00-05:00", "2030-01-01"),
    ):
        instant = datetime.fromisoformat(local)
        with patch.object(utc_clock, "datetime") as clock:
            clock.now.side_effect = instant.astimezone
            assert _validation_date() == expected


def test_review_payload_persists_and_fallback_respects_explicit_dates(tmp_path, production_console, monkeypatch):
    console = relations._console(tmp_path, production_console=production_console)
    accounts = relations._accounts(console)
    sid = relations._ingest(console, accounts)["snapshot_id"]
    target, proposals = relations._plant_proposals(console, sid, include_explanation=False)
    before = "2029-12-31T23:59:59Z"
    after = "2030-01-01T00:00:00Z"
    monkeypatch.setattr(utc_clock, "utc_now", lambda: before)
    assert _validation_date(review_date="2020-02-29") == "2020-02-29"
    apply = review_workflow_v3._apply_review_state
    payloads = []

    def cross_midnight(objects, decisions, **kwargs):
        payloads.extend(decisions)
        monkeypatch.setattr(utc_clock, "utc_now", lambda: after)
        return apply(objects, decisions, **kwargs)

    with patch.object(review_workflow_v3, "_apply_review_state", cross_midnight):
        relations._approve(console, accounts, sid, target["object_id"],
                           [relation_choice_value(proposals[0])], evidence_not_applicable=True)
    fresh = restart_production(console)
    saved = relations._rows(fresh, sid)[relations.REC]
    binding, = [b for b in fresh.object_review_bindings(sid) if b["object_id"] == target["object_id"]]
    payload, = payloads
    assert payload["review_date"] == saved["governance"]["validation_date"] == "2029-12-31"
    assert binding["reviewed_at"] == saved["metadata"]["knowledge_relation_review"]["reviewed_at"] == before
    assert _validation_date(review_date=None) == "2030-01-01"


def test_replay_preserves_review_evidence_on_next_utc_day(tmp_path, production_console, monkeypatch):
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    monkeypatch.setattr(utc_clock, "utc_now", lambda: "2029-12-31T23:59:59Z")
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    saved = console.snapshot_objects(sid)
    reviewed = next(row for row in saved if row["object_id"] == target["object_id"])
    assert reviewed["content"] == target["content"]
    assert reviewed["governance"]["validation_status"] == "approved"
    bindings = console.object_review_bindings(sid)
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    monkeypatch.setattr(utc_clock, "utc_now", lambda: "2030-01-01T00:00:00Z")
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    fresh = restart_production(console)
    assert fresh.snapshot_objects(sid) == saved
    assert fresh.object_review_bindings(sid) == bindings
    assert fresh.workflow_review_store.read_events_for_snapshots([sid]) == events
