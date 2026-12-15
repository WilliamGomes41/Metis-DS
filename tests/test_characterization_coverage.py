"""Contract of the CI evidence gate, independently of the measured percentages."""
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs

import json

import pytest

from tests.characterization import check_evidence as gate


def test_empty_coverage_fails_even_when_reference_is_stale(tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text('{"files": {}}')
    assert gate.check_coverage(path) == 1
    assert "coverage" in capsys.readouterr().out


@pytest.fixture
def measurement(tmp_path, monkeypatch):
    path = tmp_path / "coverage.json"
    sample = {"executed_lines": [1, 2], "missing_lines": [3],
              "executed_branches": [[1, 2]], "missing_branches": [[1, 3]]}
    files = {name: sample.copy() for name in gate.MODULES}
    path.write_text(json.dumps({"meta": {"branch_coverage": True}, "files": files}))
    baseline = gate.measure(path)
    monkeypatch.setattr(gate, "baseline", lambda: {"modules": baseline, "base": "fixture"})
    return path, files, baseline


def test_same_measurement_passes(measurement):
    assert gate.check_coverage(measurement[0]) == 0


@pytest.mark.parametrize("defect", [
    "missing module", "empty reference", "stale source", "missing branches",
    "different lines", "different arcs", "no execution",
])
def test_unproven_coverage_fails(measurement, defect, capsys):
    path, files, baseline = measurement
    name = "src/review/review_room_ui_v1.py"
    if defect == "missing module":
        del files[name]
    elif defect == "empty reference":
        baseline.clear()
    elif defect == "stale source":
        baseline[name]["ast_sha256"] = "0" * 64
    elif defect == "missing branches":
        del files[name]["executed_branches"]
    elif defect == "different lines":
        files[name]["executed_lines"] = [1, 3]
        files[name]["missing_lines"] = [2]
    elif defect == "different arcs":
        files[name]["executed_branches"] = [[1, 3]]
        files[name]["missing_branches"] = [[1, 2]]
    else:
        files[name]["executed_lines"] = []
    path.write_text(json.dumps({"meta": {"branch_coverage": True}, "files": files}))
    assert gate.check_coverage(path) == 1
    message = capsys.readouterr().out
    assert "::error::" in message and "REPORT.md" in message


def test_source_reference_ignores_formatting_but_detects_logic_change(tmp_path):
    path = tmp_path / "example.py"
    path.write_text("result = valid and allowed")
    expected = gate.source_identity(path)
    path.write_text("result=valid and allowed  # same logic")
    assert gate.source_identity(path) == expected
    path.write_text("result = valid or allowed")
    assert gate.source_identity(path) != expected
