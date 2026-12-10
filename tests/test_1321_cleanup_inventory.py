"""Machine-checkable dispositions for the #1321 audit, including callers outside Vorming.

# release-control-evidence: scope/belofte — inventory and named route contracts
# release-control-evidence: slop — exercise false removal and retention claims
# release-control-evidence: releasebewijs — Git baseline and final dispositions
"""
import ast
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "config/vorming_cleanup_1321.v1.json"
SEARCH_ROOTS = ("src", "tests", "scripts", "config")
BASELINE_DIGEST = "cef6385f8fc2c2a8cd7b82d2b43fe1ee54a4222b962aa70fdbf462b5ffa79c78"
BASELINE = "1422e4772e98f18c0dce74beff3f958ea1a40a89"


def normalized(text):
    return "\n".join(line.strip() for line in text.splitlines()
                     if line.strip() and not line.lstrip().startswith(("#", "//")))


@lru_cache(maxsize=256)
def contents(path):
    return path.read_text(encoding="utf-8")


@lru_cache(maxsize=256)
def python_names(path):
    tree = ast.parse(contents(path))
    definitions = set()
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            definitions.add(node.id)
        elif isinstance(node, ast.ImportFrom):
            package = node.module or ""
            if node.level:
                parent = path.relative_to(ROOT).parts[:-node.level]
                package = ".".join((*parent, package)).rstrip(".")
            for alias in node.names:
                imports.setdefault(alias.asname or alias.name, set()).add(f"{package}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                imports.setdefault(local, set()).add(alias.name if alias.asname else local)
    return definitions, imports


def present(path, anchor):
    if not path.is_file():
        return False
    if "module" in anchor:
        return path.stem == anchor["module"]
    if "symbol" in anchor:
        return anchor["symbol"] in python_names(path)[0]
    return normalized(anchor["text"]) in normalized(contents(path))


def references(path, row):
    anchor = row["anchor"]
    try:
        text = contents(path)
    except UnicodeDecodeError:
        return False
    if "text" in anchor:
        return normalized(anchor["text"]) in normalized(text)
    module = Path(row["path"]).with_suffix("").as_posix().replace("/", ".")
    symbol = anchor.get("symbol", "")
    target = f"{module}.{symbol}" if symbol else module
    name = symbol or module.rsplit(".", 1)[-1]
    if not re.search(rf"\b{re.escape(name)}\b", text):
        return False
    if row.get("unique_name") or target in text:
        return True
    if path.suffix != ".py":
        return bool(re.search(rf"\b{re.escape(module.split('.')[-1])}\.{re.escape(symbol)}\b", text))
    definitions, imports = python_names(path)
    if path == ROOT / row["path"]:
        return name in definitions or any(isinstance(n, ast.Name) and n.id == name
                                          for n in ast.walk(ast.parse(text)))
    for local, origins in imports.items():
        for origin in origins:
            if origin == target or (origin == module and not symbol):
                return True
            if target.startswith(origin + "."):
                suffix = target[len(origin):]
                if re.search(rf"\b{re.escape(local + suffix)}\b", text):
                    return True
                if origin == module and re.search(
                    rf"""\b(?:getattr|hasattr|setattr)\(\s*{re.escape(local)}\s*,\s*["']{re.escape(name)}["']""", text
                ):
                    return True
    return False


def tracked_sources():
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", *SEARCH_ROOTS], cwd=ROOT).decode().split("\0")
    return [ROOT / p for p in paths if p and p != INVENTORY and (ROOT / p).is_file()]


def check_entry(row, source_files):
    path = ROOT / row["path"]
    anchor = row["anchor"]
    assert len(anchor) == 1 and set(anchor) <= {"module", "symbol", "text"}
    assert all(isinstance(s, str) and s.strip() for s in anchor.values())
    status = row["status"]
    assert status in {"open", "removed", "previously_removed", "retained"}
    if status in {"removed", "previously_removed"}:
        assert not present(path, anchor), f"{row['id']} definition remains in {path}"
        leftovers = [str(p.relative_to(ROOT)) for p in source_files if references(p, row)]
        assert not leftovers, (row["id"], leftovers)
        if "route" in row:
            # Negative HTTP probes may keep their request URL. Registration may not survive.
            assert all(row["route"] not in contents(p) for p in source_files
                       if p.is_relative_to(ROOT / "src") and p.suffix in {".js", ".py", ".mjs"})
        return
    if "moved_to" in row:
        # A later split may move an open item; the audited original path stays fixed.
        assert not present(path, anchor), f"{row['id']} definition remains in {path}"
        moved = Path(row["moved_to"])
        assert not moved.is_absolute() and ".." not in moved.parts and moved != Path(row["path"])
        path = ROOT / moved
        # The anchor stays immutable; a moved text block may record its new form separately.
        if "moved_anchor" in row:
            moved_anchor = row["moved_anchor"]
            assert "text" in anchor and set(moved_anchor) == {"text"}, row["id"]
            assert isinstance(moved_anchor["text"], str) and normalized(moved_anchor["text"]), row["id"]
            anchor = moved_anchor
    assert present(path, anchor), (row["id"], path, anchor)
    if status == "open":
        assert row.get("reason", "").strip(), row["id"]
        return
    proof = row["evidence"]
    proof_path = ROOT / proof["path"]
    excerpt = proof["anchor"].strip()
    assert proof["kind"] in {"caller", "contract"} and excerpt
    assert proof_path.is_relative_to(ROOT) and ".." not in Path(proof["path"]).parts
    assert excerpt in contents(proof_path), proof
    if proof["kind"] == "contract":
        assert proof_path.suffix in {".md", ".json", ".yaml", ".yml"}
        assert proof["path"] != INVENTORY and proof["reason"].strip()
    else:
        # A caller witness must refer to the implementation it claims to retain.
        # For a partial block cite the function that encloses it and its real call site.
        target = row
        if "text" in anchor:
            owner = proof["via"]
            if path.suffix == ".py":
                definitions = [n for n in ast.walk(ast.parse(contents(path)))
                               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                               and n.name == owner]
                assert any(normalized(anchor["text"]) in normalized(ast.get_source_segment(contents(path), n))
                           for n in definitions), proof
            else:
                assert owner in contents(path) and re.search(rf"\b{re.escape(owner)}\b", excerpt)
            target = {**row, "anchor": {"symbol": owner}}
        name = next(iter(target["anchor"].values()))
        if row.get("route") and row["route"] in excerpt:
            assert proof_path == path and any(s in excerpt for s in ("route(", ".post(", "add_api_route("))
            return
        assert references(proof_path, target), (row["id"], proof)
        names = {name}
        if proof_path.suffix == ".py":
            module = Path(row["path"]).with_suffix("").as_posix().replace("/", ".")
            wanted = module + "." + name if "symbol" in target["anchor"] else module
            names.update(local for local, origins in python_names(proof_path)[1].items() if wanted in origins)
        assert any(re.search(rf"\b{re.escape(n)}\b", excerpt) for n in names)
        assert not re.match(r"(?:async )?(?:def|class) |(?:from|import) |#|//", excerpt)
        if proof_path == path:
            assert excerpt != name and not re.match(rf"{re.escape(name)}\s*=", excerpt)


def test_cleanup_inventory():
    inventory = json.loads((ROOT / INVENTORY).read_text())
    assert inventory["version"] == 1 and inventory["baseline"] == BASELINE
    entries = inventory["entries"]
    ids = {e["id"] for e in entries}
    assert len(ids) == len(entries)
    initial_ids = {f"1321-{i:03d}" for i in range(1, 93)}
    original = [e for e in entries if e["id"] in initial_ids]
    assert len(original) == 92
    # Keep the original issue ranges auditable while allowing later discoveries and dispositions.
    immutable = ("id", "path", "lines", "category", "anchor", "unique_name", "route")
    key = [[e.get(k) for k in immutable] for e in sorted(original, key=lambda e: e["id"])]
    assert hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() == BASELINE_DIGEST
    # Once both retirement probes are ordinary tests, the removal phase must close every decision.
    probes = ast.parse((ROOT / "tests/test_1321_retired_routes_failfirst.py").read_text())
    pending = [node for node in ast.walk(probes) if isinstance(node, ast.Call)
               and ast.unparse(node.func) == "pytest.mark.xfail"]
    if not pending:
        assert not [e["id"] for e in entries if e["status"] == "open"]
    source_files = tracked_sources()
    for row in entries:
        assert re.fullmatch(r"1321-\d{3,}", row["id"]) and row["category"].strip()
        assert len(row["lines"]) == 2 and 0 < row["lines"][0] <= row["lines"][1]
        assert not Path(row["path"]).is_absolute() and ".." not in Path(row["path"]).parts
        check_entry(row, source_files)


def test_false_dispositions_fail_and_qualified_alias_is_detected(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    definition = src / "old.py"
    definition.write_text("def prepare():\n    pass\n")
    caller = src / "worker.py"
    caller.write_text("from src import old as previous\nprevious.prepare()\n")
    other = src / "other.py"
    other.write_text("def prepare():\n    pass\n")
    row = {"id": "probe", "path": "src/old.py", "anchor": {"symbol": "prepare"}}
    with pytest.raises(AssertionError):
        check_entry(dict(row, status="open", reason=""), [caller])
    with pytest.raises(AssertionError, match="definition remains"):
        check_entry(dict(row, status="removed"), [caller])
    good = {"kind": "caller", "path": "src/worker.py", "anchor": "previous.prepare()"}
    check_entry(dict(row, status="retained", evidence=good), [caller])
    with pytest.raises(AssertionError):
        check_entry(dict(row, status="retained", evidence={**good, "anchor": "missing()"}), [caller])
    definition.unlink()
    with pytest.raises(AssertionError, match="worker.py"):
        check_entry(dict(row, status="previously_removed"), [caller, other])
    check_entry(dict(row, status="removed"), [other])
    other.write_text("def prepare():\n    pass\n")
    check_entry(dict(row, status="open", reason="later", moved_to="src/other.py"), [])
    with pytest.raises(AssertionError):
        check_entry(dict(row, status="open", reason="later", moved_to="src/worker.py"), [])
    definition.write_text("def prepare():\n    pass\n")
    with pytest.raises(AssertionError, match="definition remains"):
        check_entry(dict(row, status="open", reason="later", moved_to="src/other.py"), [])
    # A text anchor may move too; it must leave the audited path.
    (src / "guard.py").write_text("def check(guarded):\n    if guarded:\n        fail()\n")
    text_row = {"id": "probe-text", "path": "src/split.py", "anchor": {"text": "if guarded:\nfail()"},
                "status": "open", "reason": "later", "moved_to": "src/guard.py"}
    check_entry(text_row, [])
    rewritten = dict(text_row, anchor={"text": "if old_form:"})
    with pytest.raises(AssertionError, match="probe-text"):
        check_entry(rewritten, [])
    check_entry(dict(rewritten, moved_anchor={"text": "if guarded:\nfail()"}), [])
    with pytest.raises(AssertionError, match="probe-text"):
        check_entry(dict(rewritten, moved_anchor={"text": "# No executable text"}), [])
    with pytest.raises(AssertionError):
        check_entry(dict(text_row, moved_anchor={"text": "if missing:"}), [])
    (src / "split_kept.py").write_text("def check(guarded):\n    if guarded:\n        fail()\n")
    with pytest.raises(AssertionError, match="definition remains"):
        check_entry(dict(text_row, path="src/split_kept.py"), [])
