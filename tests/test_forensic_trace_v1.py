"""Forensic trace v1. The Smetten background case stays a RED baseline."""
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
import csv
import io
import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sys

from src.forensic_trace_v1 import (
    UNKNOWN, compare_traces, current_reconstruction_identity, evidence_from_stored, independent_source_lineage_acceptance, load_evidence, load_gold, rows_for_export, trace, write_outputs,
)
from src.vorming.processing_evidence_export_v1 import processing_evidence_tables, processing_evidence_zip


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "tests/fixtures/forensic/smetten_background_v3.json"
GOLD = ROOT / "tests/fixtures/forensic/smetten-gold.json"
QUIZ = "Om de implementatie van de richtlijn te bevorderen heeft de werkgroep vijf vragen voor de kennisquiz opgesteld."


def _graded():
    return trace(load_evidence(EVIDENCE), load_gold(GOLD))


def test_background_is_not_answer_bearing():
    """Diagnostic baseline stays RED. This test must fail if V3 is silently painted green."""
    result = _graded()
    row = result["divergences"][0]
    assert row["case_id"] == "SMETTEN-BG-QUIZ"
    assert row["verdict"] == "FAIL"
    assert row["first_divergence_stage"] == "provider_decision"
    assert row["divergence_class"] == "semantic"
    assert row["actual_provider_decision"] == "selected"
    assert row["actual_proposed_object_type"] == "explanation"
    assert row["expected_function"] == "background"
    assert row["expected_object_type"] is None
    record = next(item for item in result["records"] if item["expectation"])
    assert record["provider"]["proposed_object_type"] == "explanation"
    assert record["validation"]["validator_result"] == "accepted"
    assert record["transformation"]["object_id"] == "obj-quiz"
    assert record["admission"]["gate_result"] == "allowed"
    assert record["review_projection"]["shown_as_review_candidate"] is True
    assert record["source"]["raw_text"] == QUIZ
    assert result["summary"]["comparison"] == "compared"
    assert result["summary"]["identity"]["passage_formation_mode"] == "semantic-source-bound-v3"
    assert result["summary"]["identity"]["deployed_commit"] == "8007b11d1f662f0151551b6647280d21d0ae9603"


def test_same_trace_three_times_is_byte_identical(tmp_path):
    payloads = []
    for index in range(3):
        directory = tmp_path / str(index)
        result = _graded()
        write_outputs(result, directory)
        payloads.append((directory / "forensic_trace.jsonl").read_bytes())
        payloads.append((directory / "forensic_summary.json").read_bytes())
        payloads.append((directory / "first_divergence.csv").read_bytes())
    assert payloads[0] == payloads[3] == payloads[6]
    assert payloads[1] == payloads[4] == payloads[7]
    assert payloads[2] == payloads[5] == payloads[8]
    text = payloads[0].decode()
    assert "UNKNOWN" not in text.split("provider")[0]
    assert QUIZ in text


def test_definition_control_can_pass_without_clearing_the_background_defect():
    evidence = load_evidence(EVIDENCE)
    gold = load_gold(GOLD)
    gold["cases"].append({
        "case_id": "SMETTEN-DEF-CONTROL",
        "source_sha256": evidence["identity"]["source_sha256"],
        "source_reconstruction_hash": evidence["identity"]["source_reconstruction_hash"],
        "source_fragment_ids": ["smetten-definition"],
        "start": 0,
        "end": 83,
        "expected_source_function": "answer_bearing",
        "expected_answer_bearing": True,
        "expected_object_type": "definition",
    })
    rows = {row["case_id"]: row for row in trace(evidence, gold)["divergences"]}
    assert rows["SMETTEN-BG-QUIZ"]["verdict"] == "FAIL"
    assert rows["SMETTEN-DEF-CONTROL"]["verdict"] == "PASS"
    assert rows["SMETTEN-DEF-CONTROL"]["first_divergence_stage"] is None


def test_identity_mismatch_stops_before_content_comparison():
    gold = load_gold(GOLD)
    gold["expected_identity"]["passage_formation_mode"] = "semantic-source-bound-v4"
    result = trace(load_evidence(EVIDENCE), gold)
    assert result["summary"]["comparison"] == "TRACE_IDENTITY_MISMATCH"
    assert result["summary"]["mismatched_identity_fields"] == ["passage_formation_mode"]
    assert result["divergences"][0]["verdict"] == "TRACE_IDENTITY_MISMATCH"
    assert result["divergences"][0]["first_divergence_stage"] == "identity"
    assert result["divergences"][0]["actual_proposed_object_type"] is None
    assert all(record["first_divergence"] is None for record in result["records"])


def test_same_text_with_another_fragment_is_not_a_match():
    evidence = load_evidence(EVIDENCE)
    decoy = deepcopy(evidence["spans"][0])
    decoy["source_fragment_ids"] = ["smetten-quiz-decoy"]
    decoy["source"]["source_fragment_ids"] = ["smetten-quiz-decoy"]
    decoy["transformation"]["object_id"] = "obj-decoy"
    evidence["spans"] = [decoy]
    result = trace(evidence, load_gold(GOLD))
    assert result["divergences"][0]["verdict"] == "UNLOCATED"
    assert result["divergences"][0]["first_divergence_stage"] == "source"
    assert "obj-decoy" not in json.dumps(result["divergences"])


def test_changed_reconstruction_is_not_compared_by_text():
    gold = load_gold(GOLD)
    gold["cases"][0]["source_reconstruction_hash"] = "other-reconstruction"
    result = trace(load_evidence(EVIDENCE), gold)
    assert result["divergences"][0]["verdict"] == "INCOMPATIBLE_RECONSTRUCTION"
    assert result["divergences"][0]["actual_proposed_object_type"] is None


def test_missing_provider_evidence_stays_incomplete():
    evidence = load_evidence(EVIDENCE)
    evidence["evidence_completeness"] = "partial"
    evidence["omitted_evidence"] = ["provider"]
    evidence["spans"][0]["provider"] = {"status": "unknown"}
    result = trace(evidence, load_gold(GOLD))
    row = result["divergences"][0]
    assert row["verdict"] == "INCOMPLETE"
    assert row["first_divergence_stage"] == "provider_decision"
    assert row["actual_proposed_object_type"] is None
    assert result["summary"]["trace_evidence_status"] == "partial"
    assert result["summary"]["omitted_evidence"] == ["provider"]


def test_correct_background_assessment_passes_and_does_not_invent_an_object():
    evidence = load_evidence(EVIDENCE)
    span = evidence["spans"][0]
    span["provider"] = {
        "status": "recorded", "provider_call_id": "call-1", "selected": False,
        "proposed_object_type": None, "source_assessment_role": "background",
        "proposal_ref": "proposal.source_assessments[0]",
    }
    span["transformation"] = {
        "status": "recorded", "object_id": None, "object_version": None,
        "canonical_object_hash": None, "proposed_object_type": None,
    }
    span["source_accountability"] = {
        "status": "recorded", "source_role": "background", "passage_disposition": "excluded_with_reason",
    }
    span["review_projection"] = {
        "status": "recorded", "shown_as_review_candidate": False,
        "review_status": None, "review_decision": None,
    }
    result = trace(evidence, load_gold(GOLD))
    assert result["divergences"][0]["verdict"] == "PASS"
    assert result["divergences"][0]["actual_provider_decision"] == "not_selected"


def test_differential_reports_object_removed_without_coupling_other_text(tmp_path):
    evidence = load_evidence(EVIDENCE)
    gold = load_gold(GOLD)
    base = trace(evidence, gold)
    candidate_evidence = deepcopy(evidence)
    candidate_evidence["notes"] = "synthetic candidate recording, not a product run and not V4"
    span = candidate_evidence["spans"][0]
    span["provider"]["selected"] = False
    span["provider"]["proposed_object_type"] = None
    span["provider"]["source_assessment_role"] = "background"
    span["transformation"]["object_id"] = None
    span["transformation"]["proposed_object_type"] = None
    candidate = trace(candidate_evidence, gold)
    diff = compare_traces(base, candidate)
    quiz_id = base["divergences"][0]["source_span_id"]
    assert diff["comparison"] == "differential"
    assert quiz_id in diff["objects_removed"]
    assert quiz_id in diff["first_divergence_changed"]
    assert diff["spans_only_in_candidate"] == []
    other = deepcopy(candidate_evidence)
    other["identity"]["source_reconstruction_hash"] = "different"
    refused = compare_traces(base, trace(other, gold))
    assert refused["comparison"] == "incompatible_reconstruction"


def test_differential_does_not_report_unknown_or_conflicting_objects_as_changes():
    evidence = load_evidence(EVIDENCE)
    base = trace(evidence)
    span_id = next(row["source_span_id"] for row in base["records"]
                   if row["transformation"].get("object_id") == "obj-quiz")
    for status in ("unknown", "conflict"):
        partial = deepcopy(evidence)
        partial["spans"][0]["transformation"] = {"status": status}
        candidate = trace(partial)
        before = compare_traces(base, candidate)
        after = compare_traces(candidate, base)
        assert before["objects_removed"] == after["objects_added"] == []
        assert before["object_type_changed"] == after["object_type_changed"] == []
        assert span_id in before["object_presence_unknown"]
        assert span_id in after["object_presence_unknown"]


def test_cli_writes_the_red_baseline_offline(tmp_path):
    output = tmp_path / "trace"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/trace_recorded_formation.py"),
         str(EVIDENCE), "--gold", str(GOLD), "--output", str(output)],
        check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    summary = json.loads((output / "forensic_summary.json").read_text(encoding="utf-8"))
    assert summary["verdicts"] == {"FAIL": 1}
    rows = list(csv.DictReader(io.StringIO((output / "first_divergence.csv").read_text(encoding="utf-8-sig"))))
    assert rows[0]["first_divergence_stage"] == "provider_decision"
    assert rows[0]["verdict"] == "FAIL"
    table = (output / "forensic_trace.csv").read_text(encoding="utf-8-sig")
    assert QUIZ in table
    assert "obj-quiz" in table


def test_export_projection_does_not_invent_a_missing_object_or_source_span():
    envelope = {"semantic_replay": {
        "identity": {"components": {
            "source_sha256": "abc",
            "source_blocks_hash": "reconstruction",
            "semantic_contract_version": "semantic-source-bound-v3",
        }},
        "validation": "passed",
        "proposal": {"objects": [{
            "proposed_object_type": "explanation",
            "spans": [{"block_id": "b1", "start": 0, "end": 111}],
        }], "source_assessments": [{
            "span": {"block_id": "b2", "start": 0, "end": 8},
            "role": "background",
            "reason": "historical_context",
        }]},
        "provider_evidence": {"task_policy": "bounded-formation-v1", "tasks": [{
            "task_id": "task-b1", "phase": "select", "status": "completed",
            "target_spans": [{"block_id": "b1", "start": 0, "end": 111}],
        }]},
    }}
    tables, manifest = processing_evidence_tables(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    by_type = {row["proposed_object_type"]: row for row in tables["forensic_trace"]}
    selected = by_type["explanation"]
    assert selected["provider_decision"] == "selected"
    assert selected["task_id"] == "task-b1"
    assert selected["object_id"] in ("", None)
    assert selected["source_text"] == UNKNOWN
    assert selected["source_span_id"] == UNKNOWN
    assessed = by_type[None]
    assert assessed["provider_decision"] == "not_selected"
    assert assessed["source_assessment_role"] == "background"
    status = next(row for row in manifest if row["dataset"] == "forensic_trace.csv")
    assert status["availability"] == "partial"
    assert "not a new authority" in status["limitation"].lower() or "Not a source-span" in status["limitation"] or "Not approval" in status["limitation"]


def test_zip_reload_keeps_partial_status(tmp_path):
    envelope = {"semantic_replay": {
        "validation": "passed",
        "proposal": {"objects": [{"proposed_object_type": "explanation", "spans": [
            {"block_id": "b1", "start": 0, "end": 4}]}]},
        "provider_evidence": {"tasks": []},
    }, "processing_attempts": [{"attempt_id": "a1", "state": "failed", "diagnostic": {
        "omitted_evidence": ["validator_input"], "source_hash": "abc"}}]}
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "evidence.zip"
    path.write_bytes(payload)
    evidence = load_evidence(path)
    assert evidence["evidence_completeness"] == "partial"
    assert "validator_input" in evidence["omitted_evidence"]
    assert evidence["spans"][0]["provider"]["proposed_object_type"] == "explanation"
    assert evidence["spans"][0]["transformation"]["object_id"] is None


def test_zip_without_object_inventory_cannot_confirm_an_object_is_absent(tmp_path):
    from zipfile import ZipFile

    proposal = {"objects": [{"proposed_object_type": "explanation",
                             "spans": [{"block_id": "b1", "start": 0, "end": 4}]}]}
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", objects=[],
                                      envelope={"semantic_replay": {"proposal": proposal, "validation": "passed"}})
    incomplete = tmp_path / "incomplete.zip"
    with ZipFile(io.BytesIO(payload)) as source, ZipFile(incomplete, "w") as target:
        for name in source.namelist():
            if name not in {"coverage.csv", "lineage.csv"}:
                target.writestr(name, source.read(name))
    item, = trace(load_evidence(incomplete))["records"]
    assert item["provider"]["selected"] is True
    assert item["transformation"]["status"] == "unknown"
    assert item["admission"]["status"] == "unknown"


def test_module_does_not_import_workflow_or_provider_clients():
    text = (ROOT / "src/forensic_trace_v1.py").read_text(encoding="utf-8")
    for banned in ("operations_console", "psycopg", "httpx", "docling", "openai", "requests"):
        assert banned not in text


def test_recorded_zip_roundtrip_joins_one_span_and_keeps_the_provider_divergence(tmp_path):
    """The acceptance path is the real export ZIP, not the handwritten fixture."""
    left = "  - Om de implementatie van de richtlijn te bevorderen"
    right = "heeft de werkgroep vijf vragen voor de kennisquiz opgesteld. "
    exact = left + " " + right
    decoy = exact.strip()
    json_text = '{"a": 1}'
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot",
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
                "extractor_version": "parser-1",
                "reconstruction_version": "reconstruction-1",
                "semantic_contract_version": "source-bound-fields-v2",
                "prompt_hash": "prompt",
                "schema_hash": "schema",
                "model_id": "model-1",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "explanation",
                "spans": [{"block_id": "block-quiz", "start": 120, "end": 190}],
            }]},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "deployed_commit": "8007b11d1f662f0151551b6647280d21d0ae9603",
                "task_policy": "bounded-formation-v1",
                "response": {"id": "call-1", "status": "completed", "output_text": "{}"},
                "tasks": [{
                    "task_id": "task-wide", "phase": "initial", "status": "completed",
                    "target_spans": [{"block_id": "block-quiz", "start": 0, "end": 500}],
                }],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-1", "source_hash": "source-sha",
            "source_fragments": [
                {"fragment_id": "frag-a", "raw_text": left, "clean_text": left, "source_page": 2, "source_locator": "p2"},
                {"fragment_id": "frag-b", "raw_text": right, "clean_text": right, "source_page": 2, "source_locator": "p2"},
                {"fragment_id": "frag-decoy", "raw_text": decoy, "clean_text": decoy, "source_page": 9, "source_locator": "p9"},
                {"fragment_id": "frag-json", "raw_text": json_text, "clean_text": json_text, "source_page": 1, "source_locator": "p1"},
            ],
        }],
    }
    objects = [{
        "object_id": "obj-quiz",
        "object_version": "1",
        "object_type": "explanation",
        "proposed_object_type": "explanation",
        "content": {"clean_text": exact, "raw_text": exact},
        "metadata": {
            "semantic_passage": {
                "selection_origin": "model_proposal",
                "formation_mode": "semantic-source-bound-v3",
                "spans": [{"block_id": "block-quiz", "start": 120, "end": 190}],
                "source_mapping": [
                    {"fragment_id": "frag-a", "raw_start": 0, "raw_end": len(left), "source_page": 2},
                    {"kind": "join_separator", "text": " ", "left_fragment_id": "frag-a", "right_fragment_id": "frag-b"},
                    {"fragment_id": "frag-b", "raw_start": 0, "raw_end": len(right), "source_page": 2},
                ],
            },
            "admission": {
                "gate_result": "allowed", "reason_codes": [],
                "field_formation_mode": "semantic-source-bound-v3",
            },
            "passage_register": {"status": "selected_as_candidate"},
        },
    }]
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=objects)
    path = tmp_path / "evidence.zip"
    path.write_bytes(payload)
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {
            "passage_formation_mode": "semantic-source-bound-v3",
            "deployed_commit": "8007b11d1f662f0151551b6647280d21d0ae9603",
        },
        "cases": [{
            "case_id": "SMETTEN-BG-QUIZ",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": "reconstruction-sha",
            "fragments": [
                {"fragment_id": "frag-a", "start": 0, "end": len(left)},
                {"fragment_id": "frag-b", "start": 0, "end": len(right)},
            ],
            "exact_raw_text": exact,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")
    output = tmp_path / "trace"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/trace_recorded_formation.py"),
         str(path), "--gold", str(gold_path), "--output", str(output)],
        check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    result = trace(load_evidence(path), gold)
    row = result["divergences"][0]
    assert row["verdict"] == "FAIL"
    assert row["first_divergence_stage"] == "provider_decision"
    assert row["divergence_class"] == "semantic"
    record = next(item for item in result["records"] if item.get("expectation"))
    assert record["source"]["raw_text"] == exact
    assert record["source"]["raw_text"].startswith("  - ")
    assert record["reconstruction"]["semantic_block_id"] == "block-quiz"
    assert record["reconstruction"]["block_start"] == 120
    assert record["formation"]["task_id"] == "task-wide"
    assert record["formation"]["link"] == "contained"
    assert record["provider"]["proposed_object_type"] == "explanation"
    assert record["validation"]["validator_result"] == "accepted"
    assert record["transformation"]["object_id"] == "obj-quiz"
    assert record["admission"]["gate_result"] == "allowed"
    assert record["review_projection"]["kind"] == "review_queue_projection"
    assert record["review_projection"]["shown_as_review_candidate"] is True
    assert record["review_projection"]["review_decision_status"] == "not_recorded"
    assert result["summary"]["identity"]["deployed_commit"] == "8007b11d1f662f0151551b6647280d21d0ae9603"
    assert result["summary"]["identity"]["passage_formation_mode"] == "semantic-source-bound-v3"
    json_span = next(item for item in result["records"] if (item.get("source") or {}).get("raw_text") == json_text)
    assert isinstance(json_span["source"]["raw_text"], str)
    assert json_span["source_span_id"] != record["source_span_id"]


def test_duplicate_span_evidence_merges_or_conflicts():
    evidence = load_evidence(EVIDENCE)
    other = deepcopy(evidence["spans"][0])
    other["provider"] = {
        "status": "recorded", "provider_call_id": "call-1", "selected": False,
        "proposed_object_type": None, "source_assessment_role": "context",
        "proposal_ref": "proposal.source_assessments[0]",
    }
    evidence["spans"].append(other)
    result = trace(evidence, load_gold(GOLD))
    assert result["summary"]["span_count"] == 2
    assert result["divergences"][0]["verdict"] == "CONFLICT"
    assert result["divergences"][0]["first_divergence_stage"] == "provider_decision"


def test_background_to_context_is_a_source_role_change():
    evidence = load_evidence(EVIDENCE)
    gold = load_gold(GOLD)
    base_evidence = deepcopy(evidence)
    span = base_evidence["spans"][0]
    span["provider"]["selected"] = False
    span["provider"]["proposed_object_type"] = None
    span["provider"]["source_assessment_role"] = "background"
    span["transformation"]["object_id"] = None
    span["transformation"]["proposed_object_type"] = None
    candidate_evidence = deepcopy(base_evidence)
    candidate_evidence["spans"][0]["provider"]["source_assessment_role"] = "context"
    diff = compare_traces(trace(base_evidence, gold), trace(candidate_evidence, gold))
    assert diff["source_role_changed"]
    assert diff["objects_removed"] == []


def test_missing_formation_mode_is_unavailable_not_a_false_mismatch():
    evidence = load_evidence(EVIDENCE)
    evidence["identity"]["passage_formation_mode"] = None
    gold = load_gold(GOLD)
    result = trace(evidence, gold)
    assert result["summary"]["comparison"] == "IDENTITY_UNAVAILABLE"
    assert result["summary"]["unavailable_identity_fields"] == ["passage_formation_mode"]
    assert result["divergences"][0]["actual_proposed_object_type"] is None


def _source_case(text, fragment_id):
    from src.vorming.semantic_passage_v1 import semantic_source_blocks
    fragment = {
        "fragment_id": fragment_id, "raw_text": text, "clean_text": text, "source_page": 1,
    }
    block = semantic_source_blocks([fragment])[0]
    return fragment, block


def _zip_trace(tmp_path, envelope, objects, gold):
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=objects)
    path = tmp_path / "evidence.zip"
    path.write_bytes(payload)
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/trace_recorded_formation.py"),
         str(path), "--gold", str(gold_path), "--output", str(tmp_path / "trace")],
        check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    return trace(load_evidence(path), gold)


def test_background_assessment_without_object_is_a_source_span(tmp_path):
    text = "Dit is achtergrond en geen aanbeveling."
    fragment, block = _source_case(text, "frag-bg")
    derived = current_reconstruction_identity([fragment])
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot", "source_sha256": "source-sha",
                "source_blocks_hash": derived["source_blocks_hash"],
                "reconstruction_version": derived["reconstruction_version"],
            }},
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": [{
                "span": {"block_id": block["block_id"], "start": 0, "end": len(block["text"])},
                "role": "background", "reason": "historical_context",
            }]},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "response": {"id": "call-bg", "status": "completed", "output_text": "{}"},
                "tasks": [{"task_id": "task-bg", "phase": "initial", "status": "completed",
                           "target_spans": [{"block_id": block["block_id"], "start": 0, "end": len(block["text"])}]}],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-bg", "source_hash": "source-sha",
            "semantic_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
            "source_fragments": [fragment],
        }],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
        "cases": [{
            "case_id": "BG-NO-OBJECT",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": derived["source_blocks_hash"],
            "fragments": [{"fragment_id": "frag-bg", "start": 0, "end": len(text)}],
            "exact_raw_text": text,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    result = _zip_trace(tmp_path, envelope, [], gold)
    row = result["divergences"][0]
    assert row["verdict"] == "PASS"
    assert row["first_divergence_stage"] is None
    record = next(item for item in result["records"] if item.get("expectation"))
    assert record["source_span_id"] not in (None, UNKNOWN)
    assert record["source"]["status"] == "recorded"
    assert record["source"]["raw_text"] == text
    assert record["reconstruction"]["status"] == "recorded"
    assert record["formation"]["status"] == "recorded"
    assert record["provider"]["selected"] is False
    assert record["provider"]["source_assessment_role"] == "background"
    assert record["transformation"]["object_id"] is None


def test_open_call_failure_stays_on_the_source_span(tmp_path):
    text = "De werkgroep kon deze passage niet afronden."
    fragment, block = _source_case(text, "frag-call")
    derived = current_reconstruction_identity([fragment])
    span = {"block_id": block["block_id"], "start": 0, "end": len(block["text"])}
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot", "source_sha256": "source-sha",
                "source_blocks_hash": derived["source_blocks_hash"],
                "reconstruction_version": derived["reconstruction_version"],
            }},
            "proposal": {"objects": [], "source_assessments": []},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "task_id": "task-budget",
                "target_spans": [span],
                "error_code": "source_task_budget_exhausted",
                "failure_reason": "source_task_budget_exhausted",
                "response": {"id": "call-budget"},
                "tasks": [{"task_id": "task-budget", "phase": "initial", "status": "failed",
                           "target_spans": [span]}],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-call", "source_hash": "source-sha",
            "semantic_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
            "source_fragments": [fragment],
        }],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
        "cases": [{
            "case_id": "CALL-FAILED",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": derived["source_blocks_hash"],
            "fragments": [{"fragment_id": "frag-call", "start": 0, "end": len(text)}],
            "exact_raw_text": text,
            "expected_object_type": "explanation",
            "expected_answer_bearing": True,
        }],
    }
    result = _zip_trace(tmp_path, envelope, [], gold)
    row = result["divergences"][0]
    assert row["verdict"] == "FAIL"
    assert row["first_divergence_stage"] == "provider_decision"
    record = next(item for item in result["records"] if item.get("expectation"))
    assert record["source"]["raw_text"] == text
    assert record["reconstruction"]["status"] == "recorded"
    assert record["formation"]["status"] == "recorded"
    assert record["provider"]["status"] == "recorded"
    assert record["provider"]["provider_call_id"] == "call-budget"
    assert record["provider"]["error_code"] == "source_task_budget_exhausted"
    assert record["provider"]["failure_reason"] == "source_task_budget_exhausted"
    assert record["provider"]["selected"] is False


def test_rejected_provider_proposal_stays_on_the_source_span(tmp_path):
    text = "Dit is achtergrond en geen aanbeveling."
    fragment, block = _source_case(text, "frag-bg")
    derived = current_reconstruction_identity([fragment])
    span = {"block_id": block["block_id"], "start": 0, "end": len(block["text"])}
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot", "source_sha256": "source-sha",
                "source_blocks_hash": derived["source_blocks_hash"],
                "reconstruction_version": derived["reconstruction_version"],
            }},
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": []},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "response": {"id": "call-rej", "status": "completed", "output_text": "{}"},
                "tasks": [{"task_id": "task-bg", "phase": "initial", "status": "completed",
                           "target_spans": [span]}],
                "formation": {"rejections": [{
                    "kind": "object", "index": 0, "reason_code": "semantic_evidence_literal_not_found",
                    "proposed_object_type": "explanation", "spans": [span],
                }]},
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-rej", "source_hash": "source-sha",
            "semantic_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
            "source_fragments": [fragment],
        }],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
        "cases": [{
            "case_id": "BG-REJECTED-EXPLANATION",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": derived["source_blocks_hash"],
            "fragments": [{"fragment_id": "frag-bg", "start": 0, "end": len(text)}],
            "exact_raw_text": text,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    result = _zip_trace(tmp_path, envelope, [], gold)
    row = result["divergences"][0]
    assert row["verdict"] == "FAIL"
    assert row["first_divergence_stage"] == "provider_decision"
    record = next(item for item in result["records"]
                  if (item.get("provider") or {}).get("proposed_object_type") == "explanation")
    assert record["source_span_id"] not in (None, UNKNOWN)
    assert record["validation"]["validator_result"] == "rejected"
    assert record["validation"]["reason_code"] == "semantic_evidence_literal_not_found"
    assert record["transformation"]["object_id"] is None


def test_multi_span_object_keeps_separate_source_identities(tmp_path):
    from src.forensic_trace_v1 import source_span_id
    left = "Eerste zin van de passage."
    right = "Tweede zin van de passage."
    frag_a, block_a = _source_case(left, "frag-a")
    frag_b, block_b = _source_case(right, "frag-b")
    derived = current_reconstruction_identity([frag_a, frag_b])
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot", "source_sha256": "source-sha",
                "source_blocks_hash": derived["source_blocks_hash"],
                "reconstruction_version": derived["reconstruction_version"],
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "explanation",
                "spans": [
                    {"block_id": block_a["block_id"], "start": 0, "end": len(block_a["text"])},
                    {"block_id": block_b["block_id"], "start": 0, "end": len(block_b["text"])},
                ],
            }]},
            "provider_evidence": {"tasks": [], "task_policy": "bounded-formation-v1"},
        },
        "quality_processing_runs": [{
            "run_id": "run-multi", "source_hash": "source-sha",
            "semantic_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
            "source_fragments": [frag_a, frag_b],
        }],
    }
    objects = [{
        "object_id": "obj-both",
        "object_version": "1",
        "object_type": "explanation",
        "proposed_object_type": "explanation",
        "content": {"clean_text": left + " " + right, "raw_text": left + " " + right},
        "metadata": {
            "semantic_passage": {
                "selection_origin": "model_proposal",
                "formation_mode": "semantic-source-bound-v3",
                "spans": [
                    {"block_id": block_a["block_id"], "start": 0, "end": len(block_a["text"])},
                    {"block_id": block_b["block_id"], "start": 0, "end": len(block_b["text"])},
                ],
                "source_mapping": [
                    {"fragment_id": "frag-a", "raw_start": 0, "raw_end": len(left)},
                    {"fragment_id": "frag-b", "raw_start": 0, "raw_end": len(right)},
                ],
            },
            "admission": {"gate_result": "allowed", "reason_codes": []},
            "passage_register": {"status": "selected_as_candidate"},
        },
    }]
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=objects)
    path = tmp_path / "multi.zip"
    path.write_bytes(payload)
    evidence = load_evidence(path)
    located = [row for row in trace(evidence)["records"] if row.get("source_span_id")]
    identities = {row["source_span_id"] for row in located}
    assert len(identities) == 2
    texts = {row["source"]["raw_text"] for row in located}
    assert texts == {left, right}
    assert all(row["source"].get("status") != "conflict" for row in located)
    assert all(row["reconstruction"].get("status") != "conflict" for row in located)
    assert source_span_id(
        source_sha256="source-sha", source_reconstruction_hash=derived["source_blocks_hash"],
        fragments=[{"fragment_id": "frag-a", "start": 0, "end": len(left)}],
        block_id=block_a["block_id"], block_start=0, block_end=len(block_a["text"]),
    ) in identities


def test_changed_reconstruction_identity_does_not_link_a_derived_block_map(tmp_path):
    text = "Dit is achtergrond en geen aanbeveling."
    fragment, block = _source_case(text, "frag-bg")
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "snapshot_id": "snapshot", "source_sha256": "source-sha",
                "source_blocks_hash": "H",
                "reconstruction_version": "source-reconstruction-v0",
            }},
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": [{
                "span": {"block_id": block["block_id"], "start": 0, "end": len(block["text"])},
                "role": "background", "reason": "historical_context",
            }]},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "response": {"id": "call-bg", "status": "completed", "output_text": "{}"},
                "tasks": [{"task_id": "task-bg", "phase": "initial", "status": "completed",
                           "target_spans": [{"block_id": block["block_id"], "start": 0, "end": len(block["text"])}]}],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-old", "source_hash": "source-sha",
            "semantic_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
            "source_fragments": [fragment],
        }],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {"passage_formation_mode": "semantic-source-bound-v3"},
        "cases": [{
            "case_id": "BG-OLD-RECONSTRUCTION",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": "H",
            "fragments": [{"fragment_id": "frag-bg", "start": 0, "end": len(text)}],
            "exact_raw_text": text,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    tables, _manifest = processing_evidence_tables(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    assert any(row.get("provenance") == "RECONSTRUCTION_IDENTITY_MISMATCH" for row in tables["source_blocks"])
    assert all(row.get("provenance") != "verified_derived" for row in tables["source_blocks"])
    result = _zip_trace(tmp_path, envelope, [], gold)
    evidence = load_evidence(tmp_path / "evidence.zip")
    assert evidence["reconstruction_provenance"]["status"] == "RECONSTRUCTION_IDENTITY_MISMATCH"
    assert not any(
        span.get("fragments") and (span.get("reconstruction") or {}).get("status") == "recorded"
        for span in evidence["spans"])
    assert result["summary"]["comparison"] == "RECONSTRUCTION_IDENTITY_MISMATCH"
    assert result["divergences"][0]["verdict"] == "RECONSTRUCTION_IDENTITY_MISMATCH"
    assert result["divergences"][0]["first_divergence_stage"] == "reconstruction"


def test_recovery_task_is_current_and_not_a_formation_conflict(tmp_path):
    from src.forensic_trace_v1 import _attach_formation
    span = {"block_id": "b1", "start": 0, "end": 8}
    envelope = {"semantic_replay": {
        "validation": "passed",
        "proposal": {"objects": [], "source_assessments": [{
            "span": span, "role": "background", "reason": "historical_context",
        }]},
        "provider_evidence": {"task_policy": "bounded-formation-v1", "tasks": [
            {"task_id": "task-initial", "phase": "initial", "status": "failed", "target_spans": [span]},
            {"task_id": "task-recovery", "phase": "recovery", "status": "completed", "target_spans": [span]},
        ]},
    }}
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "recovery.zip"
    path.write_bytes(payload)
    evidence = load_evidence(path)
    formed = next(row["formation"] for row in evidence["spans"] if (row.get("formation") or {}).get("task_id") == "task-recovery")
    assert formed["status"] == "recorded"
    assert formed["phase"] == "recovery"
    assert formed["history"][0]["task_id"] == "task-initial"
    conflict = {"reconstruction": {"status": "recorded", "semantic_block_id": "b1", "block_start": 0, "block_end": 8}}
    _attach_formation(conflict, [
        {"task_id": "a", "phase": "initial", "status": "completed", "target_spans": [span]},
        {"task_id": "c", "phase": "initial", "status": "completed", "target_spans": [span]},
    ], "bounded-formation-v1")
    assert conflict["formation"]["status"] == "conflict"


def test_recovered_rejection_does_not_conflict_with_the_validated_proposal(tmp_path):
    span = {"block_id": "b1", "start": 0, "end": 8}
    envelope = {"semantic_replay": {
        "validation": "passed",
        "proposal": {"objects": [{
            "proposed_object_type": "explanation", "spans": [span],
        }], "source_assessments": []},
        "provider_evidence": {"task_policy": "bounded-formation-v1", "tasks": [], "formation": {"rejections": [{
            "kind": "object", "reason_code": "semantic_evidence_literal_not_found",
            "proposed_object_type": "definition", "spans": [span],
        }]}},
    }}
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "recovered.zip"
    path.write_bytes(payload)
    evidence = load_evidence(path)
    provider = next(row["provider"] for row in evidence["spans"] if (row.get("provider") or {}).get("proposed_object_type") == "explanation")
    assert provider["status"] == "recorded"
    assert provider["selected"] is True
    assert provider["historical_rejections"][0]["state"] == "historical"
    assert provider["status"] != "conflict"


def test_trace_uses_only_the_producing_run(tmp_path):
    active = "Actieve replayzin over smetten."
    fragment, block = _source_case(active, "frag-active")
    derived = current_reconstruction_identity([fragment])
    identity = {
        "version": "semantic-replay-v1.0.0",
        "hash": "replay-hash",
        "components": {
            "snapshot_id": "snapshot",
            "source_sha256": "source-sha",
            "source_blocks_hash": derived["source_blocks_hash"],
            "reconstruction_version": derived["reconstruction_version"],
            "passage_formation_mode": "semantic-source-bound-v3",
        },
    }
    span = {"block_id": block["block_id"], "start": 0, "end": len(block["text"])}
    envelope = {
        "semantic_replay": {
            "identity": identity,
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": [{
                "span": span, "role": "background", "reason": "historical_context",
            }]},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "tasks": [{"task_id": "task-active", "phase": "initial", "status": "completed", "target_spans": [span]}],
            },
        },
        "quality_processing_runs": [
            {
                "run_id": "run-old", "source_hash": "old-sha", "attempt_id": "attempt-1",
                "semantic_identity": {"version": "old", "hash": "old", "components": {
                    "reconstruction_version": "source-reconstruction-v0", "source_blocks_hash": "H",
                }},
                "source_fragments": [{"fragment_id": "frag-old", "raw_text": "Oude reconstructie.", "clean_text": "Oude reconstructie."}],
            },
            {
                "run_id": "run-active", "source_hash": "source-sha", "attempt_id": "attempt-3",
                "semantic_identity": identity,
                "source_fragments": [fragment],
            },
        ],
        "processing_attempts": [
            {"attempt_id": "attempt-1", "state": "failed", "diagnostic": {"omitted_evidence": []}},
            {"attempt_id": "attempt-3", "state": "succeeded", "diagnostic": {}},
        ],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {
            "passage_formation_mode": "semantic-source-bound-v3",
            "attempt_id": "attempt-3",
        },
        "cases": [{
            "case_id": "ACTIVE-RUN",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": derived["source_blocks_hash"],
            "fragments": [{"fragment_id": "frag-active", "start": 0, "end": len(active)}],
            "exact_raw_text": active,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    result = _zip_trace(tmp_path, envelope, [], gold)
    evidence = load_evidence(tmp_path / "evidence.zip")
    assert evidence["reconstruction_provenance"]["status"] != "RECONSTRUCTION_IDENTITY_MISMATCH"
    assert evidence["identity"]["attempt_id"] == "attempt-3"
    assert result["summary"]["comparison"] == "compared"
    assert result["divergences"][0]["verdict"] == "PASS"
    texts = [row.get("source", {}).get("raw_text") for row in evidence["spans"]]
    assert active in texts
    assert "Oude reconstructie." not in texts


def test_formula_apostrophe_roundtrips_exactly(tmp_path):
    envelope = {"semantic_replay": {"proposal": {"objects": []}}, "quality_processing_runs": [{
        "run_id": "run-text",
        "source_fragments": [
            {"fragment_id": "plain", "raw_text": "=SUM(1)", "clean_text": "=SUM(1)"},
            {"fragment_id": "quoted", "raw_text": "'=SUM(1)", "clean_text": "'=SUM(1)"},
        ],
    }]}
    payload = processing_evidence_zip(snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "formula.zip"
    path.write_bytes(payload)
    evidence = load_evidence(path)
    texts = {row["source"].get("raw_text") for row in evidence["spans"]}
    assert "=SUM(1)" in texts
    assert "'=SUM(1)" in texts






def test_recorded_run_retains_reconstruction_hash_inputs():
    from src.settings.quality_evidence_v1 import record_processing

    fragment = {
        "fragment_id": "frag-section",
        "fragment_hash": "hash-section",
        "raw_text": "Achtergrondinformatie.",
        "clean_text": "Achtergrondinformatie.",
        "source_page": 1,
        "source_locator": {"locator_type": "web_line_range", "locator_value": "lines:1-1"},
        "section_path": ["Achtergrond"],
        "heading": "Achtergrond",
        "parser_version": "fixture-parser",
    }
    derived = current_reconstruction_identity([fragment])
    identity = {
        "version": "semantic-replay-v1.0.0",
        "hash": "fixture-replay",
        "components": {
            "snapshot_id": "snapshot",
            "source_sha256": "source-sha",
            "source_blocks_hash": derived["source_blocks_hash"],
            "reconstruction_version": derived["reconstruction_version"],
        },
    }
    envelope = {"sha256": "source-sha"}
    record_processing(
        envelope, [], fragments=[fragment],
        replay={"identity": identity, "semantic_execution": "inference"},
        started_at="2026-10-06T00:00:00+00:00",
    )
    stored = envelope["quality_processing_runs"][0]["source_fragments"][0]
    assert stored["section_path"] == ["Achtergrond"]
    assert stored["heading"] == "Achtergrond"
    envelope["semantic_replay"] = {
        "identity": identity,
        "validation": "passed",
        "proposal": {"objects": [], "source_assessments": []},
        "provider_evidence": {"tasks": [], "task_policy": "bounded-formation-v1"},
    }
    tables, _manifest = processing_evidence_tables(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    assert tables["source_blocks"]
    assert all(row.get("provenance") == "verified_derived" for row in tables["source_blocks"])


def test_normalized_whitespace_assessment_maps_back_to_exact_raw_source(tmp_path):
    from src.vorming.semantic_passage_v1 import semantic_source_blocks
    from src.vorming.source_layout_v1 import text_view

    raw = "Achtergrond.\n   Meer context."
    view = text_view(raw, [])
    fragment = {
        "fragment_id": "frag-layout",
        "fragment_hash": "hash-layout",
        "raw_text": raw,
        "clean_text": view["text"],
        "source_text_view": view,
        "source_page": 1,
    }
    block = semantic_source_blocks([fragment])[0]
    derived = current_reconstruction_identity([fragment])
    identity = {
        "version": "semantic-replay-v1.0.0",
        "hash": "layout-replay",
        "components": {
            "snapshot_id": "snapshot",
            "source_sha256": "source-sha",
            "source_blocks_hash": derived["source_blocks_hash"],
            "reconstruction_version": derived["reconstruction_version"],
        },
    }
    span = {"block_id": block["block_id"], "start": 0, "end": len(block["text"])}
    envelope = {
        "semantic_replay": {
            "identity": identity,
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": [{
                "span": span, "role": "background", "reason": "historical_context",
            }]},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "tasks": [{"task_id": "layout-task", "phase": "initial", "status": "completed",
                           "target_spans": [span]}],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-layout",
            "source_hash": "source-sha",
            "semantic_identity": identity,
            "source_fragments": [fragment],
        }],
    }
    gold = {
        "gold_version": "forensic-gold-v1",
        "expected_identity": {},
        "cases": [{
            "case_id": "RAW-WHITESPACE",
            "source_sha256": "source-sha",
            "source_reconstruction_hash": derived["source_blocks_hash"],
            "fragments": [{"fragment_id": "frag-layout", "start": 0, "end": len(raw)}],
            "exact_raw_text": raw,
            "expected_source_function": "background",
            "expected_answer_bearing": False,
            "expected_object_type": None,
        }],
    }
    result = _zip_trace(tmp_path, envelope, [], gold)
    assert result["divergences"][0]["verdict"] == "PASS"
    record = next(row for row in result["records"] if row.get("expectation"))
    assert record["source"]["raw_text"] == raw


def test_source_span_identity_includes_reconstructed_bounds():
    from src.forensic_trace_v1 import source_span_id

    kwargs = {
        "source_sha256": "source-sha",
        "source_reconstruction_hash": "reconstruction-sha",
        "fragments": [{"fragment_id": "frag-a", "start": 0, "end": 3}],
        "block_id": "semblock-a",
        "block_start": 0,
    }
    before_separator = source_span_id(**kwargs, block_end=3)
    through_separator = source_span_id(**kwargs, block_end=4)
    assert before_separator
    assert through_separator
    assert before_separator != through_separator


def test_write_outputs_removes_stale_divergence_file(tmp_path):
    output = tmp_path / "trace"
    write_outputs(_graded(), output)
    stale = output / "first_divergence.csv"
    assert stale.exists()
    write_outputs(trace(load_evidence(EVIDENCE)), output)
    assert not stale.exists()


def test_cli_removes_stale_differential_without_candidate(tmp_path):
    output = tmp_path / "trace"
    output.mkdir()
    stale = output / "forensic_differential.json"
    stale.write_text('{"stale": true}\n', encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/trace_recorded_formation.py"),
         str(EVIDENCE), "--output", str(output)],
        check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert not stale.exists()


def test_reconstructed_bounds_keep_same_raw_range_as_two_trace_spans():
    evidence = {
        "evidence_kind": "forensic-evidence-v1",
        "evidence_completeness": "partial",
        "identity": {
            "source_sha256": "source-sha",
            "source_reconstruction_hash": "reconstruction-sha",
        },
        "spans": [],
    }
    for end in (3, 4):
        evidence["spans"].append({
            "source_fragment_ids": ["frag-a"],
            "start": 0,
            "end": 3,
            "fragments": [{"fragment_id": "frag-a", "start": 0, "end": 3}],
            "source": {
                "status": "recorded",
                "source_fragment_ids": ["frag-a"],
                "raw_text": "abc",
                "clean_text": "abc",
                "source_page": 1,
                "source_locator": None,
                "section_path": [],
                "start": 0,
                "end": 3,
            },
            "reconstruction": {
                "status": "recorded",
                "semantic_block_id": "semblock-a",
                "block_start": 0,
                "block_end": end,
                "section_role": None,
            },
        })
    result = trace(evidence)
    assert result["summary"]["span_count"] == 2
    assert len({row["source_span_id"] for row in result["records"]}) == 2
    assert all(row["reconstruction"]["status"] == "recorded" for row in result["records"])


def test_supplementary_call_provenance_is_bound_to_its_span(tmp_path):
    first = {"block_id": "block-a", "start": 0, "end": 10}
    second = {"block_id": "block-b", "start": 0, "end": 12}
    envelope = {
        "semantic_replay": {
            "validation": "passed",
            "proposal": {
                "objects": [{
                    "proposed_object_type": "explanation",
                    "spans": [second],
                }],
                "source_assessments": [],
            },
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "task_id": "task-a",
                "target_spans": [first],
                "response": {"id": "call-a", "status": "completed", "output_text": "{}"},
                "tasks": [
                    {"task_id": "task-a", "phase": "initial", "status": "completed", "target_spans": [first]},
                    {"task_id": "task-b", "phase": "initial", "status": "completed", "target_spans": [second]},
                ],
                "supplementary_calls": [{
                    "version": "semantic-provider-evidence-v1",
                    "task_id": "task-b",
                    "target_spans": [second],
                    "response": {"id": "call-b", "status": "completed", "output_text": "{}"},
                    "formation": {"status": "validated", "rejections": []},
                }],
            },
        },
    }
    direct = evidence_from_stored(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    direct_span = next(
        row for row in direct["spans"]
        if (row.get("reconstruction") or {}).get("semantic_block_id") == "block-b")
    assert direct_span["provider"]["provider_call_id"] == "call-b"

    payload = processing_evidence_zip(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "calls.zip"
    path.write_bytes(payload)
    reloaded = load_evidence(path)
    reloaded_span = next(
        row for row in reloaded["spans"]
        if (row.get("reconstruction") or {}).get("semantic_block_id") == "block-b")
    assert reloaded_span["provider"]["provider_call_id"] == "call-b"


def test_supplementary_rejection_is_joined_with_its_call(tmp_path):
    span = {"block_id": "block-rejected", "start": 0, "end": 20}
    rejection = {
        "kind": "object",
        "index": 0,
        "reason_code": "semantic_evidence_literal_not_found",
        "proposed_object_type": "explanation",
        "spans": [span],
    }
    envelope = {
        "semantic_replay": {
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": []},
            "provider_evidence": {
                "version": "semantic-provider-evidence-v1",
                "task_policy": "bounded-formation-v1",
                "task_id": "task-root",
                "target_spans": [{"block_id": "block-root", "start": 0, "end": 5}],
                "response": {"id": "call-root", "status": "completed", "output_text": "{}"},
                "tasks": [
                    {"task_id": "task-root", "phase": "initial", "status": "completed",
                     "target_spans": [{"block_id": "block-root", "start": 0, "end": 5}]},
                    {"task_id": "task-rejected", "phase": "recovery", "status": "partial",
                     "target_spans": [span]},
                ],
                "supplementary_calls": [{
                    "version": "semantic-provider-evidence-v1",
                    "task_id": "task-rejected",
                    "target_spans": [span],
                    "response": {"id": "call-rejected", "status": "completed", "output_text": "{}"},
                    "formation": {"status": "partial", "rejections": [rejection]},
                }],
            },
        },
    }
    direct = evidence_from_stored(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    target = next(
        row for row in direct["spans"]
        if (row.get("reconstruction") or {}).get("semantic_block_id") == "block-rejected")
    assert target["provider"]["provider_call_id"] == "call-rejected"
    assert target["provider"]["proposed_object_type"] == "explanation"
    assert target["validation"]["validator_result"] == "rejected"

    payload = processing_evidence_zip(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "rejection.zip"
    path.write_bytes(payload)
    reloaded = load_evidence(path)
    target = next(
        row for row in reloaded["spans"]
        if (row.get("reconstruction") or {}).get("semantic_block_id") == "block-rejected")
    assert target["provider"]["provider_call_id"] == "call-rejected"
    assert target["validation"]["reason_code"] == "semantic_evidence_literal_not_found"


def test_validator_identity_comes_from_producing_attempt(tmp_path):
    validator = {"python_version": "3.13.0", "semantic_passage_v1.py": "validator-hash"}
    replay_identity = {
        "version": "semantic-replay-v1.0.0",
        "hash": "replay-hash",
        "components": {
            "snapshot_id": "snapshot",
            "source_sha256": "source-sha",
            "source_blocks_hash": "blocks-hash",
            "reconstruction_version": "source-reconstruction-v1.2.0",
        },
    }
    envelope = {
        "semantic_replay": {
            "identity": replay_identity,
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": []},
            "provider_evidence": {"tasks": []},
        },
        "quality_processing_runs": [{
            "run_id": "run-old",
            "attempt_id": "attempt-old",
            "semantic_identity": {"hash": "old"},
            "source_hash": "old-source",
            "source_fragments": [],
        }, {
            "run_id": "run-producing",
            "attempt_id": "attempt-producing",
            "semantic_identity": replay_identity,
            "source_hash": "source-sha",
            "source_fragments": [],
        }],
        "processing_attempts": [{
            "attempt_id": "attempt-old",
            "state": "failed",
            "diagnostic": {"validator_identity": {"python_version": "old"}},
        }, {
            "attempt_id": "attempt-producing",
            "state": "succeeded",
            "diagnostic": {"validator_identity": validator},
        }],
    }
    evidence = evidence_from_stored(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    assert evidence["identity"]["attempt_id"] == "attempt-producing"
    assert evidence["identity"]["validator_identity"] == validator

    payload = processing_evidence_zip(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    path = tmp_path / "validator.zip"
    path.write_bytes(payload)
    reloaded = load_evidence(path)
    assert reloaded["identity"]["attempt_id"] == "attempt-producing"
    assert reloaded["identity"]["validator_identity"] == validator


def test_repeated_identical_rejection_keeps_only_latest_pending():
    span = {"block_id": "block-r", "start": 0, "end": 10}
    rejection = {
        "kind": "object",
        "reason_code": "semantic_evidence_literal_not_found",
        "proposed_object_type": "explanation",
        "spans": [span],
    }
    envelope = {
        "semantic_replay": {
            "validation": "passed",
            "proposal": {"objects": [], "source_assessments": []},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "task_id": "task-r",
                "target_spans": [span],
                "response": {"id": "call-old"},
                "formation": {"rejections": [dict(rejection)]},
                "supplementary_calls": [{
                    "task_id": "task-r",
                    "target_spans": [span],
                    "response": {"id": "call-current"},
                    "formation": {"rejections": [dict(rejection)]},
                }],
                "pending_rejections": [dict(rejection)],
            },
        },
    }
    evidence = evidence_from_stored(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    target = next(
        row for row in evidence["spans"]
        if (row.get("reconstruction") or {}).get("semantic_block_id") == "block-r")
    assert target["provider"]["status"] == "recorded"
    assert target["provider"]["provider_call_id"] == "call-current"
    assert target["provider"]["historical_rejections"] == [{
        "kind": "object",
        "reason_code": "semantic_evidence_literal_not_found",
        "provider_call_id": "call-old",
        "state": "historical",
    }]


def _segment_object(*, object_id, origin, start, end, text, fragment_id="frag-1"):
    return {
        "object_id": object_id,
        "object_version": 1,
        "proposed_object_type": "recommendation" if origin == "proposal_selected" else None,
        "content": {"raw_text": text},
        "metadata": {
            "section_path": ["Huid", "Smetten"],
            "semantic_passage": {
                "selection_origin": origin,
                "spans": [{"block_id": "semblock-a", "start": start, "end": end}],
                "source_mapping": [{
                    "fragment_id": fragment_id,
                    "raw_start": start,
                    "raw_end": end,
                    "source_page": 2,
                }],
            },
            "admission": {"gate_result": "allowed" if origin == "proposal_selected" else "blocked",
                          "source_text_exact": text},
            "passage_register": {"status": "selected_as_candidate" if origin == "proposal_selected" else "excluded_with_reason"},
        },
    }


def test_selected_segment_keeps_its_own_source_span_when_block_map_is_absent():
    """One semblock holds a selected segment and a remainder. The tracer must follow the segment."""
    selected_text = "geselecteerde kennis"
    remainder_text = "resttekst "
    tail = " omringend"
    full = remainder_text + selected_text + tail
    selected_start = len(remainder_text)
    selected_end = selected_start + len(selected_text)
    assert full[selected_start:selected_end] == selected_text
    assert tail not in selected_text
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "recommendation",
                "spans": [{"block_id": "semblock-a", "start": selected_start, "end": selected_end}],
            }]},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "task_id": "task-segment",
                "target_spans": [{"block_id": "semblock-a", "start": 0, "end": len(full)}],
                "response": {"id": "call-segment"},
                "tasks": [{
                    "task_id": "task-segment",
                    "phase": "select",
                    "status": "completed",
                    "target_spans": [{"block_id": "semblock-a", "start": 0, "end": len(full)}],
                }],
            },
        },
        "quality_processing_runs": [
            {"run_id": "run-producing", "source_hash": "source-sha", "semantic_identity": {"components": {"source_sha256": "source-sha"}}, "source_fragments": []},
            {"run_id": "run-other", "source_hash": "other", "source_fragments": [{
                "fragment_id": "frag-1",
                "raw_text": full,
                "source_page": 2,
            }]},
        ],
        "source_block_map": [],
    }
    objects = [
        _segment_object(object_id="cov-selected", origin="proposal_selected", start=selected_start, end=selected_end, text=selected_text),
        _segment_object(object_id="cov-remainder", origin="coverage_remainder", start=0, end=selected_start, text=remainder_text),
    ]
    rows, _availability, _limitation = rows_for_export(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=objects)
    selected = next(row for row in rows if row["usage_route"] == "proposal_selected")
    remainder = next(row for row in rows if row["usage_route"] == "coverage_remainder")
    assert selected["provider_decision"] == "selected"
    assert selected["coverage_object_id"] == "cov-selected"
    assert selected["source_span_id"] not in ("", None, UNKNOWN)
    assert selected["source_text"] == selected_text
    assert remainder_text.strip() not in selected["source_text"]
    assert "omringend" not in selected["source_text"]
    assert int(selected["source_start"]) == selected_start
    assert int(selected["source_end"]) == selected_end
    assert remainder["source_text"] == remainder_text
    assert remainder["source_span_id"] != selected["source_span_id"]
    assert remainder["coverage_object_id"] == "cov-remainder"
    payload = processing_evidence_zip(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=objects)
    from src.forensic_trace_v1 import _read_csv
    from zipfile import ZipFile
    with ZipFile(io.BytesIO(payload)) as archive:
        acceptance = independent_source_lineage_acceptance(
            trace_rows=_read_csv(archive, "forensic_trace.csv"),
            coverage_rows=_read_csv(archive, "coverage.csv"),
            lineage_rows=_read_csv(archive, "lineage.csv"),
            stage_rows=_read_csv(archive, "source_stages.csv"),
        )
    assert acceptance["independently_resolvable"] == 1
    assert acceptance["selected_candidates_with_resolvable_lineage_and_unknown_source_span"] == 0
    assert acceptance["selected_candidates_with_resolvable_lineage_and_unknown_source_text"] == 0
    assert acceptance["selected_remainder_cross_contamination"] == 0


def test_missing_lineage_stays_unresolved_and_does_not_fabricate_a_source_span():
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "explanation",
                "spans": [{"block_id": "semblock-missing", "start": 0, "end": 12}],
            }]},
            "provider_evidence": {"tasks": [{
                "task_id": "task-missing", "phase": "select", "status": "completed",
                "target_spans": [{"block_id": "semblock-missing", "start": 0, "end": 12}],
            }]},
        },
        "source_block_map": [],
    }
    rows, _availability, _limitation = rows_for_export(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    selected = next(row for row in rows if row["provider_decision"] == "selected")
    assert selected["source_span_id"] == UNKNOWN
    assert selected["source_text"] == UNKNOWN
    assert selected["unresolved_reason"] == "coverage_object_missing"
    assert selected["trace_evidence_status"] == "incomplete"
    payload = processing_evidence_zip(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[])
    from src.forensic_trace_v1 import _read_csv
    from zipfile import ZipFile
    with ZipFile(io.BytesIO(payload)) as archive:
        acceptance = independent_source_lineage_acceptance(
            trace_rows=_read_csv(archive, "forensic_trace.csv"),
            coverage_rows=_read_csv(archive, "coverage.csv"),
            lineage_rows=_read_csv(archive, "lineage.csv"),
            stage_rows=_read_csv(archive, "source_stages.csv"),
        )
    assert acceptance["independently_resolvable"] == 0
    assert acceptance["selected_candidates_with_resolvable_lineage_and_unknown_source_span"] == 0
    assert acceptance["unresolvable_selected_candidates"] == 1


def test_acceptance_ignores_the_resolver_flag_when_tables_have_lineage():
    trace_rows = [{
        "provider_decision": "selected",
        "object_id": "cov-selected",
        "source_span_id": UNKNOWN,
        "source_text": UNKNOWN,
        "lineage_resolvable": "false",
        "unresolved_reason": "coverage_object_missing",
    }]
    coverage_rows = [{
        "object_id": "cov-selected", "block_id": "semblock-a", "start": 10, "end": 31,
        "selection_origin": "proposal_selected",
    }]
    lineage_rows = [{
        "object_id": "cov-selected", "relation": "selected_raw_fragment_range",
        "target_id": "frag-1", "start": 10, "end": 31,
    }]
    stage_rows = [{
        "object_id": "cov-selected", "stage": "current_object_raw_text",
        "text": "geselecteerde kennis", "text_status": "recorded",
    }]
    acceptance = independent_source_lineage_acceptance(
        trace_rows=trace_rows, coverage_rows=coverage_rows,
        lineage_rows=lineage_rows, stage_rows=stage_rows)
    assert acceptance["independently_resolvable"] == 1
    assert acceptance["selected_candidates_with_resolvable_lineage_and_unknown_source_span"] == 1
    assert acceptance["selected_candidates_with_resolvable_lineage_and_unknown_source_text"] == 1


def test_normalized_raw_mapping_remains_authoritative():
    """A verified raw mapping may preserve layout that object text normalizes."""
    normalized = "Achtergrond. Meer context."
    raw_source = "Achtergrond.\n   Meer context."
    obj = _segment_object(
        object_id="cov-normalized",
        origin="proposal_selected",
        start=0,
        end=len(normalized),
        text=normalized,
    )
    obj["metadata"]["semantic_passage"]["source_mapping"] = [{
        "fragment_id": "frag-1",
        "raw_start": 0,
        "raw_end": len(raw_source),
        "source_page": 2,
    }]
    obj["metadata"]["admission"]["source_text_exact"] = raw_source
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "recommendation",
                "spans": [{"block_id": "semblock-a", "start": 0, "end": len(normalized)}],
            }]},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "tasks": [{
                    "task_id": "task-normalized",
                    "phase": "select",
                    "status": "completed",
                    "target_spans": [{"block_id": "semblock-a", "start": 0, "end": len(normalized)}],
                }],
            },
        },
        "quality_processing_runs": [{
            "run_id": "run-producing",
            "source_hash": "source-sha",
            "semantic_identity": {"components": {"source_sha256": "source-sha"}},
            "source_fragments": [{
                "fragment_id": "frag-1",
                "raw_text": raw_source,
                "source_page": 2,
            }],
        }],
        "source_block_map": [],
    }
    rows, _availability, _limitation = rows_for_export(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[obj])
    selected = next(row for row in rows if row["usage_route"] == "proposal_selected")
    assert selected["provider_decision"] == "selected"
    assert selected["source_span_id"] not in ("", None, UNKNOWN)
    assert selected["source_text"] == raw_source
    assert selected["unresolved_reason"] == ""


def test_acceptance_treats_admission_context_as_distinct_scope_not_lineage_conflict():
    """Admission source_text_exact may be broader than the selected object segment."""
    acceptance = independent_source_lineage_acceptance(
        trace_rows=[{
            "provider_decision": "selected",
            "object_id": "cov-selected",
            "coverage_object_id": "cov-selected",
            "usage_route": "proposal_selected",
            "semantic_block_id": "semblock-a",
            "source_span_id": "span-1",
            "source_text": "geselecteerde kennis",
        }],
        coverage_rows=[{
            "object_id": "cov-selected",
            "block_id": "semblock-a",
            "start": 10,
            "end": 31,
            "selection_origin": "proposal_selected",
        }],
        lineage_rows=[{
            "object_id": "cov-selected",
            "relation": "selected_raw_fragment_range",
            "target_id": "frag-1",
            "start": 10,
            "end": 31,
        }],
        stage_rows=[
            {
                "object_id": "cov-selected",
                "stage": "current_object_raw_text",
                "text": "geselecteerde kennis",
                "text_status": "recorded",
            },
            {
                "object_id": "cov-selected",
                "stage": "stored_admission_source_text",
                "text": "context voor geselecteerde kennis context na",
                "text_status": "recorded",
            },
        ],
    )
    assert acceptance["selected_candidates"] == 1
    assert acceptance["independently_resolvable"] == 1
    assert acceptance["lineage_conflicts"] == 0
    assert acceptance["selected_remainder_cross_contamination"] == 0


def test_acceptance_population_comes_from_selected_coverage_when_trace_row_is_missing():
    """The output under test must not define which selected segments are checked."""
    acceptance = independent_source_lineage_acceptance(
        trace_rows=[],
        coverage_rows=[{
            "object_id": "cov-selected",
            "block_id": "semblock-a",
            "start": 10,
            "end": 31,
            "selection_origin": "proposal_selected",
        }],
        lineage_rows=[{
            "object_id": "cov-selected",
            "relation": "selected_raw_fragment_range",
            "target_id": "frag-1",
            "start": 10,
            "end": 31,
        }],
        stage_rows=[{
            "object_id": "cov-selected",
            "stage": "current_object_raw_text",
            "text": "geselecteerde kennis",
            "text_status": "recorded",
        }],
    )
    assert acceptance["selected_candidates"] == 1
    assert acceptance["independently_resolvable"] == 1
    assert acceptance["selected_candidates_missing_trace"] == 1


def test_acceptance_rejects_conflicting_values_within_same_source_stage():
    acceptance = independent_source_lineage_acceptance(
        trace_rows=[{
            "provider_decision": "selected",
            "object_id": "cov-selected",
            "coverage_object_id": "cov-selected",
            "semantic_block_id": "semblock-a",
            "source_span_id": "span-1",
            "source_text": "tekst A",
        }],
        coverage_rows=[{
            "object_id": "cov-selected",
            "block_id": "semblock-a",
            "start": 0,
            "end": 7,
            "selection_origin": "proposal_selected",
        }],
        lineage_rows=[{
            "object_id": "cov-selected",
            "relation": "selected_raw_fragment_range",
            "target_id": "frag-1",
            "start": 0,
            "end": 7,
        }],
        stage_rows=[
            {
                "object_id": "cov-selected",
                "stage": "current_object_raw_text",
                "text": "tekst A",
                "text_status": "recorded",
            },
            {
                "object_id": "cov-selected",
                "stage": "current_object_raw_text",
                "text": "tekst B",
                "text_status": "recorded",
            },
        ],
    )
    assert acceptance["independently_resolvable"] == 0
    assert acceptance["lineage_conflicts"] == 1
    assert acceptance["unresolvable_selected_candidates"] == 1


def test_multispan_selected_object_uses_its_recorded_lineage_without_block_map():
    full_text = "eerste geselecteerde betekenis tweede geselecteerde betekenis"
    first = {"block_id": "semblock-a", "start": 0, "end": 28}
    second = {"block_id": "semblock-b", "start": 0, "end": 29}
    obj = _segment_object(
        object_id="cov-multi",
        origin="proposal_selected",
        start=0,
        end=28,
        text=full_text,
        fragment_id="frag-a",
    )
    obj["metadata"]["semantic_passage"]["spans"] = [first, second]
    obj["metadata"]["semantic_passage"]["source_mapping"] = [
        {"fragment_id": "frag-a", "raw_start": 0, "raw_end": 28, "source_page": 2},
        {"fragment_id": "frag-b", "raw_start": 0, "raw_end": 29, "source_page": 2},
    ]
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "recommendation",
                "spans": [first, second],
            }]},
            "provider_evidence": {
                "task_policy": "bounded-formation-v1",
                "tasks": [{
                    "task_id": "task-multi",
                    "phase": "select",
                    "status": "completed",
                    "target_spans": [first, second],
                }],
            },
        },
        "quality_processing_runs": [],
        "source_block_map": [],
    }
    rows, _availability, _limitation = rows_for_export(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[obj])
    selected = [row for row in rows if row["usage_route"] == "proposal_selected"]
    assert len(selected) == 2
    assert {row["semantic_block_id"] for row in selected} == {"semblock-a", "semblock-b"}
    assert all(row["coverage_object_id"] == "cov-multi" for row in selected)
    assert all(row["source_span_id"] not in ("", None, UNKNOWN) for row in selected)
    assert all(row["source_text"] == full_text for row in selected)


def test_available_fragment_with_out_of_bounds_mapping_is_lineage_conflict():
    obj = _segment_object(
        object_id="cov-bad-range",
        origin="proposal_selected",
        start=0,
        end=5,
        text="abcde",
        fragment_id="frag-1",
    )
    obj["metadata"]["semantic_passage"]["source_mapping"] = [{
        "fragment_id": "frag-1",
        "raw_start": 0,
        "raw_end": 99,
        "source_page": 1,
    }]
    envelope = {
        "semantic_replay": {
            "identity": {"components": {
                "source_sha256": "source-sha",
                "source_blocks_hash": "reconstruction-sha",
            }},
            "validation": "passed",
            "proposal": {"objects": [{
                "proposed_object_type": "recommendation",
                "spans": [{"block_id": "semblock-a", "start": 0, "end": 5}],
            }]},
            "provider_evidence": {"tasks": [{
                "task_id": "task-bad-range",
                "phase": "select",
                "status": "completed",
                "target_spans": [{"block_id": "semblock-a", "start": 0, "end": 5}],
            }]},
        },
        "quality_processing_runs": [{
            "run_id": "run-producing",
            "source_hash": "source-sha",
            "semantic_identity": {"components": {"source_sha256": "source-sha"}},
            "source_fragments": [{
                "fragment_id": "frag-1",
                "raw_text": "abcde",
                "source_page": 1,
            }],
        }],
        "source_block_map": [],
    }
    rows, _availability, _limitation = rows_for_export(
        snapshot_id="snapshot", revision="rev", envelope=envelope, objects=[obj])
    selected = next(row for row in rows if row["provider_decision"] == "selected")
    assert selected["source_span_id"] == UNKNOWN
    assert selected["source_text"] == UNKNOWN
    assert selected["unresolved_reason"] == "lineage_conflict"


def test_acceptance_rejects_wrong_nonempty_projected_source():
    acceptance = independent_source_lineage_acceptance(
        trace_rows=[{
            "provider_decision": "selected",
            "object_id": "cov-selected",
            "coverage_object_id": "cov-selected",
            "semantic_block_id": "semblock-a",
            "semantic_block_start": 10,
            "semantic_block_end": 31,
            "source_span_id": "not-empty-but-wrong",
            "source_text": "verkeerde tekst",
            "source_start": 10,
            "source_end": 31,
        }],
        coverage_rows=[{
            "object_id": "cov-selected",
            "block_id": "semblock-a",
            "start": 10,
            "end": 31,
            "selection_origin": "proposal_selected",
        }],
        lineage_rows=[{
            "object_id": "cov-selected",
            "relation": "selected_raw_fragment_range",
            "target_id": "frag-1",
            "start": 10,
            "end": 31,
        }],
        stage_rows=[{
            "object_id": "cov-selected",
            "stage": "current_object_raw_text",
            "text": "geselecteerde kennis",
            "text_status": "recorded",
        }],
        view_rows=[{
            "fragment_id": "frag-1",
            "raw_text": "0123456789geselecteerde kennisrest",
        }],
    )
    assert acceptance["independently_resolvable"] == 1
    assert acceptance["projected_source_text_mismatch"] == 1
    assert acceptance["projected_source_range_mismatch"] == 0


def test_acceptance_matches_two_selected_spans_in_same_block_by_offsets():
    trace_rows = [
        {
            "provider_decision": "selected",
            "object_id": "cov-selected",
            "coverage_object_id": "cov-selected",
            "semantic_block_id": "semblock-a",
            "semantic_block_start": 0,
            "semantic_block_end": 5,
            "source_span_id": "span-a",
            "source_text": "abcde",
            "source_start": 0,
            "source_end": 5,
        },
        {
            "provider_decision": "selected",
            "object_id": "cov-selected",
            "coverage_object_id": "cov-selected",
            "semantic_block_id": "semblock-a",
            "semantic_block_start": 6,
            "semantic_block_end": 11,
            "source_span_id": "span-b",
            "source_text": "abcde",
            "source_start": 0,
            "source_end": 5,
        },
    ]
    coverage_rows = [
        {
            "object_id": "cov-selected", "block_id": "semblock-a",
            "start": 0, "end": 5, "selection_origin": "proposal_selected",
        },
        {
            "object_id": "cov-selected", "block_id": "semblock-a",
            "start": 6, "end": 11, "selection_origin": "proposal_selected",
        },
    ]
    lineage_rows = [{
        "object_id": "cov-selected",
        "relation": "selected_raw_fragment_range",
        "target_id": "frag-1",
        "start": 0,
        "end": 5,
    }]
    stage_rows = [{
        "object_id": "cov-selected",
        "stage": "current_object_raw_text",
        "text": "abcde",
        "text_status": "recorded",
    }]
    view_rows = [{"fragment_id": "frag-1", "raw_text": "abcde"}]
    acceptance = independent_source_lineage_acceptance(
        trace_rows=trace_rows,
        coverage_rows=coverage_rows,
        lineage_rows=lineage_rows,
        stage_rows=stage_rows,
        view_rows=view_rows,
    )
    assert acceptance["independently_resolvable"] == 2
    assert acceptance["selected_candidates_missing_trace"] == 0
    assert acceptance["lineage_conflicts"] == 0
    assert acceptance["projected_source_text_mismatch"] == 0
    assert acceptance["projected_source_range_mismatch"] == 0


def test_acceptance_checks_each_human_selection_against_its_recorded_block_range():
    source_text = "Eerste. Tweede."
    trace_rows = []
    coverage = []
    lineage = []
    for start, end in ((0, 7), (8, 15)):
        coverage.append({"object_id": "annotation", "block_id": "block", "start": start, "end": end,
                         "selection_origin": "human_annotation"})
        lineage.append({"object_id": "annotation", "relation": "selected_raw_fragment_range",
                        "target_id": "fragment", "start": start, "end": end})
        trace_rows.append({"object_id": "annotation", "usage_route": "human_annotation",
                           "semantic_block_id": "block", "semantic_block_start": start, "semantic_block_end": end,
                           "source_span_id": str(start), "source_start": start, "source_end": end,
                           "source_text": source_text[start:end]})
    options = {
        "trace_rows": trace_rows, "coverage_rows": coverage, "lineage_rows": lineage,
        "stage_rows": [{"object_id": "annotation", "stage": "current_object_raw_text", "text": source_text}],
        "view_rows": [{"fragment_id": "fragment", "raw_text": source_text}],
        "block_rows": [{"block_id": "block", "fragment_id": "fragment", "provenance": "recorded",
                        "map_start": 0, "map_end": 15, "raw_start": 0, "raw_end": 15}],
    }
    result = independent_source_lineage_acceptance(**options)
    assert result["independently_resolvable"] == 2
    assert result["projected_source_text_mismatch"] == 0
    trace_rows[1]["source_text"] = trace_rows[0]["source_text"]
    assert independent_source_lineage_acceptance(**options)["projected_source_text_mismatch"] == 1
