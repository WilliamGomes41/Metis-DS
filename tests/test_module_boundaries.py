"""Run the actual PR step on tiny Git histories.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECKER = "scripts/check_module_boundaries.py"


def commit(repo):
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "snapshot"], cwd=repo, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "scripts").mkdir()
    for name in ("check_architecture_boundaries.py", "check_import_cycles.py"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts")
    (tmp_path / "src/review").mkdir(parents=True)
    (tmp_path / "src/operations_console_app.py").touch()
    (tmp_path / "src/review/rules.py").write_text("def check():\n    import sqlite3\n")
    (tmp_path / "src/review/db_store.py").write_text("import sqlite3\n")
    commit(tmp_path)
    shutil.copy(ROOT / CHECKER, tmp_path / CHECKER)
    return tmp_path


def gate(repo, base="HEAD", code=0):
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["architecture-boundaries"]
    step = next(s for s in job["steps"] if s.get("name") == "Reject new module boundary violations")
    assert step["if"] == "github.event_name == 'pull_request'"
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    result = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=repo,
                            env={**os.environ, "BASE_SHA": base, "GITHUB_WORKSPACE": str(repo)},
                            capture_output=True, text=True)
    assert result.returncode == code, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize("source,rule", [
    ("from . import db_store", "domain->storage src.review.db_store"),
    ("from fastapi import Request", "domain->presentation fastapi"),
    ("import src.operations_console_app", "domain->composition"),
    ("def check():\n    import psycopg as db", "domain->storage psycopg"),
    ("conn.execute('SELECT 1')", "domain->SQL"),
    ("x=1\n" * 1001, "lines=1001 allowed=1000"),
    ("".join(f"async def f{i}(): pass\n" for i in range(36)), "functions=36 allowed=35"),
])
def test_first_rollout_blocks_new_violation(repo, source, rule):
    (repo / "src/review/new.py").write_text(source)
    result = gate(repo, code=1)
    assert "NEW src/review/new.py:" in result and rule in result


def test_exception_cannot_move_or_return(repo):
    path = repo / "src/review/rules.py"
    old = path.read_text()
    path.write_text("\n" + old)
    gate(repo)
    path.write_text(old.replace("check", "moved"))
    assert "module.moved" in gate(repo, code=1)
    path.write_text("")
    other = repo / "src/review/other.py"
    other.write_text(old)
    assert "NEW src/review/other.py:2" in gate(repo, code=1)
    other.write_text("")
    gate(repo)
    base = commit(repo)
    path.write_text(old)
    assert "allowed=0" in gate(repo, base, 1)


def test_same_pr_cannot_relax_checker_or_inventory(repo):
    base = commit(repo)
    (repo / CHECKER).write_text("raise SystemExit(0)")
    (repo / "scripts/check_architecture_boundaries.py").write_text("def _imports(*args): return []")
    (repo / "src/review/rules.py").write_text("def check():\n    import sqlite3\n    import sqlite3\n")
    commit(repo)
    assert "module.check=2 allowed=1" in gate(repo, base, 1)


def test_split_and_app_registration(repo):
    rules = repo / "src/review/rules.py"
    rules.write_text("x=1\n" * 1020)
    base = commit(repo)
    rules.write_text("x=1\n" * 1021)
    assert "lines=1021 allowed=1020" in gate(repo, base, 1)
    rules.write_text("x=1\n" * 510)
    (repo / "src/review/facts.py").write_text("y=2\n" * 510)
    app = repo / "src/console_asgi.py"
    app.write_text("from src.review import db_store, rules\nfrom fastapi import FastAPI\napp = FastAPI()\n")
    gate(repo, base)
    app.write_text(app.read_text() + "conn.execute('SELECT 1')\n")
    assert "composition->SQL" in gate(repo, base, 1)


def test_cross_domain_count_and_invalid_source(repo):
    path = repo / "src/review/new.py"
    for i in range(5):
        folder = repo / f"src/d{i}"
        folder.mkdir()
        (folder / "facts.py").touch()
    path.write_text("".join(f"from src.d{i} import facts\n" for i in range(5)))
    assert "src/review/new.py:5 domains=5 allowed=4" in gate(repo, code=1)
    path.write_text("def invalid(:")
    assert "unavailable" in gate(repo, code=2)


@pytest.mark.parametrize("file,source,rule", [
    ("panel_ui.py", "from .db_store import load", "presentation->storage"),
    ("db_store.py", "from starlette.responses import Response", "storage->presentation"),
])
def test_adapters_cannot_depend_on_each_other(repo, file, source, rule):
    (repo / "src/review" / file).write_text(source)
    assert rule in gate(repo, code=1)


@pytest.mark.parametrize("source,line", [
    ("from src.review.rules import (\n    check,\n    _helper as public,\n)", 3),
    ("from .rules import _helper", 1),
    ("from . import rules as provider\nprovider._helper()", 2),
    ("import src.review.rules as provider\nprovider._helper()", 2),
    ("import src.review.rules\nsrc.review.rules._helper()", 2),
    ("def use(): return rules._helper()\nfrom src.review import rules", 1),
    ("from . import rules\nrules._helper()\nf = lambda rules: rules._other", 2),
])
def test_private_dependency_uses_original_name_and_location(repo, source, line):
    (repo / "src/review/new.py").write_text(source)
    result = gate(repo, code=1)
    assert f"NEW src/review/new.py:{line} private src.review.rules._helper" in result
    assert "Private references from review: 1" in result


def test_private_members_are_only_checked_across_internal_modules(repo):
    (repo / "src/review/new.py").write_text(
        "from .rules import check as _check\n"
        "from . import new as myself, rules\n"
        "from external import _helper\n"
        "def _private(): return myself._private, _check, _helper, rules.__name__\n"
        "def other(rules): return rules._attribute\n"
        "def unrelated():\n    from . import rules as obj\n    return obj.check()\n"
        "def separate(obj): return obj._local\n")
    gate(repo)


def test_private_allowance_is_local_to_symbol_scope_and_current_base(repo):
    path = repo / "src/review/new.py"
    (repo / "src/review/other.py").touch()
    initial = "from . import rules as source\ndef read(): return source._value\n"
    path.write_text(initial)
    base = commit(repo)
    path.write_text("\n" + initial.replace("source", "renamed"))
    assert "private src.review.rules._value in module.read=1" in gate(repo, base)
    for changed in (initial.replace("_value", "_other"), initial.replace("read", "write"),
                    initial.replace("rules", "other"),
                    initial.replace("source._value", "source._value, source._value")):
        path.write_text(changed)
        assert "private src.review." in gate(repo, base, 1)
    path.write_text("")
    gate(repo, base)
    reduced = commit(repo)
    path.write_text(initial)
    assert "allowed=0" in gate(repo, reduced, 1)
