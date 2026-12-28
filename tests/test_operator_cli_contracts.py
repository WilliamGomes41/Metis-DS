"""Exercise the operator commands through their supported module entry points.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_module(module, *args, expected_code=0):
    result = subprocess.run([sys.executable, "-m", module, *map(str, args)],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == expected_code, result.stderr
    return json.loads(result.stdout)


def test_storage_prepare_partitions_pilot_input(tmp_path):
    source = tmp_path / "objects.jsonl"
    approved = tmp_path / "approved.jsonl"
    report = tmp_path / "report.json"
    valid = {"object_id": "ok", "document_id": "doc", "governance": {
        "validation_status": "approved", "validated_by": "reviewer", "validation_date": "2026-12-01",
    }}
    incomplete = {**valid, "object_id": "unchecked", "governance": {"validation_status": "approved"}}
    source.write_text(json.dumps(valid) + "\n" + json.dumps(incomplete) + "\n")
    summary = run_module("src.storage_prepare", source, "--approved-out", approved, "--report-out", report)
    assert summary == {"input_objects": 2, "approved_objects": 1, "blocked_objects": 1, "embedding_ready": True}
    assert json.loads(approved.read_text()) == valid
    assert json.loads(report.read_text()) == {**summary, "blocked": [
        {"object_id": "unchecked", "validation_status": "approved", "reason": "missing_validated_by"},
    ]}


def test_storage_prepare_isolates_concurrent_outputs(tmp_path):
    # Independent operator jobs own separate paths. A blocked run must clear stale approvals.
    def run_job(name):
        source = tmp_path / f"{name}.jsonl"
        approved = tmp_path / f"{name}.approved.jsonl"
        report = tmp_path / f"{name}.json"
        source.write_text(json.dumps({"object_id": name}) + "\n")
        approved.write_text('{"object_id":"stale"}\n')
        subprocess.run([sys.executable, "src/storage_prepare.py", source,
                        "--approved-out", approved, "--report-out", report], cwd=ROOT, check=True)
        assert approved.read_bytes() == b""
        result = json.loads(report.read_text())
        assert result["embedding_ready"] is False
        assert result["blocked"] == [{"object_id": name, "reason": "status_not_approved", "validation_status": None}]

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run_job, ("first", "second")))


def test_pdf_audit_reports_a_missing_anchor_on_the_requested_page(tmp_path):
    fragments = tmp_path / "fragments.jsonl"
    fragments.write_text('{"source_page": 1, "clean_text": "Anker op pagina één"}\n')
    spec = tmp_path / "review.json"
    spec.write_text(json.dumps({
        "reviewed_by": "reviewer", "reviewed_at": "2026-11-29", "review_status": "approved",
        "assertions": [{"anchor_id": "one", "source_page": 1, "required_text": "Anker"},
                       {"anchor_id": "two", "source_page": 2, "required_text": "Anker"}],
    }))
    report = tmp_path / "report.json"
    stdout = run_module("src.audit_pdf_text_completeness", "--fragments", fragments,
                        "--spec", spec, "--out", report, expected_code=2)
    assert stdout == json.loads(report.read_text())
    assert stdout["summary"] == {"total": 2, "passed": 1, "failed": 1}
    assert stdout["publication_eligibility"] == "blocked_text_layer_incomplete"


def test_golden_set_cli_validates_the_checked_in_retrieval_questions(tmp_path):
    golden = Path("data/golden/fractuurpreventie_page15_golden_v0.1.json")
    report = tmp_path / "report.json"
    stdout = run_module("src.evaluation.validate_golden_set", "--input", golden, "--report", report)
    assert stdout == json.loads(report.read_text())
    assert stdout["status"] == "PASS"
    assert stdout["questions"] == 24
    assert stdout["class_counts"]["no_answer"] == 6


def test_register_source_cli_records_local_bytes_and_their_storage_status(tmp_path):
    source = tmp_path / "source.pdf"
    source.write_bytes(b"%PDF-1.7\nfixture\n")
    registry = tmp_path / "registry.json"
    registry.write_text('{"sources": []}')
    out = tmp_path / "new-registry.json"
    stdout = run_module("src.ingest.register_source_binary", "--binary", source,
                        "--registry", registry, "--source-id", "fixture", "--title", "Fixture",
                        "--source-url", "https://example.test/source.pdf", "--source-version", "1",
                        "--content-type", "application/pdf", "--acquisition-method", "fixture",
                        "--acquired-at", "2026-11-29T00:00:00Z", "--out", out)
    row, = json.loads(out.read_text())["sources"]
    assert stdout == {"status": "PASS", "source_id": "fixture",
                      "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    assert row["source_checksum"] == stdout["sha256"]
    assert row["publication_eligibility"] == "blocked_pending_immutable_storage"


def test_protocol_manifest_cli_reproduces_the_archived_v22_approval(tmp_path):
    evidence = ROOT / "data/assurance/protocol_v2_2_approval.json"
    approved = json.loads(evidence.read_text())
    out = tmp_path / "manifest.json"
    stdout = run_module("src.protocol_approval_manifest", "--protocol", approved["protocol_path"],
                        "--commit-sha", approved["commit_sha"], "--out", out)
    assert stdout == {"status": "PASS", "protocol_sha256": approved["protocol_sha256"]}
    assert out.read_bytes() == evidence.read_bytes()
