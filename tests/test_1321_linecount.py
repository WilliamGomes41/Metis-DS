"""Both sides of the route totals reconcile to numstat, including a moved file."""
import subprocess

from scripts.vorming_cleanup_linecount import UNASSIGNED, report


def test_shifted_ranges_and_renames_do_not_double_count(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    def commit():
        git("add", "-A")
        git("-c", "user.name=CI", "-c", "user.email=ci@example.test", "commit", "-qm", "snapshot")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    src = tmp_path / "src"
    src.mkdir()
    original = src / "old file.py"
    original.write_text("before\na0\na1\na2\nb0\nb1\nafter\n")
    measured = commit()
    inv = {"baseline": measured, "entries": [
        {"path": "src/old file.py", "category": "route A", "lines": [2, 4]},
        {"path": "src/old file.py", "category": "route B", "lines": [5, 6]}],
        "related_files": {"tests/check.txt": "route B"}}
    original.write_text("new intro\n" + original.read_text())
    base = commit()
    zero = report(tmp_path, inv, base, base)
    assert (zero["added"], zero["deleted"], zero["net"], zero["files"]) == (0, 0, 0, [])
    moved = src / "new file.py"
    original.rename(moved)
    moved.write_text(moved.read_text().replace("a1\n", "").replace("b0\n", "b0\ninserted\n"))
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/check.txt").write_text("a test\n")
    (tmp_path / "config").mkdir()
    (tmp_path / "config/new.txt").write_text("other\n")
    result = report(tmp_path, inv, base, commit())
    assert result["renames"] == [{"from": "src/old file.py", "to": "src/new file.py"}]
    assert (result["added"], result["deleted"], result["net"]) == (3, 1, 2)
    assert {(r["route"], r["kind"]): (r["added"], r["deleted"]) for r in result["routes"]} == {
        ("route A", "productcode"): (0, 1), ("route B", "productcode"): (1, 0),
        ("route B", "tests"): (1, 0), (UNASSIGNED, "overig"): (1, 0)}


def test_numstat_uses_the_zero_context_alignment_of_the_hunks(monkeypatch, tmp_path):
    # Context can slide a moved block; the totals must use the hunks' own alignment.
    import scripts.vorming_cleanup_linecount as linecount

    calls = []

    def git(root, *args):
        calls.append(args)
        return b""

    monkeypatch.setattr(linecount, "git", git)
    list(linecount.numstat(tmp_path, "base", "head"))
    assert calls and calls[0][:2] == ("diff", "--numstat") and "--unified=0" in calls[0]
