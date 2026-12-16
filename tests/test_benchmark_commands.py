"""Existing benchmark commands must also work outside the checkout.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def run(directory, command, *args):
    script = ROOT / "scripts" / f"benchmark_{command}.py"
    return subprocess.run(
        [sys.executable, "-I", str(script), *args],
        cwd=directory, capture_output=True, text=True, timeout=60,
    )


@pytest.mark.parametrize("command,option", [
    ("console_fixture", "--output"),
    ("console_navigation", "--documents"),
    ("console_startup", "--checkout"),
    ("review_source_scaling", "--assert-budget"),
    ("test_database", "--repeats"),
])
def test_benchmark_cli_from_another_directory(tmp_path, command, option):
    help_result = run(tmp_path, command, "--help")
    assert help_result.returncode == 0, help_result.stderr
    assert option in help_result.stdout
    invalid = run(tmp_path, command, option, "invalid", "--unknown-option")
    assert invalid.returncode == 2, invalid.stderr


def test_source_measurement_reports_the_script_checkout(tmp_path):
    result = run(tmp_path, "review_source_scaling", "--sizes", "2", "8", "--repeats", "1")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["commit"] == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
    ).strip()
    assert [row["fragments"] for row in report["results"]] == [2, 8, 2, 8]


def test_synthetic_navigation_runs_without_a_database(tmp_path):
    result = run(tmp_path, "console_navigation", "--documents", "2", "--objects", "3")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["synthetic"] is True
    previous, batched = report["results"]
    assert previous["review_documents"] == batched["review_documents"] == 2
    assert batched["read_calls"] == {"summaries": 1, "releases": 1, "objects": 1, "bindings": 1}


def test_generated_rollback_fixture_is_valid_python():
    from scripts.benchmarks.console_fixture import ROLLBACK

    compile(ROLLBACK, "complete_workflow_support.py", "exec")
