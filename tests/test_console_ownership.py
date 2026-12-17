"""Exercise the PR gate against tiny Git histories and both production consoles.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from functools import partialmethod
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from scripts.check_console_ownership import CONSOLES, CRITICAL, external_access, inventory, measure, violations

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/check_console_ownership.py")
MODULE = Path("src/workflows/workflow_badge_counts_postgres_v1.py")


def test_production_consoles_expose_decision_owners():
    views = measure(ROOT)
    assert set(views) == {"Azure", "Durable"}
    for view in views.values():
        assert not list(violations(view, view))
        assert "builtins.object" not in view["mro"]
        assert view["methods"]["__init__"]


def test_descriptors_cannot_hide_overlap():
    class Parent:
        def review_object(self, value):
            return value

    class Child(Parent):
        review_object = partialmethod(Parent.review_object, None)

    assert len(inventory(Child)["methods"]["review_object"]) == 2


def source(bases="Left, Right", left="", right=""):
    methods = "".join(f"    def {name}(self): pass\n" for name in CRITICAL)
    return (
        "class Root:\n    def __init__(self): pass\n" + methods
        + "class Left(Root):\n    def correct_object(self): pass\n" + left
        + "class Right(Root):\n    def correct_object(self): pass\n" + right
        + "class Extra: pass\n"
        + "".join(f"class {name}({bases}): pass\n" for name in CONSOLES.values())
    )


def gate(repo, original, changed, *, rollout=False):
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / MODULE).parent.mkdir(parents=True)
    (repo / "src/__init__.py").touch()
    (repo / MODULE).write_text(original)
    (repo / SCRIPT).parent.mkdir()
    if not rollout:
        shutil.copy(ROOT / SCRIPT, repo / SCRIPT)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "base"], cwd=repo, check=True)
    (repo / MODULE).write_text(changed)
    if rollout:
        shutil.copy(ROOT / SCRIPT, repo / SCRIPT)
    else:
        (repo / SCRIPT).write_text("raise SystemExit(0)")
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    step = next(s for s in jobs["preflight"]["steps"] if s.get("name") == "Guard production console ownership")
    assert step["if"] == "github.event_name == 'pull_request'"
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    assert "preflight" in jobs["test"]["needs"]
    return subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=repo,
                          env={**os.environ, "BASE_SHA": "HEAD"}, capture_output=True, text=True)


@pytest.mark.parametrize("changed,reason", [
    (source("Left, Right, Extra"), "MRO depth"),
    (source("Right, Left"), "correct_object: critical owner"),
    (source(left="    def __init__(self): pass\n"), "__init__: implementation order"),
    (source(left="    @staticmethod\n    def publish(): pass\n"), "publish: critical owner"),
    (source(right="    def publish(self): pass\n"), "publish: implementation order"),
    (source().replace("    def publish(self): pass\n", ""), "publish: critical owner"),
])
def test_pr_cannot_relax_checker(tmp_path, changed, reason):
    result = gate(tmp_path, source(), changed)
    assert result.returncode != 0
    for name in CONSOLES:
        assert f"{name}: {reason}" in result.stderr, result.stderr


def test_single_owner_move_without_overlap_is_blocked(tmp_path):
    method = "    def publish(self): pass\n"
    moved = source().replace(method, "").replace("class Left(Root):\n", "class Left(Root):\n" + method)
    result = gate(tmp_path, source(), moved)
    assert result.returncode != 0
    assert "publish: critical owner" in result.stderr


def test_equal_counts_cannot_trade_overlaps(tmp_path):
    extra = "    def helper(self): pass\n"
    old = source(left=extra, right=extra)
    result = gate(tmp_path, old, old.replace("helper", "other"))
    assert result.returncode != 0
    assert "other: implementation order" in result.stderr


def test_rollout_allows_removing_redundant_base(tmp_path):
    result = gate(tmp_path, source(), source("Left"), rollout=True)
    assert result.returncode == 0, result.stderr
    assert "depth=3" in result.stdout


def test_removed_layer_and_constructor_cannot_return(tmp_path):
    reduced = source("Left")
    restored = source(left="    def __init__(self): pass\n", right="    def review_object(self): pass\n")
    result = gate(tmp_path, reduced, restored)
    assert result.returncode != 0
    for name in CONSOLES:
        for reason in ("MRO depth", "__init__: implementation order", "review_object: implementation order"):
            assert f"{name}: {reason}" in result.stderr, result.stderr


def caller(body, name="change"):
    return source() + f"def {name}(console, con, sid):\n    {body}\n"


@pytest.mark.parametrize("body", [
    "console._bindings = {}",
    "other._bindings[sid]['a'] = 1",
    "del console._bindings[sid]",
    "console._bindings[sid].append(1)",
    "console._bindings.update({})",
    "con.execute('SELECT * FROM workflow.annotation_sets')",
    "con.execute(query='DELETE FROM workflow.annotation_sets')",
    "con.executemany(query='DELETE FROM workflow.annotation_sets', params_seq=[])",
    '''con.executemany('update "workflow"."annotation_sets" SET generation=1', [])''',
])
def test_trusted_gate_blocks_new_external_access(tmp_path, body):
    result = gate(tmp_path, source(), caller(body))
    assert result.returncode == 1
    assert f"{MODULE}:change" in result.stderr, result.stderr


@pytest.mark.parametrize("old,new", [
    ("console._bindings.pop(sid)", "other._bindings.pop(sid)"),
    ("console._bindings[sid] = []", "console._bindings[sid] = rows"),
    ("console._bindings.clear()", "console._bindings.clear(); console._bindings.clear()"),
    ("con.execute('SELECT 1 FROM workflow.annotation_sets')",
     "con.execute('DELETE FROM workflow.annotation_sets')"),
])
def test_external_access_cannot_be_traded_inside_one_function(tmp_path, old, new):
    result = gate(tmp_path, caller(old), caller(new))
    assert result.returncode == 1
    assert f"{MODULE}:change" in result.stderr, result.stderr


def test_removed_access_and_transaction_participation_are_allowed(tmp_path):
    result = gate(tmp_path, caller("console._bindings.clear()"),
                  caller("with console.workflow_document_store._connect() as c: read_heads(c, sid)"))
    assert result.returncode == 0, result.stderr


def test_authorized_storage_and_recovery_are_scoped_to_operations(tmp_path):
    def module(path, code):
        target = tmp_path / "src" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code)

    module("vorming/human_annotation_v1.py",
           "def save(con): con.execute('UPDATE workflow.annotation_sets SET generation=1')")
    module("workflows/formation_recovery_v1.py",
           "def _validate_annotations(con): con.execute('SELECT * FROM workflow.annotation_sets')")
    module("workflows/workflow_review_cutover_v1.py",
           "class _PostgresWorkflowReviewMixin:\n    def _save_bindings(self): self._bindings = {}")
    assert not external_access(tmp_path)
    module("workflows/formation_recovery_v1.py",
           "def _validate_annotations(con): con.execute('DELETE FROM workflow.annotation_sets')")
    module("vorming/human_annotation_v1.py",
           "def foreign(con): con.execute('SELECT * FROM workflow.annotation_sets')")
    module("workflows/workflow_review_cutover_v1.py",
           "class _PostgresWorkflowReviewMixin:\n    def _save_bindings(self, console): console._bindings = {}")
    assert external_access(tmp_path).total() == 3
