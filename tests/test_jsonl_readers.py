"""Existing JSONL contracts across command, inspection and retrieval entry points.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: metrics teller noemer score-must-drop
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from argparse import Namespace
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import pytest

from src import audit_pdf_text_completeness, cli, product_api_v1, service_app, storage_prepare
from src.evaluation import evaluate_hybrid_retrieval, evaluate_retrieval_baseline, evaluate_vector_retrieval
from src.retrieval import (
    hybrid_retrieval_v1, lexical_retrieval_v1, retrieval_projection_v2, semantic_vector_retrieval_v1,
)
from src.review import build_review_queue_v3
from tests.test_product_api_v1 import paths, registry


@pytest.mark.parametrize(("reader", "optional"), [
    pytest.param(audit_pdf_text_completeness._read_jsonl, False, id="audit"),
    pytest.param(retrieval_projection_v2.read_jsonl, False, id="projection"),
    pytest.param(build_review_queue_v3.read_jsonl, False, id="review"),
    pytest.param(cli.read_jsonl, False, id="cli"),
    pytest.param(product_api_v1._read_jsonl, True, id="product-fixture"),
    pytest.param(service_app._read_jsonl, True, id="inspection"),
    pytest.param(lexical_retrieval_v1.read_jsonl, True, id="lexical"),
    pytest.param(semantic_vector_retrieval_v1.read_jsonl, True, id="vector"),
    pytest.param(hybrid_retrieval_v1.read_jsonl, True, id="hybrid"),
    pytest.param(evaluate_hybrid_retrieval.read_jsonl, True, id="evaluate-hybrid"),
    pytest.param(evaluate_retrieval_baseline.read_jsonl, True, id="evaluate-lexical"),
    pytest.param(evaluate_vector_retrieval.read_jsonl, True, id="evaluate-vector"),
    pytest.param(storage_prepare.read_jsonl, False, id="storage"),
])
def test_file_contract(reader, optional, tmp_path):
    path = tmp_path / "records.jsonl"
    if optional:
        assert reader(path) == []
    else:
        with pytest.raises(FileNotFoundError):
            reader(path)
    with pytest.raises(IsADirectoryError):
        reader(tmp_path)
    path.write_bytes(b"")
    assert reader(path) == []
    path.write_text('{"id":"é"}\r\n \t\n{"id":2}\n{"id":2}\nnull', encoding="utf-8")
    assert reader(path) == [{"id": "é"}, {"id": 2}, {"id": 2}, None]
    path.write_bytes(b'{}\n\xff')
    with pytest.raises(UnicodeDecodeError):
        reader(path)
    path.write_bytes(b'{}\n \n  {"id":}\n')
    if reader is storage_prepare.read_jsonl:
        with pytest.raises(ValueError, match="Invalid JSON on line 3") as error:
            reader(path)
        assert isinstance(error.value.__cause__, json.JSONDecodeError)
        assert error.value.__cause__.colno == 7
    else:
        with pytest.raises(json.JSONDecodeError) as error:
            reader(path)
        assert (error.value.lineno, error.value.colno) == (1, 9)


def test_storage_iterates_without_reading_whole_file(tmp_path, monkeypatch):
    path = tmp_path / "many.jsonl"
    path.write_bytes(b'{"id":1}\n' * 10000)
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: pytest.fail("whole file read"))
    assert len(storage_prepare.read_jsonl(path)) == 10000


@pytest.mark.parametrize("missing", ["input", "bindings", "raw_extract"])
def test_missing_review_input_does_not_write_a_queue(tmp_path, missing):
    args = Namespace(track="clinical", review_path="richtlijn", out=tmp_path / "queue")
    for field in ("input", "bindings", "raw_extract"):
        path = tmp_path / field
        setattr(args, field, path)
        if field != missing:
            path.touch()
    with pytest.raises(FileNotFoundError) as error:
        cli.cmd_review_queue(args)
    assert error.value.filename == str(tmp_path / missing)
    assert not args.out.exists()


def test_missing_fixture_is_empty_but_invalid_fixture_fails(tmp_path):
    fixture = tmp_path / "records.jsonl"
    config = replace(paths(tmp_path), fixture_records=fixture)
    state = product_api_v1.ProductState("fixture", config, registry())
    assert state.records == []
    fixture.write_bytes(b"broken")
    with pytest.raises(json.JSONDecodeError):
        state._reload_fixture_records(force=True)
    assert state.records == []


@pytest.mark.parametrize("script", ["audit_pdf_text_completeness.py", "retrieval/lexical_retrieval_v1.py"])
def test_standalone_scripts_without_installed_package(tmp_path, script):
    path = Path(__file__).resolve().parents[1] / "src" / script
    subprocess.run([sys.executable, "-E", "-S", str(path), "--help"], cwd=tmp_path,
                   capture_output=True, check=True)


def test_evaluation_keeps_questions_when_records_disappear(tmp_path):
    root = Path(__file__).resolve().parents[1]
    golden = json.loads((root / "data/golden/fractuurpreventie_page15_golden_v0.1.json").read_text())
    config = lexical_retrieval_v1.RetrievalConfig.from_dict(
        json.loads((root / "config/retrieval_baseline_v1.json").read_text()))
    records = evaluate_retrieval_baseline.read_jsonl(paths(tmp_path).fixture_records)
    missing = evaluate_retrieval_baseline.read_jsonl(tmp_path / "absent")
    full = evaluate_retrieval_baseline.evaluate(records, golden, config)["metrics"]
    empty = evaluate_retrieval_baseline.evaluate(missing, golden, config)["metrics"]
    assert full["retrieve_questions"] == empty["retrieve_questions"] > 0
    assert full["retrieve_any_hit_at_5"] > empty["retrieve_any_hit_at_5"] == 0


def test_projection_command_accepts_absent_export(tmp_path, monkeypatch):
    report = tmp_path / "report.json"
    out = tmp_path / "projection.jsonl"
    monkeypatch.setattr(sys, "argv", ["projection", "--input", str(tmp_path / "absent"),
                                      "--out", str(out), "--report", str(report)])
    assert retrieval_projection_v2.main() == 0
    assert out.read_bytes() == b""
    assert json.loads(report.read_text())["input_published_envelopes"] == 0


def test_review_reader_keeps_keyword_and_order(tmp_path):
    path = tmp_path / "objects.jsonl"
    path.write_text('{"id":2}\n{"id":1}', encoding="utf-8")
    for reader in (build_review_queue_v3.read_jsonl, cli.read_jsonl):
        assert reader(p=path) == [{"id": 2}, {"id": 1}]


def test_optional_file_open_error_is_not_an_empty_corpus(tmp_path, monkeypatch):
    path = tmp_path / "records.jsonl"
    path.touch()

    def denied(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(PermissionError):
        lexical_retrieval_v1.read_jsonl(path)
