
from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections
from copy import deepcopy
import os
import uuid

import fitz
import pytest
from starlette.responses import JSONResponse

from src.vorming.decision_graph_v1 import CONTRACT
from src.operations_console_v1 import ConsoleError
from tests.test_explicit_review_policy import policy
from tests.test_v225_beslisboom_path import _accounts, _console, _ingest_boom
from tests.decision_tree_test_support import confirmed_type

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: beschikbaarheid
# release-control-evidence: metrics
# release-control-evidence: slop
# release-control-evidence: releasebewijs


def test_unit_and_graph_admission_preserve_context_label_and_graph_findings():
    from src.integrity_kernel import stable_hash
    from src.vorming.decision_graph_v1 import apply_graph_admission, graph_issues
    from src.vorming.decision_tree_contract_v1 import FORMATION_MODE
    from src.vorming.decision_unit_construction_v1 import CONTRACT as UNIT_CONTRACT, KEY, apply_gate, unit_issues

    source_hash = 'a' * 64

    def obj(object_id, text):
        return {'object_id': object_id, 'object_version': '1.0', 'object_type': 'unclassified',
                'source': {'source_checksum': source_hash, 'version': '1'},
                'content': {'clean_text': text},
                'metadata': {'semantic_passage': {'formation_mode': FORMATION_MODE}},
                'provenance': {'source_fragments': [
                    {'raw_object_id': object_id, 'raw_content_hash': stable_hash(text), 'source_locator': object_id}]}}

    question, outcome, label = obj('ask', 'Kan dit?'), obj('do', 'Bespreek dit.'), obj('yes', 'Ja')
    label['metadata'] = {KEY: {'contract': UNIT_CONTRACT, 'literal_hash': stable_hash('Ja'),
                               'spans': [{'fragment_id': 'yes', 'locator': 'yes',
                                          'source_fragment_hash': stable_hash('Ja')}]}}
    graph = {'contract': CONTRACT, 'source_sha256': source_hash, 'entrypoints': ['ask'], 'unresolved': [],
             'nodes': [{'object_id': key, 'object_version': '1.0', 'mode': mode, 'evidence_ids': [key]}
                       for key, mode in [('ask', 'single'), ('do', 'terminal'), ('yes', 'context')]],
             'edges': [{'id': key, 'from': 'ask', 'to': 'do', 'kind': 'answer', 'label': text,
                        'evidence_ids': [key, 'arrow']} for key, text in [('yes', 'Ja'), ('no', 'Nee')]]}
    inventory = {'source_sha256': source_hash, 'items': {
        'ask': {'kind': 'text'}, 'do': {'kind': 'text'}, 'yes': {'kind': 'text', 'text': 'Ja'},
        'no': {'kind': 'text', 'text': 'Nee'}, 'arrow': {'kind': 'graphic'}}}
    objects = [question, outcome, label]
    assert unit_issues(label) == ['decision_branch_label_not_node']
    assert graph_issues(graph, objects, inventory) == []

    apply_graph_admission(objects, source_hash=source_hash, graph=graph, inventory=inventory)
    assert question['metadata']['admission']['gate_result'] == 'allowed'
    assert label['metadata']['admission']['source_usage'] == 'edge_label'
    assert label['metadata']['admission']['reason_codes'] == ['decision_branch_label_not_node']

    graph['edges'][0]['label'] = 'Ja?'
    assert graph_issues(graph, objects, inventory) == ['decision_graph_label_not_literal']
    apply_graph_admission(objects, source_hash=source_hash, graph=graph, inventory=inventory)
    assert 'source_usage' not in label['metadata']['admission']
    assert question['metadata']['admission']['reason_codes'] == ['decision_unit_graph_unresolved']
    apply_gate(objects, source_hash=source_hash)
    assert question['metadata']['admission']['reason_codes'] == ['decision_unit_graph_unresolved']


def source_pdf():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((80, 80), "Bespreek de situatie.")
        page.insert_text((80, 200), "Maak een vervolgafspraak.")
        # An arrowhead states the direction a reviewer annotates.
        shape = page.new_shape()
        for start in ((120, 90), (114, 172), (126, 172)):
            shape.draw_line(start, (120, 180))
        shape.finish(closePath=False)
        shape.commit()
        return doc.tobytes()


def ingest(console, accounts, participation=None):
    return _ingest_boom(console, accounts, data=source_pdf(), filename="source.pdf",
                        content_type="application/pdf", named_reviewers=[],
                        review_policy=policy(accounts, participation))


def complete_graph(console, sid):
    """The annotated graph, bound to the current passage versions for review."""
    from src.review.decision_review_commands_v1 import annotated_graph_for_review
    return annotated_graph_for_review(console._tree_envelope(sid, envelope=console._envelope(sid)),
                                      console.snapshot_objects(sid))


def command(console, accounts, sid, command_id, **extra):
    return dict(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                expected_revision=console.objects_revision(sid), command_id=command_id,
                reason="Gecontroleerd tegen bron", **extra)


@pytest.mark.parametrize("participation", [None, "optional", "required"])
@pytest.mark.parametrize("backend", ["local", "postgres"])
def test_pdf_requires_passage_and_graph_review_after_restart(tmp_path, participation, backend, *, complete_postgres, production_console):
    if backend == "postgres":
        from tests.decision_graph_native_support import native_state
        state, _, _ = native_state(tmp_path, config=complete_postgres)
    else:
        state = lambda: _console(tmp_path, production_console=production_console)
    console = state()
    store = console.canonical_publication_store
    accounts = _accounts(console)
    receipt = ingest(console, accounts, participation)
    sid = receipt["snapshot_id"]
    assert receipt["content_kind"] == "pdf"
    assert receipt["class"] == "beslisboom"
    assert "decision_graph_unresolved" in console.consider_publish(
        actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)["blockers"]
    console.update_decision_graph(**command(console, accounts, sid, "initial-graph", graph=complete_graph(console, sid)))
    for o in console.snapshot_objects(sid):
        if o["object_type"] != "document":
            console.review_object(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                                  object_id=o["object_id"], decision="approve", **confirmed_type(o), assessment=affirmative_assessment(), evidence_not_applicable=True)
    graph = complete_graph(console, sid)
    cmd = command(console, accounts, sid, "graph-1", graph=graph)
    console.update_decision_graph(**cmd)
    assert console.update_decision_graph(**cmd)["idempotent"]
    console.confirm_decision_graph(**command(console, accounts, sid, "confirm-1"))
    console = state()
    result = console.consider_publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)
    assert ("decision_graph_review_incomplete" in result["blockers"]) == (participation == "required")
    if backend == "postgres":
        assert console.waiting_task_counts(accounts["researcher"]["account_id"])["review"] == 0
        if participation == "required":
            assert console.waiting_task_counts(accounts["reviewer"]["account_id"])["review"] == 1
    if participation == "required":
        secondary = accounts["reviewer"]["account_id"]
        cmd = command(console, accounts, sid, "confirm-2")
        cmd["actor_id"] = secondary
        with pytest.raises(ConsoleError, match="decision_graph_passage_review_required"):
            console.confirm_decision_graph(**cmd)
        for o in console.snapshot_objects(sid):
            if o["object_type"] != "document":
                console.approve_second_review(actor_id=secondary, snapshot_id=sid, object_id=o["object_id"], assessment=affirmative_assessment(), evidence_not_applicable=True)
        cmd["expected_revision"] = console.objects_revision(sid)
        console.confirm_decision_graph(**cmd)
        result = console.consider_publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)
        assert "decision_graph_review_incomplete" not in result["blockers"]


def test_policy_change_is_versioned_and_replay_safe(tmp_path, *, production_console):
    from tests.test_review_participation_management import change
    from src.review.review_policy_v1 import object_policy
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    rev = console.objects_revision(sid)
    extra = dict(command_id="policy-1", expected_revision=rev)
    change(console, accounts, sid, "add_required", accounts["reviewer"]["account_id"], **extra)
    assert change(console, accounts, sid, "add_required", accounts["reviewer"]["account_id"], **extra)["idempotent"]
    with pytest.raises(ConsoleError, match="participation_command_conflict"):
        change(console, accounts, sid, "add_optional", accounts["reviewer"]["account_id"], **extra)
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        change(console, accounts, sid, "archive", accounts["reviewer"]["account_id"], expected_revision=rev)
    console = _console(tmp_path, production_console=production_console)
    p = console._envelope(sid)["review_policy"]
    assert p["revision"] == 2
    assert all(object_policy(o) == p for o in console.snapshot_objects(sid))


def test_text_cannot_replace_graphic_evidence(tmp_path, *, production_console):
    from tests.decision_tree_test_support import correct_by_annotation
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    before = complete_graph(console, sid)
    graph = deepcopy(before)
    graph["edges"][0]["evidence_ids"] = graph["nodes"][0]["evidence_ids"]
    with pytest.raises(ConsoleError, match="decision_graph_annotation_correction_required"):
        console.update_decision_graph(**command(console, accounts, sid, "bad-graph", graph=graph))
    text = graph["nodes"][0]["evidence_ids"]

    def cite_text(entries):
        entries["connections"][0]["evidence_ids"] = text
    correct_by_annotation(console, accounts["researcher"]["account_id"], sid, cite_text)
    corrected = console._tree_envelope(sid, envelope=console._envelope(sid))["decision_graph"]
    assert corrected["edges"] == [] and before["edges"]
    assert any(code.startswith("relation_evidence_missing:") for code in corrected["unresolved"])
    assert "decision_graph_unresolved" in console.consider_publish(
        actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)["blockers"]


def test_graph_review_form_and_class_conversion_cannot_drop_routes(tmp_path, *, production_app, production_console):
    from fastapi.testclient import TestClient
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    with TestClient(production_app(console), base_url="https://testserver") as client:
        client.post("/login", data={"username": "researcher.anne", "password": "anne-secret"})
        response = client.get("/review/decision-graph", params={"document": sid})
        assert response.status_code == 200, response.text
        assert "Beslisroutes beoordelen" in response.text
        assert 'name="node_mode"' not in response.text
        response = client.get("/source-selection", params={"document": sid, "task": "graph"})
        # Routes of an annotated tree change through the annotation, not a route editor.
        assert "Annotatie bekijken of aanpassen" in response.text
        assert "Lijnbewijs" not in response.text
        response = client.get("/review/policy", params={"document": sid})
        assert response.status_code == 200, response.text
        assert "Primaire reviewer" in response.text
    before = deepcopy(console._envelope(sid))
    with pytest.raises(ConsoleError, match="decision_graph_class_change_requires_successor"):
        console.promote_class(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                              new_class="richtlijn")
    assert console._envelope(sid) == before


def finish(console, accounts, sid):
    console.update_decision_graph(**command(console, accounts, sid, "draft", graph=complete_graph(console, sid)))
    for o in console.snapshot_objects(sid):
        if o["object_type"] != "document":
            console.review_object(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                                  object_id=o["object_id"], decision="approve", **confirmed_type(o), assessment=affirmative_assessment(), evidence_not_applicable=True)
    console.update_decision_graph(**command(console, accounts, sid, "endpoints", graph=complete_graph(console, sid)))
    console.confirm_decision_graph(**command(console, accounts, sid, "confirmed"))


def test_durable_release_keeps_graph_out_of_prose_and_restarts(tmp_path, monkeypatch, *, production_console):
    from src.vorming.decision_graph_v1 import read_active_graph
    from tests.test_durable_publication_console_v1 import MemorySourceStore

    source = MemorySourceStore()

    def state():
        from tests.decision_tree_test_support import install_fragment_proposer
        return install_fragment_proposer(production_console(processing_binder=bind_fixture_selections,
            root=tmp_path, source_store=tmp_path / "sources", runtime=tmp_path / "runtime",
            immutable_source_store=source))
    console = state()
    store = console.canonical_publication_store
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    finish(console, accounts, sid)
    result = console.publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)
    assert result["status"] == "PASS", result
    graph = read_active_graph(store, source, sid)
    assert graph["applicability"] == "not_evaluated"
    assert len(graph["graph"]["edges"]) == 1
    assert console._projection_from_authority() == []
    from fastapi.testclient import TestClient
    from src.product_api_v1 import create_product_app
    from src.usage_ledger_v1 import UsageLedger
    from tests.test_product_api_postgres_authority_v1 import _paths, _registry, KEY
    paths = _paths(tmp_path)
    client = TestClient(create_product_app("real", paths=paths, tenant_registry=_registry(),
        canonical_publication_store=store, immutable_source_store=source,
        usage_ledger=UsageLedger(paths.usage_db)))
    endpoint = f"/v1/decision-graphs/{sid}"
    assert client.get(endpoint).status_code == 401
    headers = {"Authorization": f"Bearer {KEY}"}
    response = client.get(endpoint, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["graph"] == graph["graph"]
    assert response.json()["applicability"] == "not_evaluated"
    assert response.json()["generation_enabled"] is False
    assert "reviews" not in response.json()
    review_evidence = store.release_for_snapshot(sid)["decision_graph_release"]["reviews"]
    assert review_evidence
    restarted = state()
    restarted.reconcile_durable_publications()
    reopened_store = restarted.canonical_publication_store
    assert reopened_store.release_for_snapshot(sid)["decision_graph_release"]["reviews"] == review_evidence
    assert read_active_graph(reopened_store, source, sid) == graph
    assert restarted.publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)["release_id"] == result["release_id"]
    with pytest.raises(ConsoleError, match="published_working_revision_immutable"):
        restarted.change_review_policy(**command(restarted, accounts, sid, "new-policy", policy=policy(accounts, "required")))
    # Registry withdrawal removes the graph immediately; immutable evidence survives.
    render = JSONResponse.render

    def withdraw_after_render(response, content):
        body = render(response, content)
        if response.status_code == 200 and "graph" in content:
            restarted.withdraw_document(actor_id=accounts['publisher']['account_id'], snapshot_id=sid,
                                        expected_release_id=result['release_id'], reason='Graph withdrawal proof')
        return body

    monkeypatch.setattr(JSONResponse, "render", withdraw_after_render)
    blocked = client.get(endpoint, headers=headers)
    assert blocked.status_code == 503
    assert blocked.json() == {"detail": {"code": "publication_authority_changed"}}
    assert read_active_graph(store, source, sid) is None
    assert client.get(endpoint, headers=headers).status_code == 404
    assert store.release_for_snapshot(sid)["decision_graph_release"]["graph"] == graph["graph"]


def test_route_change_invalidates_passages_and_reextract_preserves_policy(tmp_path, *, production_console):
    from tests.decision_tree_test_support import correct_by_annotation
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    finish(console, accounts, sid)
    graph = complete_graph(console, sid)
    graph["edges"] = []
    with pytest.raises(ConsoleError, match="decision_graph_annotation_correction_required"):
        console.update_decision_graph(**command(console, accounts, sid, "bypass-route", graph=graph))

    def separate_routes(entries):
        entries["connections"] = []
        entries["units"][1]["entry"] = True
        entries["units"][0]["role"] = "outcome"
    correct_by_annotation(console, accounts["researcher"]["account_id"], sid, separate_routes)
    assert not any(r["valid"] for r in console.object_review_bindings(sid))
    console.update_decision_graph(**command(console, accounts, sid, "corrected-route", graph=complete_graph(console, sid)))
    with pytest.raises(ConsoleError, match="decision_graph_passage_review_required"):
        console.confirm_decision_graph(**command(console, accounts, sid, "cannot-skip"))
    before = deepcopy(console.snapshot_objects(sid))
    retained_graph = deepcopy(console._tree_envelope(sid, envelope=console._envelope(sid))["decision_graph"])
    assert retained_graph["edges"] == [] and len(retained_graph["entrypoints"]) == 2
    history = deepcopy(console._load_objects(sid, remember=False))
    with pytest.raises(ConsoleError, match="decision_tree_annotation_required|pre_review_retry_existing_work"):
        console.reextract_unpublished(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid)
    assert console.snapshot_objects(sid) == before
    assert console._load_objects(sid, remember=False) == history
    assert console._envelope(sid)["review_policy"] == policy(accounts)
    assert all(o["metadata"]["review_policy"] == policy(accounts) for o in console.snapshot_objects(sid))
    assert console._tree_envelope(sid, envelope=console._envelope(sid))["decision_graph"] == retained_graph


def test_ingest_command_deduplicates_and_rejects_changed_payload(tmp_path, *, production_console):
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    kwargs = dict(data=source_pdf(), filename="source.pdf", content_type="application/pdf",
                  named_reviewers=[], review_policy=policy(accounts), command_id="one-upload")
    receipt = _ingest_boom(console, accounts, **kwargs)
    restarted = _console(tmp_path, production_console=production_console)
    assert _ingest_boom(restarted, accounts, **kwargs)["snapshot_id"] == receipt["snapshot_id"]
    assert len(restarted.list_envelopes()) == 1
    with pytest.raises(ConsoleError, match="ingest_command_conflict"):
        _ingest_boom(restarted, accounts, **{**kwargs, "title": "Different"})


def test_native_postgres_graph_publication_restart_and_withdrawal(tmp_path, *, complete_postgres):
    from datetime import datetime, timedelta
    from tests.decision_graph_native_support import native_state
    from src.vorming.decision_graph_v1 import read_active_graph
    state, store, source = native_state(tmp_path, config=complete_postgres)
    console = state()
    suffix = uuid.uuid4().hex[:10]
    accounts = {name: console.create_account(username=f"{name}-{suffix}", password="test-only-local-secret", roles=roles)
                for name, roles in [("researcher", ("researcher", "reviewer")), ("reviewer", ("reviewer",)), ("publisher", ("publisher",))]}
    sid = ingest(console, accounts)["snapshot_id"]
    finish(console, accounts, sid)
    result = console.publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)
    assert result["status"] == "PASS", result
    before = read_active_graph(store, source, sid)
    restarted = state()
    assert restarted._envelope(sid)["review_policy"] == policy(accounts)
    assert read_active_graph(store, source, sid) == before
    env = restarted._envelope(sid)
    published_at = datetime.fromisoformat(store.release_for_snapshot(sid)["published_at"])
    store.withdraw_logical_document(logical_document_id=env["logical_document_id"], expected_release_id=result["release_id"],
        actor="test-reviewer", reason="Test withdrawal", withdrawn_at=(published_at + timedelta(seconds=1)).isoformat())
    assert read_active_graph(store, source, sid) is None
    assert store.release_for_snapshot(sid)["decision_graph_release"]["graph"] == before["graph"]


def test_unavailable_tree_reader_prevents_release(tmp_path, production_console, monkeypatch):
    from tests.decision_tree_test_support import install_fragment_proposer
    from tests.test_durable_publication_console_v1 import MemorySourceStore

    console = install_fragment_proposer(production_console(
        processing_binder=bind_fixture_selections, root=tmp_path, source_store=tmp_path / "sources",
        runtime=tmp_path / "runtime", immutable_source_store=MemorySourceStore()))
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    finish(console, accounts, sid)
    actor = accounts["publisher"]["account_id"]
    store = console.canonical_publication_store
    revision = console.objects_revision(sid)
    initial = console.consider_publish(actor_id=actor, snapshot_id=sid)
    assert initial["publication_ready"] is True, initial["blockers"]

    def missing(self):
        raise AttributeError("_tree_envelope")

    def unavailable(*args, **kwargs):
        raise ConsoleError("workflow_document_unavailable")

    for reader, error in ((property(missing), AttributeError), (unavailable, ConsoleError)):
        with monkeypatch.context() as patch:
            patch.setattr(type(console), "_tree_envelope", reader)
            patch.setattr(store, "persist_published_release",
                          lambda **kwargs: pytest.fail("unavailable tree must not reach release writer"))
            readiness = console.consider_publish(actor_id=actor, snapshot_id=sid)
            assert readiness["authority_error"] == error.__name__
            assert readiness["publication_ready"] is False
            assert readiness["technical_blockers"] == ["readiness_authority_unavailable"]
            refused = console.publish(actor_id=actor, snapshot_id=sid)
            assert refused["status"] == "BLOCKED"
            assert refused["blockers"] == ["readiness_authority_unavailable"]
            assert refused["cutover"] is False
        assert store.release_for_snapshot(sid) is None
        assert console.objects_revision(sid) == revision
