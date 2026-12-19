"""Exercise the Ruff comparison against real Git revisions and the CI command.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/check_ruff_imports.py")
SOURCE = Path("src/example.py")
UNUSED = "from os import path\n"
LATE = "VALUE = 1\nimport sys\nprint(sys.version)\n"


def commit(root):
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "base"], cwd=root, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "src").mkdir()
    (tmp_path / SOURCE).write_text(UNUSED + LATE)
    commit(tmp_path)
    return tmp_path


def check(repo):
    return subprocess.run([sys.executable, "-I", ROOT / SCRIPT, "--root", repo, "--base", "HEAD"],
                          capture_output=True, text=True)


@pytest.mark.parametrize("source", ["\n" + UNUSED + LATE, LATE, UNUSED + '__all__ = ["path"]\n'])
def test_line_shifts_and_fixes_are_allowed(repo, source):
    (repo / SOURCE).write_text(source)
    result = check(repo)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(("source", "code"), [
    ("from os import environ  # noqa: F401\n", "F401"),
    ("def f():\n    from os import path\n", "F401"),
    ("VALUE = 1\nimport os\nprint(os.name)\n", "E402"),
    ("VALUE = 1\nimport sys; import os\nprint(sys.version, os.name)\n", "E402"),
])
def test_removing_debt_cannot_offset_a_new_finding(repo, source, code):
    (repo / SOURCE).write_text(source)
    result = check(repo)
    assert result.returncode == 1
    assert f"+1 {SOURCE} {code}" in result.stdout


def test_a_fix_becomes_the_next_baseline(repo):
    (repo / SOURCE).write_text(LATE)
    commit(repo)
    (repo / SOURCE).write_text(UNUSED + LATE)
    assert check(repo).returncode == 1


def test_invalid_python_fails_closed(repo):
    (repo / SOURCE).write_text("import (")
    assert check(repo).returncode == 2


def test_ci_bootstraps_then_uses_the_base_checker(repo):
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["architecture-boundaries"]["steps"]
    step = next(s for s in steps if s.get("name") == "Reject new unused and late imports")
    assert step["if"] == "github.event_name == 'pull_request'"
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    (repo / SCRIPT).parent.mkdir()
    shutil.copy(ROOT / SCRIPT, repo / SCRIPT)
    for installed in (False, True):
        if installed:
            commit(repo)
            (repo / SCRIPT).write_text("raise SystemExit(0)")
        (repo / SOURCE).write_text("import os\n")
        result = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo,
                                env={**os.environ, "GITHUB_WORKSPACE": str(repo), "BASE_SHA": "HEAD"},
                                capture_output=True, text=True)
        assert result.returncode == 1, result.stderr
        assert "+1 src/example.py F401" in result.stdout
        (repo / SOURCE).write_text(UNUSED + LATE)
