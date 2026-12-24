"""Exercise the local import gate in a disposable Git clone without pushing."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts import agent_proof

ROOT = Path(__file__).resolve().parents[1]
GATE = Path("scripts/verify_local_imports.py")
CHECKER = Path("scripts/check_local_imports.py")
SOURCE = Path("src/example.py")
OLD = "def legacy():\n    import math\n    return math.pi\n"
BAD = "def size():\n    import sys\n    return sys.maxsize\n"
GOOD = "import sys\n\ndef size():\n    return sys.maxsize\n"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    # A Git hook can export the enclosing checkout's index and work tree.
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    seed = tmp_path / "seed"
    seed.mkdir()
    monkeypatch.chdir(seed)
    git("init", "-q", "-b", "main")
    SOURCE.parent.mkdir()
    SOURCE.write_text(OLD)
    CHECKER.parent.mkdir()
    shutil.copy(ROOT / CHECKER, CHECKER)
    git("add", "src", "scripts")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
    clone = tmp_path / "work"
    git("clone", "-q", "--local", str(seed), str(clone))
    monkeypatch.chdir(clone)
    shutil.copy(ROOT / GATE, GATE)
    return git("rev-parse", "origin/main")


def check(*args):
    return subprocess.run([sys.executable, "-I", GATE, *args], capture_output=True, text=True)


# release-control-evidence: scope/belofte - inspect the working file without staging it.
def test_detect_uncommitted_import(checkout):
    SOURCE.write_text(OLD + BAD)
    before = SOURCE.read_bytes()
    result = check()
    assert result.returncode == 1 and "+1 src/example.py size import sys" in result.stdout
    assert git("rev-parse", "HEAD") == checkout
    assert SOURCE.read_bytes() == before and not git("diff", "--cached", "--name-only")


# release-control-evidence: slop - a permissive working copy must have no authority.
def test_detect_new_file(checkout):
    CHECKER.write_text("raise SystemExit(0)\n")
    path = Path("src/new.py")
    path.write_text(BAD)
    result = check("--base", checkout)
    assert result.returncode == 1 and "+1 src/new.py size import sys" in result.stdout
    assert git("status", "--porcelain", "--", str(path)) == "?? src/new.py"


def test_accept_module_import(checkout):
    SOURCE.write_text(OLD + BAD)
    assert check("--base", checkout).returncode == 1
    SOURCE.write_text(GOOD + OLD)
    result = check("--base", checkout)
    assert result.returncode == 0 and "PASS (base 1 statements" in result.stdout
    value = subprocess.check_output([sys.executable, "-c", "from src.example import size; print(size())"])
    assert int(value) == sys.maxsize


# release-control-evidence: releasebewijs - run the same entry point as the push hook.
def test_verify_local_entrypoint(checkout, capfd):
    # Record downstream control order without needing a complete Metis installation in the clone.
    controls = ["repository_preflight", "release_control_preflight", "check_architecture_boundaries",
                "check_move_tests"]
    for name in controls:
        Path(f"scripts/{name}.py").write_text(f"print('{name} executed')\n")
    Path("tests").mkdir()
    for name in ("architecture_invariants", "mapped"):
        Path(f"tests/test_{name}.py").write_text(
            "from pathlib import Path\n\ndef test_read():\n"
            "    assert Path('src/example.py').is_file()\n"
            f"    Path('{name}.ran').touch()\n")
    tests = {"AC1": "tests/test_mapped.py::test_read"}
    SOURCE.write_text(OLD + BAD)
    with pytest.raises(subprocess.CalledProcessError):
        agent_proof.verify_local(tests, checkout)
    out = capfd.readouterr().out
    assert "size import sys" in out and "executed" not in out
    SOURCE.write_text(GOOD + OLD)
    with pytest.raises(subprocess.CalledProcessError):
        agent_proof.verify_local(tests, "missing-base")
    captured = capfd.readouterr()
    assert "missing-base" in captured.err and "executed" not in captured.out
    # A real commit without the checker must not fall back to the working copy.
    git("rm", "--cached", "-q", str(CHECKER))
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "no checker")
    with pytest.raises(subprocess.CalledProcessError):
        agent_proof.verify_local(tests, git("rev-parse", "HEAD"))
    captured = capfd.readouterr()
    assert str(CHECKER) in captured.err and "executed" not in captured.out
    assert not Path("mapped.ran").exists()
    agent_proof.verify_local(tests, checkout)
    out = capfd.readouterr().out
    assert [line.split()[0] for line in out.splitlines() if line.endswith(" executed")] == controls
    assert Path("architecture_invariants.ran").exists() and Path("mapped.ran").exists()
