"""Frozen on aa2ce462 before strengthening the architecture check.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from src.integrity_kernel import compute_canonical_object_hash, exact_review_snapshot_hash, stable_hash
from src.vorming.blockage_diagnostics_v1 import revision_context
from src.vorming.processing_evidence_export_v1 import processing_evidence_zip
from src.vorming.processing_trace_v1 import project_attempt


def test_replay_historical_object_identity():
    fixture = Path(__file__).parents[1] / "data/fixtures/baseline_v0_1/fractuurpreventie_page15_semantic_v21.jsonl"
    record = json.loads(fixture.read_text(encoding="utf-8").splitlines()[0])
    expected = "c3b2ff3de78abd4fe2833812b2357ea852768b0026e3effebe01cb766f29d477"
    assert compute_canonical_object_hash(record) == expected
    assert exact_review_snapshot_hash(record) == expected


def test_diagnostic_and_export_replay_preserve_the_original_byte_formats():
    historical = "55c90edba968efc40988960d48405d7ecaf407e14ec88e9f6cc95bc897f04044"
    config = {"z": [True, None, 2.5], "a": "café 💡"}
    for value in (config, dict(reversed(config.items()))):
        envelope = {"processing_configuration": value}
        assert stable_hash(value) == "26c73e8e973f8667fac5f02625c8e67128e470acf7588592ec03b3697e8ed853"
        assert project_attempt(envelope)["configuration_sha256"] == historical
        assert revision_context("snap", "rev-é-1", envelope)["configuration_sha256"] == historical
        payload = processing_evidence_zip(snapshot_id="snap", revision="rev-é-1", envelope=envelope, objects=[])
        with ZipFile(io.BytesIO(payload)) as archive:
            row, = csv.DictReader(io.StringIO(archive.read("revision.csv").decode("utf-8-sig")))
        assert row["configuration_sha256"] == historical
        assert row["revision_id"] == "sha256:ae2e67a5bded56caac5dc5cff5c81409ff717659a8341213ff488831b615a4bc"
