"""First review binds the prepared version, including non-approval decisions.

# release-control-evidence: scope/belofte opslag durable concurrent stale recovery toegang kwaliteit slop releasebewijs
"""
from copy import deepcopy
from unittest.mock import patch

import pytest

from src.console_error import ConsoleError
from src.integrity_kernel import compute_canonical_object_hash, stamp_canonical_hashes
from src.review import first_review_v1 as review
from src.review import review_workflow_v3
from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import install_fixture_history
from tests.test_closed_review_loop_v1 import _system
from tests.test_review_command_bounded_http_v1 import physical_state


def _observe_core(monkeypatch):
    apply = review_workflow_v3._apply_review_state
    decisions = {}

    def observe(objects, commands, **kwargs):
        command, = commands
        oid = command["object_id"]
        prepared = deepcopy(next(row for row in objects if row["object_id"] == oid))
        result, report = apply(objects, commands, **kwargs)
        reviewed = next(row for row in result if row["object_id"] == oid)
        digest = compute_canonical_object_hash(prepared)
        assert command["reviewed_canonical_object_hash"] == digest
        assert reviewed["governance"]["review_snapshot_hash"] == digest
        assert reviewed["governance"]["second_review"] == prepared["governance"]["second_review"]
        # Includes type, relation versions, passage register, recommendation and risk.
        assert reviewed == {**prepared, "governance": reviewed["governance"]}
        decisions[command["decision"]] = deepcopy(reviewed)
        return result, report

    monkeypatch.setattr(review_workflow_v3, "_apply_review_state", observe)
    return decisions


def test_prepared_fields_survive_review_once(tmp_path, production_console, monkeypatch):
    console, _, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    # A legacy null is valid in storage but absent on a confirmed explanation.
    rows = console.snapshot_objects(sid)
    candidate = next(row for row in rows if row["object_id"] == ids[0])
    candidate["confirmed_recommendation_strength"] = None
    candidate["no_action"] = True
    candidate["metadata"].pop("no_action", None)
    stamp_canonical_hashes(candidate)
    install_fixture_history(console, sid, rows)
    decisions = _observe_core(monkeypatch)
    command = dict(actor_id=reviewer["account_id"], snapshot_id=sid, object_id=ids[0],
                   expected_revision=console.objects_revision(sid), decision="approve",
                   confirmed_object_type="explanation", suitability="ja", eindoordeel="goedkeuren",
                   assessment=affirmative_assessment(), evidence_not_applicable=True)
    before = physical_state(console, sid)
    # A fresh read can fail between duty resolution and admission to the mutation.
    source = console._require_resolved_candidate_source
    with patch.object(console, "_require_resolved_candidate_source",
                      side_effect=[source(console._envelope(sid), console._current_object(sid, ids[0])),
                                   ConsoleError("source_lineage_unavailable")]):
        with pytest.raises(ConsoleError, match="source_lineage_unavailable"):
            console.review_object(**command)
    assert physical_state(console, sid) == before
    assert not decisions
    with (patch.object(review, "apply_register_from_review", wraps=review.apply_register_from_review) as register,
          patch.object(review, "is_admission_blocked", wraps=review.is_admission_blocked) as admission):
        console.review_object(**command)
    saved = console._current_object(sid, ids[0])
    assert "confirmed_recommendation_strength" not in decisions["approve"]
    assert decisions["approve"]["metadata"]["no_action"] is True
    assert saved == decisions["approve"]
    assert saved["confirmed_object_type"] == saved["object_type"] == "explanation"
    assert saved["metadata"]["passage_register"]["suitability"] == "ja"
    assert saved["governance"]["validation_status"] == "approved"
    register.assert_called_once()
    admission.assert_called_once()


def test_decisions_and_failure_order(tmp_path, production_console, monkeypatch):
    console, _, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    decisions = _observe_core(monkeypatch)
    command = dict(actor_id=reviewer["account_id"], snapshot_id=sid, object_id=ids[0],
                   decision="reject", confirmed_object_type="exception", suitability="ja",
                   eindoordeel="afwijzen", recommendation_strength="invalid")
    revision = console.objects_revision(sid)
    before = physical_state(console, sid)
    for expected, code in [("stale", "snapshot_object_write_conflict"), (revision, "review_comment_required")]:
        with pytest.raises(ConsoleError) as refused:
            console.review_object(**command, comment="", expected_revision=expected)
        assert refused.value.code == code
        assert physical_state(console, sid) == before
        assert not decisions
    console.review_object(**command, comment="Dubbel", expected_revision=revision)
    rejected = console._current_object(sid, ids[0])
    assert rejected == decisions["reject"]
    assert rejected["governance"]["validation_status"] == "rejected"
    assert rejected["metadata"]["passage_register"]["suitability"] == "geen_kenniseenheid"
    assert rejected.get("confirmed_object_type") != "exception"
    assert not rejected.get("confirmed_recommendation_strength")
    corrected = console.submit_review_resolution(
        actor_id=reviewer["account_id"], snapshot_id=sid, object_id=ids[1],
        expected_revision=console.objects_revision(sid), repair_kind="classification",
        type_action="type_wijzigen", confirmed_object_type="explanation",
        suitability="ja", comment="Dit is een toelichting.")
    assert corrected["confirmed_object_type"] == decisions["revise"]["confirmed_object_type"] == "explanation"
    assert corrected["risk"] == decisions["revise"]["risk"]
    assert corrected["governance"]["second_review"] == decisions["revise"]["governance"]["second_review"]
    assert corrected["governance"]["validation_status"] == "needs_review"
    assert corrected["governance"]["review_snapshot_hash"] is None
    assert not console.object_review_bindings(sid)


def test_recommendation_and_confirmed_relation_keep_prepared_versions(tmp_path, production_console, monkeypatch):
    from tests import test_d4_3_human_relation_confirmation as relations

    console = relations._console(tmp_path, production_console=production_console)
    accounts = relations._accounts(console)
    sid = relations._ingest(console, accounts)["snapshot_id"]
    target, proposals = relations._plant_proposals(console, sid, include_explanation=False)
    decisions = _observe_core(monkeypatch)
    console.review_object(
        actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid, object_id=target["object_id"],
        decision="approve", confirmed_object_type="recommendation", recommendation_strength="doen",
        assessment=affirmative_assessment(), evidence_not_applicable=True, relation_review_ack=True,
        relation_choices=[relations.relation_choice_value(proposals[0])],
        expected_revision=console.objects_revision(sid))
    saved = console._current_object(sid, target["object_id"])
    assert saved == decisions["approve"]
    assert saved["confirmed_recommendation_strength"] == "doen"
    relation, = saved["confirmed_knowledge_relations"]
    evidence = saved["metadata"]["knowledge_relation_review"]
    assert evidence["source_object_version_after"] == saved["object_version"]
    assert evidence["confirmed_relation_ids"] == [relation["relation_id"]]
    assert relation["target_object_version"] == proposals[0]["target_object_version"]
    assert "proposed_knowledge_relations" not in saved


def test_outcome_checks_original_then_prepared_type_before_commit(tmp_path, production_console, monkeypatch):
    from src.review import first_review_preparation_v1 as preparation
    from tests import test_v225_beslisboom_path as tree

    console = tree._console(tmp_path, production_console=production_console)
    accounts = tree._accounts(console)
    sid = tree._ingest_boom(console, accounts)["snapshot_id"]
    target = next(row for row in console.snapshot_objects(sid)
                  if (row.get("proposed_object_type") or row["object_type"]) == "outcome")
    tree._confirm_applies_if(console, accounts, sid, target)
    before = physical_state(console, sid)
    seen = []

    def check(row, *, peers):
        seen.append(row.get("confirmed_object_type"))
        return ["invalid_prepared_outcome"] if len(seen) == 2 else []

    monkeypatch.setattr(review, "outcome_review_errors", check)
    monkeypatch.setattr(preparation, "outcome_review_errors", check)
    with pytest.raises(ConsoleError) as refused:
        console.review_object(
            actor_id=accounts["reviewer"]["account_id"], snapshot_id=sid, object_id=target["object_id"],
            decision="approve", confirmed_object_type="outcome", recommendation_strength="doen",
            assessment=affirmative_assessment(), evidence_not_applicable=True)
    assert refused.value.code == "outcome_review_failed"
    assert seen == [target.get("confirmed_object_type"), "outcome"]
    assert physical_state(console, sid) == before
