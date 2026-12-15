"""Closed-loop Review regressions.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment

import json

import pytest
from fastapi.testclient import TestClient

from src.review.closed_review_loop_v1 import ClosedLoopReviewConsole, REVIEW_DISPOSITION_INCONSISTENT
from src.operations_console_v1 import ConsoleError
from src.vorming.passage_register_v1 import passage_register_of
from src.vorming.pre_review_semantic_v1 import (
    PASSAGE_FORMATION_MODE_ENV,
    SEMANTIC_MODE,
    bind_pre_review_semantic_processing,
)
from src.publication import technical_readiness_v1
from src.review.proportionate_review_v1 import ProportionateReviewConsole, normal_risk_batch_queue
from src.review.review_cockpit_v1 import broncontext_parts, confirmable_proposed_type
from src.review.review_ledger import read_events
from src.serving_relations_v1 import binding_relations


def _bind_semantic_candidates(console) -> None:
    """The closed loop reviews semantic candidates, not deterministic fragments."""

    def provider(_url, _headers, payload, _timeout):
        blocks = json.loads(payload["input"][1]["content"])["source_blocks"]
        objects = []
        for needle in ("Dutch Job Group", "systematische waarneming"):
            block = next(row for row in blocks if needle in row["text"])
            objects.append({
                "spans": [{
                    "block_id": block["block_id"],
                    "start": 0,
                    "end": len(block["text"]),
                }],
                "proposed_object_type": "definition",
                "recommendation_semantics": None,
            })
        proposal = {"objects": objects, "relations": [], "abstain_reason": None}
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(proposal)}]}]}

    bind_pre_review_semantic_processing(
        console,
        environ={
            PASSAGE_FORMATION_MODE_ENV: SEMANTIC_MODE,
            "METIS_LLM_API_KEY": "fixture",
            "METIS_LLM_MODEL": "fixture",
        },
        post_json=provider,
    )


def _system(tmp_path, *, production_console):
    console = production_console(processing_binder=lambda console: None,
        root=tmp_path,
        source_store=tmp_path / "sources",
        runtime=tmp_path / "runtime",
    )
    researcher = console.create_account(
        username="anne", password="anne-secret", roles=("researcher",)
    )
    reviewer = console.create_account(
        username="bert", password="bert-secret", roles=("reviewer",)
    )
    _bind_semantic_candidates(console)
    receipt = console.ingest(
        actor_id=researcher["account_id"],
        filename="begrippen.html",
        content_type="text/html",
        data=(
            b"<html><body><h1>Begrippen</h1><h2>1 Begrippen</h2>"
            b"<p>De Dutch Job Group is een meetinstrument voor werkbelasting.</p>"
            b"<p>Een observatie is een systematische waarneming van gedrag.</p>"
            b"</body></html>"
        ),
        ingest_kind="new",
        title="Begrippen",
        version="1.0",
        date="2026-09-10",
        live_url="",
        class_="richtlijn",
        family="begrippen",
        named_reviewers=[reviewer["account_id"]],
    )
    sid = receipt["snapshot_id"]
    ids = [
        obj["object_id"]
        for obj in normal_risk_batch_queue(
            console.snapshot_objects(sid), review_path="richtlijn", fragments=console.review_source_fragments(sid), bindings=console.object_review_bindings(sid))
    ]
    assert len(ids) >= 2
    return console, researcher, reviewer, sid, ids


def _review(
    console,
    reviewer,
    sid,
    oid,
    *,
    decision,
    suitability,
    eindoordeel,
    comment="",
    proposed_correction="",
):
    # Unit contract of the closed-loop owner on the production class and PG.
    # Structured runtime submission is covered by its dedicated HTTP probes.
    obj = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    return ClosedLoopReviewConsole._review_with_follow_up(console, None,
        actor_id=reviewer["account_id"],
        snapshot_id=sid,
        object_id=oid,
        decision=decision,
        comment=comment,
        proposed_correction=proposed_correction,
        confirmed_object_type=(confirmable_proposed_type(obj) or None),
        suitability=suitability,
        eindoordeel=eindoordeel,
        type_action="dit_klopt",
    )


def _repair_source(console, reviewer, sid, oid, *, comment):
    obj = console._current_object(sid, oid)
    units = console.source_units(snapshot_id=sid, object_id=oid)
    selected = next(unit for unit in units if unit["text"] == obj["content"]["clean_text"])
    return console.submit_review_resolution(actor_id=reviewer["account_id"], snapshot_id=sid,
        object_id=oid, repair_kind="source_units", suitability="mist_context",
        source_unit_ids=[selected["unit_id"]], comment=comment,
        expected_revision=console.objects_revision(sid))


def test_impossible_review_combination_fails_closed(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    with pytest.raises(ConsoleError, match="review_disposition_conflict"):
        _review(
            console,
            reviewer,
            sid,
            ids[0],
            decision="approve",
            suitability="geen_kenniseenheid",
            eindoordeel="goedkeuren",
        )


def test_reject_is_terminal_and_audit_preserves_original_suitability(tmp_path, *, production_console):
    console, researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    _review(
        console,
        reviewer,
        sid,
        ids[0],
        decision="reject",
        suitability="ja",
        eindoordeel="afwijzen",
        comment="Dit is geen zelfstandig kennisobject.",
    )
    obj = next(row for row in console.snapshot_objects(sid) if row["object_id"] == ids[0])
    assert obj["governance"]["validation_status"] == "rejected"
    assert passage_register_of(obj)["status"] == "excluded_with_reason"
    assert not any(
        row.get("valid")
        for row in console.object_review_bindings(sid)
        if row.get("object_id") == ids[0]
    )
    assert console.waiting_task_counts(researcher["account_id"])["ingest"] == 0
    signal = console.audit_review_signals()[0]
    assert signal["details"]["original_suitability"] == "ja"
    assert signal["details"]["final_disposition"] == "excluded_with_reason"
    assert signal["details"]["source_hash"] == console._envelope(sid)["sha256"]


def test_reject_with_revision_is_one_commit_without_type_or_position_write(tmp_path, monkeypatch, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    oid = ids[0]
    before = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    heading_id = next(
        row["object_id"]
        for row in console.snapshot_objects(sid)
        if row.get("object_type") == "heading"
    )
    before_relations = binding_relations(before)
    commits = []
    real_commit = console._commit_prepared_store

    def counted_commit(**kwargs):
        from src.review.review_command_state_v1 import active_review_command
        command = active_review_command(console)
        assert command is not None
        assert kwargs['expected_revision'] == command.revision
        commits.append(command.inputs.precondition)
        return real_commit(**kwargs)

    monkeypatch.setattr(console, "_commit_prepared_store", counted_commit)
    revision = console.objects_revision(sid)
    console.review_object(
        actor_id=reviewer["account_id"],
        snapshot_id=sid,
        object_id=oid,
        decision="reject",
        comment="Niet gebruiken.",
        confirmed_object_type="recommendation",
        recommendation_strength="doen",
        suitability="ja",
        eindoordeel="afwijzen",
        documentpositie_action="andere_kop",
        parent_choice=heading_id,
        type_action="type_wijzigen",
        expected_revision=revision,
    )

    after = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    passage = (after.get("metadata") or {}).get("review_passage") or {}
    assert len(commits) == 1
    assert commits[0].token == revision
    assert after["governance"]["validation_status"] == "rejected"
    assert passage_register_of(after)["status"] == "excluded_with_reason"
    assert passage["suitability"] == "ja"
    assert passage["eindoordeel"] == "afwijzen"
    assert after.get("confirmed_object_type") == before.get("confirmed_object_type")
    assert after.get("confirmed_recommendation_strength") == before.get(
        "confirmed_recommendation_strength"
    )
    assert after.get("parent_object_id") == before.get("parent_object_id")
    assert binding_relations(after) == before_relations


def test_direct_raw_revise_refuses_without_persisting_partial_review(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    before = console.snapshot_objects(sid)
    events = read_events(console._ledger_path)
    bindings = console.object_review_bindings(sid)
    with pytest.raises(ConsoleError, match="structured_repair_required"):
        _review(console, reviewer, sid, ids[0], decision="revise", suitability="mist_context",
                eindoordeel="goedkeuren_na_correctie", comment="Context ontbreekt.")
    assert console.snapshot_objects(sid) == before
    assert console.object_review_bindings(sid) == bindings
    assert read_events(console._ledger_path) == events


def test_proposed_correction_is_not_automatically_applied(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    oid = ids[0]
    before = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    with pytest.raises(ConsoleError, match="structured_repair_required"):
        _review(console, reviewer, sid, oid, decision="revise", suitability="mist_context",
                eindoordeel="goedkeuren_na_correctie", comment="Voorstel, nog niet uitvoeren.",
                proposed_correction=broncontext_parts(before)["source_text_exact"])
    assert console._current_object(sid, oid) == before


def test_source_bound_repair_rejects_invented_text(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    oid = ids[0]
    with pytest.raises(ConsoleError, match="correction_not_source_bound"):
        console.correct_object(
            actor_id=reviewer["account_id"],
            snapshot_id=sid,
            object_id=oid,
            patch={
                "reason": "Geen bronbewijs",
                "operations": [
                    {
                        "op": "set",
                        "path": "content.clean_text",
                        "value": "Deze zin staat nergens in de bron.",
                    }
                ],
            },
        )


def test_later_has_no_hidden_state_transition(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    oid = ids[0]
    before = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    console.review_object(
        actor_id=reviewer["account_id"],
        snapshot_id=sid,
        object_id=oid,
        decision="later",
        suitability="mist_context",
        eindoordeel="later_beoordelen",
        confirmed_object_type="recommendation",
        type_action="type_wijzigen",
    )
    after = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    assert after["governance"]["validation_status"] == "needs_review"
    assert after["object_version"] == before["object_version"]
    assert passage_register_of(after) == passage_register_of(before)
    assert after.get("confirmed_object_type") == before.get("confirmed_object_type")


def test_support_disposition_requires_relation_and_reopens_both(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    support_id, claim_id = ids[0], ids[1]
    support = console._current_object(sid, support_id)
    with pytest.raises(ConsoleError, match="support_relation_required"):
        console.review_object(actor_id=reviewer["account_id"], snapshot_id=sid, object_id=support_id,
            decision="approve", assessment=affirmative_assessment(),
            confirmed_object_type=confirmable_proposed_type(support),
            suitability="alleen_onderbouwing", eindoordeel="goedkeuren", type_action="dit_klopt")
    console.submit_review_resolution(actor_id=reviewer["account_id"], snapshot_id=sid,
        object_id=support_id, repair_kind="support_relation", suitability="alleen_onderbouwing",
        claim_object_id=claim_id, comment="Alleen onderbouwing.",
        expected_revision=console.objects_revision(sid))
    current = {row["object_id"]: row for row in console.snapshot_objects(sid)}
    assert any(rel.get("relation_type") == "supported_by"
               and rel.get("target_object_id") == support_id
               for rel in binding_relations(current[claim_id]))
    assert passage_register_of(current[support_id])["status"] == "linked_as_support"
    assert current[support_id]["governance"]["validation_status"] == "needs_review"
    assert current[claim_id]["governance"]["validation_status"] == "needs_review"


def test_review_and_audit_write_roll_back_together(tmp_path, monkeypatch, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    oid = ids[0]
    before = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    ledger_before = list(read_events(console._ledger_path))

    def fail_audit(**_kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(console, "_append_audit_evidence", fail_audit)
    with pytest.raises(RuntimeError, match="audit write failed"):
        _repair_source(console, reviewer, sid, oid, comment="Moet atomair zijn.")
    after = next(row for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    assert after == before
    assert read_events(console._ledger_path) == ledger_before


@pytest.mark.parametrize(("reader", "context"), [
    ("snapshot_objects", "envelope"),
    ("object_review_bindings", "objects"),
    ("review_source_fragments", "envelope"),
    ("_disposition_conflicts", "bindings"),
])
def test_readiness_retains_failure_from_context_aware_reader(
    tmp_path, monkeypatch, production_console, reader, context
):
    console, _, _, sid, _ = _system(tmp_path, production_console=production_console)
    original = getattr(console, reader)
    calls = []

    def read(snapshot_id, **kwargs):
        calls.append(kwargs)
        if context in kwargs:
            raise TypeError("inner reader got an unexpected keyword argument 'option'")
        return original(snapshot_id, **kwargs)

    monkeypatch.setattr(console, reader, read)
    result = console.publication_readiness(sid)
    assert result.get("authority_error") == "TypeError"
    assert result["publish_allowed"] is False
    assert result["blockers"] == ["readiness_authority_unavailable"]
    assert len(calls) == 1
    assert calls[0][context] is not None


def test_publication_fails_closed_when_disposition_conflict_is_found(tmp_path, monkeypatch, *, production_console):
    console, _researcher, _reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    publisher = console.create_account(
        username="piet", password="piet-secret", roles=("publisher",)
    )
    oid = ids[0]
    monkeypatch.setattr(console, "_disposition_conflicts", lambda _sid, *, objects, bindings: [oid])
    considered = console.consider_publish(
        actor_id=publisher["account_id"], snapshot_id=sid
    )
    assert considered["publish_allowed"] is False
    assert REVIEW_DISPOSITION_INCONSISTENT in considered["blockers"]
    assert considered["disposition_consistent"] is False
    assert considered["disposition_conflict_object_ids"] == [oid]




def test_repaired_and_rejected_objects_do_not_leak_from_question_selector(tmp_path, *, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    revise_id, reject_id = ids[0], ids[1]
    _repair_source(console, reviewer, sid, revise_id, comment="Herstel nodig.")
    _review(
        console,
        reviewer,
        sid,
        reject_id,
        decision="reject",
        suitability="ja",
        eindoordeel="afwijzen",
        comment="Niet gebruiken.",
    )
    selected_ids = {
        row["object_id"]
        for row in console.select_for_question(family="begrippen", asked_class="richtlijn")
    }
    assert revise_id not in selected_ids
    assert reject_id not in selected_ids


def test_review_evidence_is_visible_in_read_only_audit_route(tmp_path, *, production_app, production_console):
    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    _repair_source(console, reviewer, sid, ids[0], comment="Context ontbreekt.")
    app = production_app(console)
    client = TestClient(app, base_url="https://testserver")
    client.post("/login", data={"username": "anne", "password": "anne-secret"})
    bindings = console.object_review_bindings(sid)
    events = console.workflow_review_store.read_events()
    response = client.get("/inzicht/reviewsignalen")
    assert response.status_code == 200
    assert "<title>Reviewsignalen — Inzicht — Metis</title>" in response.text
    assert "Signalen uit Review" in response.text
    assert "Context ontbreekt." in response.text
    assert sid in response.text
    assert console.object_review_bindings(sid) == bindings
    assert console.workflow_review_store.read_events() == events
    obj = next(row for row in console.snapshot_objects(sid) if row["object_id"] == ids[0])
    assert obj["governance"]["validation_status"] == "needs_review"


def test_batch_failure_rolls_back_all_selected_decisions_and_restart(tmp_path, monkeypatch, *, production_console):
    from copy import deepcopy

    console, _researcher, reviewer, sid, ids = _system(tmp_path, production_console=production_console)
    before = deepcopy(console.snapshot_objects(sid))
    bindings = deepcopy(console.object_review_bindings(sid))
    events = read_events(console._ledger_path)
    original = console.review_object

    def fail_second(**kwargs):
        if kwargs["object_id"] == ids[1]:
            raise RuntimeError("second_member_failure")
        return original(**kwargs)

    monkeypatch.setattr(console, "review_object", fail_second)
    with pytest.raises(RuntimeError, match="second_member_failure"):
        console.batch_review_normal_risk(actor_id=reviewer["account_id"], snapshot_id=sid, object_ids=ids[:2], assessment=affirmative_assessment(), evidence_not_applicable=True)
    assert console.snapshot_objects(sid) == before
    assert console.object_review_bindings(sid) == bindings
    assert read_events(console._ledger_path) == events
    restarted = production_console(processing_binder=lambda console: None, root=tmp_path, source_store=tmp_path / "sources", runtime=tmp_path / "runtime")
    assert restarted.snapshot_objects(sid) == before
    assert restarted.object_review_bindings(sid) == bindings
    assert read_events(restarted._ledger_path) == events
    updated = restarted.batch_review_normal_risk(actor_id=reviewer["account_id"], snapshot_id=sid, object_ids=ids[:2], assessment=affirmative_assessment(), evidence_not_applicable=True)
    assert len(updated) == 2
    assert all(row["governance"]["validation_status"] == "approved" for row in updated)
    successful_events = read_events(restarted._ledger_path)
    with pytest.raises(ConsoleError, match="normal_risk_batch_ineligible"):
        restarted.batch_review_normal_risk(actor_id=reviewer["account_id"], snapshot_id=sid, object_ids=ids[:2], assessment=affirmative_assessment(), evidence_not_applicable=True)
    assert read_events(restarted._ledger_path) == successful_events


def test_readiness_never_retries_binding_failure_without_objects(monkeypatch):
    console = object.__new__(ClosedLoopReviewConsole)
    rows = [{"object_id": "current"}]
    calls = []
    failure = TypeError("binding projection failed")

    def bindings(snapshot_id, *, objects=None):
        calls.append((snapshot_id, objects))
        if objects is not None:
            raise failure
        return []

    monkeypatch.setattr(technical_readiness_v1, "evaluate",
                        lambda console, **kwargs: {"publish_allowed": True})
    monkeypatch.setattr(console, "object_review_bindings", bindings)
    with pytest.raises(TypeError) as caught:
        console.technical_publication_readiness(snapshot_id="sid", objects=rows)
    assert caught.value is failure
    assert calls == [("sid", rows)]
    assert calls[0][1][0] is rows[0]


@pytest.mark.parametrize("conflict", [False, True])
def test_disposition_checks_successful_binding_read(monkeypatch, conflict):
    console = object.__new__(ClosedLoopReviewConsole)
    binding = dict(valid=True, decision="approve", suitability="suitable", object_id="missing")
    monkeypatch.setattr(console, "object_review_bindings",
                        lambda sid, *, objects: [binding] if conflict else [])
    assert console._disposition_conflicts("sid", objects=[]) == (["missing"] if conflict else [])


def test_technical_readiness_cannot_be_intercepted_by_queue_policy(monkeypatch):
    console = object.__new__(ClosedLoopReviewConsole)

    def intercept(self, **kwargs):
        pytest.fail("queue policy intercepted publication checks")

    monkeypatch.setattr(ProportionateReviewConsole, "technical_publication_readiness",
                        intercept, raising=False)
    monkeypatch.setattr(technical_readiness_v1, "evaluate",
                        lambda console, **kwargs: {"publish_allowed": False, "blockers": ["source"]})
    result = console.technical_publication_readiness(snapshot_id="sid", objects=[], bindings=[])
    assert result["publish_allowed"] is False
    assert result["blockers"] == ["source"]


@pytest.mark.parametrize("selection, initial, expected", [
    (None, [], [REVIEW_DISPOSITION_INCONSISTENT]),
    ("missing", ["source"], ["source", REVIEW_DISPOSITION_INCONSISTENT]),
    ("missing", [REVIEW_DISPOSITION_INCONSISTENT], [REVIEW_DISPOSITION_INCONSISTENT]),
    ("current", [], []),
    ("current", ["source"], ["source"]),
])
def test_technical_readiness_preserves_blockers_and_scopes_conflicts(
        monkeypatch, selection, initial, expected):
    console = object.__new__(ClosedLoopReviewConsole)
    objects = [{"object_id": "current"}]
    bindings = [dict(valid=True, decision="approve", suitability="suitable", object_id="missing")]
    calls = []

    def evaluate(subject, **kwargs):
        assert subject is console
        assert kwargs["objects"] is objects
        assert kwargs["bindings"] is bindings
        calls.append(kwargs["object_id"])
        return {"publish_allowed": not initial, "blockers": list(initial)}

    monkeypatch.setattr(technical_readiness_v1, "evaluate", evaluate)
    result = console.technical_publication_readiness(
        snapshot_id="sid", objects=objects, bindings=bindings, object_id=selection,
    )
    assert calls == [selection]
    assert result["blockers"] == expected
    assert result["publish_allowed"] is (not expected)
    assert result["disposition_consistent"] is (selection == "current")
    assert result.get("disposition_conflict_object_ids", []) == (
        [] if selection == "current" else ["missing"]
    )
