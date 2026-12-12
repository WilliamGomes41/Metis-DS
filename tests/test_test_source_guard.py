"""Regression cases for the CI inventory of tests tied to implementation text.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from pathlib import Path
import os
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/check_test_sources.py")
FILE = Path("tests/test_example.py")
OLD = """import inspect
def test_old():
    raw = inspect.getsource(handler)
    assert 'call()' in raw
"""


def commit(root):
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "snapshot"], cwd=root, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / FILE).write_text(OLD)
    commit(tmp_path)
    return tmp_path


def check(repo, code):
    (repo / FILE).write_text(code)
    return subprocess.run([sys.executable, "-I", ROOT / SCRIPT, "--root", repo, "--base", "HEAD"],
                          capture_output=True, text=True)


@pytest.mark.parametrize("code", [
    OLD.replace("test_old", "test_renamed"),
    OLD.replace("call()", "other()"),
    OLD.replace("handler", "other_handler"),
    OLD + "    assert 'call()' in raw\n",
    "import inspect as i\ndef test_a():\n assert 'sql' in i.getsource(query)",
    "from inspect import getsource as read\ndef test_a():\n assert read(query).count('sql') == 1",
    "import inspect\nread = inspect.getsource\nasync def test_a():\n assert read(query) == 'sql'",
    "def test_a():\n read = Path('src/file.py').read_text\n assert 'sql' in read()",
    "def test_a():\n assert 'sql' in load(Path('query.py'))\ndef load(file):\n return file.read_text()",
    "def test_a():\n assert 'sql' in Path('src/query.py').read_text()",
    "APP = ROOT / 'src' / 'app.py'\nclass TestApp:\n def test_a(self):\n  copy = APP.read_text().split('def')[1]\n  assert 'sql' not in copy",
    "def test_a():\n p = Path(module.__file__)\n body = p.read_text()\n assert re.search('sql', body)",
])
def test_added_or_replaced_source_assertion_fails(repo, code):
    result = check(repo, code)
    assert result.returncode == 1
    assert "tests/test_example.py::" in result.stdout


@pytest.mark.parametrize("code", [
    "\n# moved\n" + OLD,
    "def test_label():\n assert 'Opslaan' in client.get('/').text",
    "def test_export():\n assert 'OK' in Path('report.csv').read_text()",
    "def size(text):\n return len(ast.parse(text).body)\ndef test_size():\n assert size(Path('a.py').read_text()) < 50",
    "def test_contract():\n tree = ast.parse(Path('src/module.py').read_text())\n assert not any(isinstance(n, ast.Import) for n in ast.walk(tree))",
    "import inspect\ndef test_label():\n raw = inspect.getsource(handler)\n assert 'Opslaan' in page.text",
])
def test_output_and_structural_contracts_pass(repo, code):
    assert check(repo, code).returncode == 0


def test_removal_is_permanent(repo):
    assert check(repo, "def test_visible(): assert response.status_code == 200").returncode == 0
    commit(repo)
    assert check(repo, OLD).returncode == 1


def test_count_once_and_fail_closed(repo):
    result = check(repo, OLD + "    assert 'old' not in raw\n")
    assert "Implementation tests: 1" in result.stdout and "assertions: 2" in result.stdout
    assert check(repo, "def test_broken(:").returncode == 2


def test_workflow_uses_the_base_checker(repo):
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["architecture-boundaries"]
    step = next(s for s in job["steps"] if s.get("name") == "Reject new implementation-text tests")
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    (repo / "scripts").mkdir()
    (repo / SCRIPT).write_bytes((ROOT / SCRIPT).read_bytes())

    def gate(base):
        return subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo,
                              env={**os.environ, "BASE_SHA": base, "GITHUB_WORKSPACE": str(repo)},
                              capture_output=True, text=True)

    assert gate("HEAD").returncode == 0
    base = commit(repo)
    (repo / SCRIPT).write_text("raise SystemExit(0)")
    (repo / FILE).write_text(OLD.replace("test_old", "test_swap"))
    commit(repo)
    result = gate(base)
    assert result.returncode == 1 and "test_swap" in result.stdout


def test_classification_is_not_a_blanket_exemption(repo):
    path = repo / "tests/test_forensic_trace_v1.py"
    path.write_text(OLD.replace("test_old", "test_module_does_not_import_workflow_or_provider_clients"))
    result = check(repo, OLD)
    assert result.returncode == 1
    assert "contracts: 1" in result.stdout and "NEW tests/test_forensic_trace_v1.py" in result.stdout
