"""The existing suite enforces the import graph through its public CLI."""
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_import_cycles.py"
ALLOWLIST = Path("config/import_cycle_allowlist.v1.json")
PAIR = ["src.a -> src.b", "src.b -> src.a"]


def project(root, files, edges=()):
    for name, code in files.items():
        path = root / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
    config = root / ALLOWLIST
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps(list(edges), indent=2) + "\n", encoding="utf-8")


def check(root, *extra):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--allowlist", str(root / ALLOWLIST), *extra],
        capture_output=True, text=True,
    )


def test_local_import_closes_cycle(tmp_path):
    project(tmp_path, {"a.py": "import src.b", "b.py": "def load():\n    import src.a"})
    result = check(tmp_path)
    assert result.returncode == 1, result.stderr
    for edge, location in zip(PAIR, ["src/a.py:1", "src/b.py:2"]):
        assert f"{location}: new cycle edge: {edge}" in result.stdout


def test_import_runs_parent_package_initializer(tmp_path):
    project(tmp_path, {
        "a.py": "import src.pkg.child\nVALUE = 1",
        "pkg/__init__.py": "from src.a import VALUE",
        "pkg/child.py": "",
    })
    imported = subprocess.run([sys.executable, "-c", "import src.a"], cwd=tmp_path,
                              capture_output=True, text=True)
    assert "partially initialized module" in imported.stderr
    result = check(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "src/a.py:1: new cycle edge: src.a -> src.pkg" in result.stdout
    assert "src/pkg/__init__.py:1: new cycle edge: src.pkg -> src.a" in result.stdout


def test_exact_allowlist_and_deduplication(tmp_path):
    project(tmp_path, {"a.py": "import src.b\nimport src.b", "b.py": "import src.a"}, PAIR)
    assert check(tmp_path).returncode == 0


def test_stale_allowlist(tmp_path):
    project(tmp_path, {"a.py": "import src.b", "b.py": ""}, [PAIR[0]])
    result = check(tmp_path)
    assert result.returncode == 1
    assert f"{ALLOWLIST}:2: stale cycle edge: {PAIR[0]}" in result.stdout


def test_new_edge_between_existing_cycle_members(tmp_path):
    project(tmp_path, {"a.py": "import src.b\nimport src.c", "b.py": "import src.c", "c.py": "import src.a"},
            ["src.a -> src.b", "src.b -> src.c", "src.c -> src.a"])
    result = check(tmp_path)
    assert result.returncode == 1
    assert "src/a.py:2: new cycle edge: src.a -> src.c" in result.stdout


@pytest.mark.parametrize("statement", [
    "from . import b", "from src import b", "import src.b",
    "from importlib import import_module as load\n    load('src.b')",
    "import importlib as lib\n    lib.import_module('.b', __package__)",
    "__import__('src.b')",
])
def test_nested_class_or_function_imports(tmp_path, statement):
    project(tmp_path, {"a.py": f"class Consumer:\n    {statement}", "b.py": "import src.a"})
    result = check(tmp_path)
    assert result.returncode == 1
    assert "new cycle edge: src.a -> src.b" in result.stdout


@pytest.mark.parametrize("header, guard", [("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
                                           ("import typing as t", "t.TYPE_CHECKING")])
def test_type_only_branch_and_runtime_else(tmp_path, header, guard):
    code = f"{header}\nif {guard}:\n    import src.b"
    project(tmp_path, {"a.py": code, "b.py": "import src.a"})
    assert check(tmp_path).returncode == 0
    project(tmp_path, {"a.py": code + "\nelse:\n    import src.b"})
    result = check(tmp_path)
    assert result.returncode == 1
    assert "src/a.py:5: new cycle edge" in result.stdout


def test_ordinary_runtime_flag_is_counted(tmp_path):
    project(tmp_path, {"a.py": "def load(TYPE_CHECKING):\n    if TYPE_CHECKING:\n        import src.b",
                       "b.py": "import src.a"})
    assert check(tmp_path).returncode == 1


@pytest.mark.parametrize("contents", [b"def broken(:", b"\xff"])
def test_uninspectable_source_fails_closed(tmp_path, contents):
    project(tmp_path, {"a.py": ""})
    (tmp_path / "src/a.py").write_bytes(contents)
    result = check(tmp_path)
    assert result.returncode == 1
    assert "src/a.py" in result.stderr


def test_missing_source_target_fails_closed(tmp_path):
    project(tmp_path, {"a.py": ""})
    (tmp_path / "src/b.py").symlink_to(tmp_path / "unavailable")
    result = check(tmp_path)
    assert result.returncode == 1
    assert "src/b.py" in result.stderr


def commit_base(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                    "commit", "-qm", "base"], cwd=tmp_path, check=True)


@pytest.mark.parametrize("bootstrap", [False, True])
def test_same_pr_cannot_allow_new_cycle(tmp_path, bootstrap):
    project(tmp_path, {"a.py": "import src.b", "b.py": ""})
    if bootstrap:
        (tmp_path / ALLOWLIST).unlink()
    commit_base(tmp_path)
    project(tmp_path, {"b.py": "import src.a"}, PAIR)
    result = check(tmp_path, "--base", "HEAD")
    assert result.returncode == 1
    assert f"new allowance: {PAIR[0]}" in result.stdout


def test_paired_removal_is_allowed(tmp_path):
    project(tmp_path, {"a.py": "import src.b", "b.py": "import src.a"}, PAIR)
    commit_base(tmp_path)
    project(tmp_path, {"b.py": ""})
    result = check(tmp_path, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr


def test_required_handoff_uses_base_checker_and_allowlist(tmp_path):
    workflow = yaml.safe_load((ROOT / ".github/workflows/pr-handoff.yml").read_text())
    steps = workflow["jobs"]["handoff-contract"]["steps"]
    gate = next(step for step in steps if step.get("name") == "Reject new cyclic imports")
    assert gate["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("check_import_cycles.py", "check_architecture_boundaries.py"):
        (scripts / name).write_bytes((ROOT / "scripts" / name).read_bytes())
    project(tmp_path, {"a.py": "import src.b", "b.py": ""})
    commit_base(tmp_path)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()

    def run_gate():
        return subprocess.run(
            ["bash", "-e", "-c", gate["run"]], cwd=tmp_path,
            env={**os.environ, "BASE_SHA": base, "GITHUB_WORKSPACE": str(tmp_path), "TMPDIR": str(tmp_path)},
            capture_output=True, text=True,
        )

    valid = run_gate()
    assert valid.returncode == 0, valid.stdout + valid.stderr
    (scripts / "check_import_cycles.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    project(tmp_path, {"b.py": "def load():\n    import src.a"}, PAIR)
    blocked = run_gate()
    assert blocked.returncode == 1, blocked.stdout + blocked.stderr
    assert f"new allowance: {PAIR[1]}" in blocked.stdout


def test_repository_import_cycles():
    args = []
    event_name = os.getenv("GITHUB_EVENT_NAME")
    if event_name in {"pull_request", "push"}:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        base = event["pull_request"]["base"]["sha"] if event_name == "pull_request" else event["before"]
        args = ["--base", base]
    result = check(ROOT, *args)
    assert result.returncode == 0, result.stdout + result.stderr
