"""Exercise the local-import policy through Git, the CLI and the actual CI step.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/check_local_imports.py")
SOURCE = Path("src/example.py")
ORIGINAL = "def read():\n    from src.data import fetch, save\n"


def commit(root):
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "base"], cwd=root, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "src").mkdir()
    (tmp_path / SOURCE).write_text(ORIGINAL)
    commit(tmp_path)
    return tmp_path


def run(root, *args):
    return subprocess.run([sys.executable, "-I", ROOT / SCRIPT, "--root", root, *args],
                          capture_output=True, text=True)


def test_inventory_counts_nearest_scope_and_each_statement_once(repo):
    (repo / SOURCE).write_text("""import src.top
class Feature:
    import src.class_level
    async def open(self):
        from .data import fetch as get, save
        def inner():
            if enabled:
                import src.first, src.second
            import os
""")
    result = run(repo, "--list")
    assert result.returncode == 0, result.stderr
    assert "3 statements" in result.stdout and "2 internal" in result.stdout
    assert "src/example.py Feature.open from .data import fetch, save" in result.stdout
    assert result.stdout.count("Feature.open.inner import src.first, src.second") == 1
    assert "Feature.open.inner import os" in result.stdout
    assert "src.top" not in result.stdout and "class_level" not in result.stdout


@pytest.mark.parametrize("source", [
    "\n\n# moved\n" + ORIGINAL, "from src.data import fetch, save\n",
    "def read():\n    from src.data import save as store\n",
    "def read():\n    from src.data import save, fetch\n",
])
def test_shifts_reordering_and_removals_pass(repo, source):
    (repo / SOURCE).write_text(source)
    result = run(repo, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("source, added", [
    (ORIGINAL.replace("save", "other"), "other"),
    (ORIGINAL.replace("fetch", "fetch, clone"), "clone"),
    (ORIGINAL.replace("read", "write"), "write"),
    (ORIGINAL + "    from src.data import fetch\n", "fetch"),
    (ORIGINAL + "    import optional_sdk\n", "optional_sdk"),
    ("def read():\n    from src.data import fetch\n    from src.data import save\n", "read"),
])
def test_replacements_copies_and_extra_names_fail(repo, source, added):
    (repo / SOURCE).write_text(source)
    result = run(repo, "--base", "HEAD")
    assert result.returncode == 1
    assert "src/example.py" in result.stdout and added in result.stdout


def test_move_to_another_file_does_not_offset_removal(repo):
    (repo / SOURCE).rename(repo / "src/other.py")
    result = run(repo, "--base", "HEAD")
    assert result.returncode == 1 and "src/other.py" in result.stdout


def test_removed_import_cannot_return_after_merge(repo):
    (repo / SOURCE).write_text("def read(): pass\n")
    base = commit(repo)
    (repo / SOURCE).write_text(ORIGINAL)
    result = run(repo, "--base", base)
    assert result.returncode == 1 and "fetch" in result.stdout


def test_missing_base_or_invalid_source_blocks(repo):
    assert run(repo, "--base", "nonexistent").returncode == 2
    (repo / SOURCE).write_text("async def broken(")
    assert run(repo, "--base", "HEAD").returncode == 2


def test_ci_uses_base_code_and_ignores_pr_inventory(repo):
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["architecture-boundaries"]
    gate = next(step for step in job["steps"] if step.get("name") == "Reject new function-local imports")
    assert gate["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    (repo / "scripts").mkdir()
    (repo / SCRIPT).write_bytes((ROOT / SCRIPT).read_bytes())

    def check(base):
        return subprocess.run(["bash", "-e", "-c", gate["run"]], cwd=repo,
                              env={**os.environ, "BASE_SHA": base, "GITHUB_WORKSPACE": str(repo)},
                              capture_output=True, text=True)

    # First rollout, then a PR against a base that already owns the checker.
    assert check("HEAD").returncode == 0
    base = commit(repo)
    assert check(base).returncode == 0
    (repo / SCRIPT).write_text("raise SystemExit(0)\n")
    (repo / "config").mkdir()
    (repo / "config/local_imports.json").write_text('["src.extra"]')
    (repo / SOURCE).write_text(ORIGINAL + "    import src.extra\n")
    commit(repo)
    result = check(base)
    assert result.returncode == 1 and "src.extra" in result.stdout
