"""Public work survives cleanup on both supported PostgreSQL storage layouts."""
from unittest.mock import Mock

import pytest

from src.vorming import human_annotation_v1 as annotation
from tests.decision_tree_test_support import form_by_annotation
from tests.production_support import restart_production
from tests.test_decision_graph_chain import _accounts, policy, source_pdf
from tests.test_decision_tree_annotation_route_v1 import publish_reviewed
from tests.test_durable_publication_console_v1 import MemorySourceStore
from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_annotation_review_postgres import approve, candidate, correction_request, execute_build
from tests.test_v225_beslisboom_path import _boom_freeze_bytes


@pytest.mark.parametrize("layout", ["legacy", "v1"])
def test_resume_correct_and_hand_over_prose(production_console, tmp_path, monkeypatch, layout):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", layout)
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", layout)
    console, actor, sid, original = saved_source(production_console, tmp_path, context_function="supported_by")
    resumed = restart_production(console)
    entry, = annotation.overview(resumed, actor_id=actor, snapshot_id=sid)["entries"]
    assert entry["annotation_id"] == original["annotation_id"] and entry["revision"] == 1
    correction = correction_request(resumed, sid, original)
    evidence = next(item for item in correction["selection"]["ranges"] if item["role"] == "evidence")
    evidence["evidence_function"] = "explains"
    assert annotation.save(resumed, actor_id=actor, **correction)["revision"] == 2
    execute_build(resumed, actor, sid)
    review = restart_production(resumed)
    obj = candidate(review, sid)
    assert obj["metadata"]["human_annotation"]["revision"] == 2
    assert obj["governance"]["validation_status"] == "needs_review"
    reviewer, = review._envelope(sid)["named_reviewers"]
    approve(review, sid, obj["object_id"], reviewer)
    assert any(row["valid"] for row in review.object_review_bindings(sid))


@pytest.mark.parametrize("layout", ["legacy", "v1"])
@pytest.mark.parametrize("kind", ["pdf", "json"])
def test_publish_human_tree_without_model(production_console, monkeypatch, layout, kind):
    monkeypatch.setenv("METIS_DOCUMENT_INPUT_STORAGE", layout)
    monkeypatch.setenv("METIS_FORMATION_TASK_STORAGE", layout)
    source_store = MemorySourceStore()
    console = production_console(immutable_source_store=source_store)
    spy = Mock(side_effect=AssertionError("unexpected tree model invocation"))
    monkeypatch.setattr(console, "_decision_tree_proposer", spy, raising=False)
    accounts = _accounts(console)
    actor = accounts["researcher"]["account_id"]
    command = dict(actor_id=actor, filename=f"boom.{kind}", content_type=f"application/{kind}",
                   data=source_pdf() if kind == "pdf" else _boom_freeze_bytes(), ingest_kind="new",
                   title="Boom", version="1", date="2026-12-06", live_url="", class_="beslisboom",
                   family="1321", named_reviewers=[], review_policy=policy(accounts))
    sid = console.receive_source(**command)["snapshot_id"]
    form_by_annotation(console, actor, sid)
    tree = console._tree_envelope(sid, envelope=console._envelope(sid))
    assert tree["decision_tree_formation"]["route"] == "decision-tree-annotation-v1"
    assert tree["decision_tree_formation"]["model"] is None
    publish_reviewed(console, accounts, sid)
    assert command["data"] in source_store.blobs.values()
    spy.assert_not_called()
