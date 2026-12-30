"""The single decision-tree route in the real console, plus retired-route boundaries.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: kwaliteit
# release-control-evidence: releasebewijs
# release-control-evidence: slop
"""
from __future__ import annotations

from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

import ast
from copy import deepcopy
from pathlib import Path

import pytest

from src.vorming.decision_graph_v1 import read_active_graph, verify_source_evidence
from src.vorming.decision_unit_construction_v1 import CONTRACT as LEGACY_CONTRACT, KEY as LEGACY_KEY, unit_issues
from src.integrity_kernel import stable_hash, stamp_canonical_hashes
from src.operations_console_v1 import ConsoleError
from tests.semantic_fixture_support import install_fixture_history
from tests.test_decision_graph_chain import _accounts, _console, _ingest_boom, command, complete_graph, ingest, policy
from tests.decision_tree_test_support import confirmed_type

ROOT = Path(__file__).resolve().parents[1]


def _objects(console, sid):
    return [o for o in console.snapshot_objects(sid) if o["object_type"] != "document"]


def test_pdf_and_export_trees_are_formed_by_the_annotation_route_and_record_it(tmp_path, *, production_console):
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    pdf = ingest(console, accounts)["snapshot_id"]
    export = _ingest_boom(console, accounts, review_policy=policy(accounts), named_reviewers=[])["snapshot_id"]
    for sid in (pdf, export):
        envelope = console._tree_envelope(sid, envelope=console._envelope(sid))
        formation = envelope["decision_tree_formation"]
        assert formation["route"] == "decision-tree-annotation-v1" and formation["model"] is None
        assert formation["actor"] == accounts["researcher"]["account_id"]
        assert "decision_unit_contract" not in envelope
        assert envelope["decision_graph"]["unresolved"][0] == "human_route_confirmation_required"
        for obj in _objects(console, sid):
            semantic = obj["metadata"]["semantic_passage"]
            assert semantic["formation_mode"] == "decision-tree-annotation-v1"
            assert obj["object_id"].startswith(f'{envelope["document_id"]}-sem-')
            assert LEGACY_KEY not in obj["metadata"]
            assert obj["metadata"]["human_annotation"]["annotation_id"]
    # Export-stated proposals survive as proposals for the reviewer to confirm.
    outcome = next(o for o in _objects(console, export) if o["content"]["clean_text"] == "Verwijs naar de valpoli.")
    question = next(o for o in _objects(console, export) if o["content"]["clean_text"] == "Is er een verhoogd valrisico?")
    assert outcome["proposed_object_type"] == "outcome"
    assert [(r["relation_type"], r["target_object_id"], r["confirmed"]) for r in outcome["relations"]] == [
        ("applies_if", question["object_id"], False)]


def test_forensic_export_recognises_human_decision_tree_selections(tmp_path, *, production_console):
    from src.forensic_trace_v1 import load_evidence, trace
    from src.vorming.processing_evidence_export_v1 import processing_evidence_zip

    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = _ingest_boom(console, accounts, review_policy=policy(accounts), named_reviewers=[])["snapshot_id"]
    objects, revision = console.snapshot_objects_and_revision(sid)
    envelope = console._processing_history_envelope(sid)
    path = tmp_path / "tree-evidence.zip"
    path.write_bytes(processing_evidence_zip(snapshot_id=sid, revision=revision, envelope=envelope,
                                            objects=objects, source_reader=console._prepared_review_source))
    result = trace(load_evidence(path))
    outcome = next(row for row in result["records"]
                   if row["source"].get("raw_text") == "Verwijs naar de valpoli.")
    assert outcome["source_span_id"]
    assert outcome["formation"]["selection_origin"] == "human_annotation"
    assert outcome["provider"]["status"] == "not_applicable"


def test_unannotated_tree_has_no_objects_and_a_quoted_unit_is_refused(tmp_path, *, production_console):
    from uuid import uuid4
    from src.vorming import human_annotation_v1 as annotation
    from tests.decision_tree_test_support import annotation_entries
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    actor = accounts["researcher"]["account_id"]
    sid = console.receive_source(actor_id=actor, filename="source.pdf", data=__import__(
        "tests.test_decision_graph_chain", fromlist=["source_pdf"]).source_pdf(), content_type="application/pdf",
        ingest_kind="new", title="Bron", version="1.0", date="2026-11-28", live_url="", class_="beslisboom",
        family="test", named_reviewers=[], review_policy=policy(accounts))["snapshot_id"]
    envelope = console._envelope(sid)
    assert console.snapshot_objects(sid) == [] and "decision_graph" not in envelope
    with pytest.raises(ConsoleError, match="decision_tree_annotation_required"):
        console.reserve_source_selection(actor_id=actor, snapshot_id=sid, command_id="model",
                                         expected_revision=console.objects_revision(sid))
    scope = {"actor_id": actor, "snapshot_id": sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    row, fragments = annotation._read_set(console, sid)
    entries = annotation_entries(fragments, row["extraction"]["tree_source"])
    # Only the server reads the literal text from the frozen source.
    entries["units"][0]["quoted_text"] = "Verzonnen tekst."
    with pytest.raises(Exception, match="decision_annotation_unit_invalid"):
        annotation.save(console, **scope, annotation_id=str(uuid4()), command_id=str(uuid4()), expected_revision=0,
                        expected_generation=view["generation"], expected_objects_revision=console.objects_revision(sid),
                        extraction_hash=view["extraction_hash"], normalization=view["normalization"], selection=entries)
    assert console.snapshot_objects(sid) == []


def test_released_route_graph_is_read_whole_and_tampering_is_rejected(tmp_path, *, production_console):
    from tests.decision_tree_test_support import install_fragment_proposer
    from tests.test_durable_publication_console_v1 import MemorySourceStore

    source = MemorySourceStore()

    def state():
        return install_fragment_proposer(production_console(processing_binder=bind_fixture_selections,
            root=tmp_path, source_store=tmp_path / "sources", runtime=tmp_path / "runtime",
            immutable_source_store=source))
    console = state()
    store = console.canonical_publication_store
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    console.update_decision_graph(**command(console, accounts, sid, "graph", graph=complete_graph(console, sid)))
    for obj in _objects(console, sid):
        console.review_object(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                              object_id=obj["object_id"], decision="approve", **confirmed_type(obj), assessment=affirmative_assessment(), evidence_not_applicable=True)
    console.update_decision_graph(**command(console, accounts, sid, "graph-2", graph=complete_graph(console, sid)))
    console.confirm_decision_graph(**command(console, accounts, sid, "confirm"))
    result = console.publish(actor_id=accounts["publisher"]["account_id"], snapshot_id=sid)
    assert result["status"] == "PASS", result
    payload = read_active_graph(store, source, sid)
    restarted = state()
    restarted.reconcile_durable_publications()
    assert read_active_graph(store, source, sid) == payload
    released = deepcopy(store.release_for_snapshot(sid)["decision_graph_release"])
    original = deepcopy(released)
    for tamper in ("text", "span", "mode", "review"):
        target = next(o for o in released["objects"] if o["object_type"] != "document")
        if tamper == "text":
            target["content"]["clean_text"] += " Altijd."
        elif tamper == "span":
            target["metadata"]["semantic_passage"]["spans"][0]["end"] -= 1
        elif tamper == "mode":
            released["graph"]["nodes"][0]["mode"] = "context"
        else:
            released["reviews"] = []
        def persist_fixture(value):
            from psycopg.types.json import Jsonb
            with store._connect() as connection:
                connection.execute("UPDATE audit_events SET details=jsonb_set(details,'{decision_graph_release}',%s::jsonb) "
                                   "WHERE entity_id=%s AND event_type='release_published'",
                                   (Jsonb(value), result['release_id']))
        persist_fixture(released)
        with pytest.raises(ValueError, match="decision_graph_release_invalid|decision_graph_release_mismatch"):
            read_active_graph(store, source, sid)
        persist_fixture(original)
        released = deepcopy(original)


def _legacy_fixture(console, sid):
    """A persisted pre-cutover unit: evidence in the retired contract, no route marker."""
    envelope = console._envelope(sid)
    path, _ = console._verified_source_bytes(envelope)
    fragments = {f["fragment_id"]: f for f in console._read_source_fragments(envelope, path)}
    rows = console._load_objects(sid, remember=False)
    current = {(o["object_id"], o["object_version"]) for o in console.snapshot_objects(sid)}
    for row in rows:
        if row["object_type"] == "document" or (row["object_id"], row["object_version"]) not in current:
            continue
        refs = row["provenance"]["source_fragments"]
        fragment = fragments[refs[0]["raw_object_id"]]
        text = fragment["clean_text"]
        row["metadata"].pop("semantic_passage")
        row["provenance"]["source_fragments"] = refs[:1]
        row["content"]["clean_text"] = row["content"]["raw_text"] = text
        row["metadata"][LEGACY_KEY] = {
            "contract": LEGACY_CONTRACT, "separator": "\n", "literal_hash": stable_hash(text),
            "role": "action", "reason_codes": [], "grouping_evidence": [],
            "spans": [{"fragment_id": fragment["fragment_id"], "start": 0, "end": len(text),
                       "fragment_text_hash": stable_hash(text), "source_fragment_hash": fragment["fragment_hash"],
                       "text_sha256": stable_hash(text), "locator": deepcopy(fragment["source_locator"])}]}
        stamp_canonical_hashes(row)
    install_fixture_history(console, sid, rows, predates_annotation=True)
    legacy = deepcopy(envelope)
    for key in ("decision_tree_formation", "decision_tree_construction"):
        legacy.pop(key)
    legacy["decision_unit_contract"] = LEGACY_CONTRACT
    console._envelopes[sid] = legacy
    console._save_envelopes()
    return legacy


def test_retired_route_work_stays_readable_but_is_never_re_formed(tmp_path, monkeypatch, *, production_console):
    from tests.historical_receipt_support import historical_receipt
    historical_receipt(monkeypatch, tasks=False)
    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)["snapshot_id"]
    legacy = _legacy_fixture(console, sid)
    # Historical reading reconstructs evidence only: no formation, no materialiser.
    import src.vorming.knowledge_materialisation_v1 as materialiser

    def forbidden(*_args, **_kwargs):
        raise AssertionError("historical read invoked formation")
    monkeypatch.setattr(materialiser, "materialise_knowledge_candidates", forbidden)
    monkeypatch.setattr(console, "_fragments_and_spec", forbidden)
    verify_source_evidence(console, legacy)
    for obj in _objects(console, sid):
        assert unit_issues(obj) in ([], ["decision_unit_incomplete"])
    target = _objects(console, sid)[0]
    before = deepcopy(console.snapshot_objects(sid))
    # Neither the annotation that now owns this source nor the retired unit contract
    # lets a passage edit re-form the unit.
    with pytest.raises(ConsoleError, match="annotation_source_owned|decision_unit_legacy_revision_retired"):
        console.correct_object(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                               object_id=target["object_id"], expected_revision=console.objects_revision(sid),
                               patch={"reason": "Bron", "operations": [
                                   {"op": "set", "path": "content.clean_text", "value": "Bespreek"}]})
    with pytest.raises(ConsoleError, match="decision_tree_annotation_required|decision_tree_model_route_retired"):
        console.reextract_unpublished(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid)
    assert console.snapshot_objects(sid) == before


def test_retired_formation_code_is_gone_and_unreachable():
    """Import graph and symbol proof; text search alone cannot cover dynamic calls."""
    import importlib
    import src.vorming.decision_unit_construction_v1 as legacy
    import src.review.beslisboom_path_v1 as boom
    import src.vorming.decision_graph_v1 as graph
    for name in ("construction_spec", "groups", "record", "rebuild_for_revision", "add_layout", "source_lines"):
        assert not hasattr(legacy, name)
    assert not hasattr(boom, "boom_spec_from_fragments")
    assert not hasattr(graph, "prepare_graph")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("src.pdf_route_proposals_v1")
    retired = {"construction_spec", "boom_spec_from_fragments", "prepare_graph", "propose_routes",
               "rebuild_for_revision", "pdf_route_proposals_v1"}
    for path in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names |= {a.name.split(".")[-1] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                  for a in n.names}
        names |= {(n.module or "").split(".")[-1] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not names & retired, (path.name, names & retired)
