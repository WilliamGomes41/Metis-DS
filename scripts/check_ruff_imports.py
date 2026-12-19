#!/usr/bin/env python3
"""Compare Ruff import diagnostics with the exact base, without importing src."""
import argparse
import ast
from collections import Counter
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile


def inventory(root, *, show=False):
    # No project configuration, ignore files or inline suppressions can mask a new import.
    if not (root / "src").is_dir():
        raise ValueError("Missing src directory")
    output = subprocess.check_output([
        "ruff", "check", "--isolated", "--no-cache", "--no-respect-gitignore", "--ignore-noqa",
        "--target-version", "py312", "--select", "F401,E402", "--output-format", "json",
        "--config", 'include=["*.py"]', "--config", "exclude=[]", "--exit-zero", "src",
    ], cwd=root)
    files = {}
    counts = Counter()
    keys = Counter()
    for item in json.loads(output):
        path = Path(item["filename"]).relative_to(root)
        code = item["code"]
        line = item["location"]["row"]
        if code not in {"F401", "E402"}:
            raise ValueError(f"{path}:{line} {code} {item['message']}")
        counts[path, code] += 1
        if path not in files:
            text = (root / path).read_text(encoding="utf-8-sig")
            files[path] = list(ast.walk(ast.parse(text, filename=str(path)))), text.split("\n")
        nodes, lines = files[path]
        source = lines[line - 1]
        column = item["location"]["column"] - 1
        scope = ".".join(n.name for n in nodes
                         if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                         and n.lineno <= line <= n.end_lineno)
        if code == "F401":
            # Ruff points to the local binding, including aliases. Keep its origin as well.
            binding = source[column:item["end_location"]["column"] - 1]
            keys[path, code, scope, item["message"], binding] += 1
        else:
            # E402 covers the whole statement. Count both statements and names so
            # deletions and reordering are safe while replacements and splits fail.
            offset = len(source[:column].encode())
            node, = (n for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom))
                     and n.lineno == line and n.col_offset == offset)
            module = "." * node.level + (node.module or "") if isinstance(node, ast.ImportFrom) else ""
            keys[path, code, scope, module, ""] += 1
            for alias in node.names:
                keys[path, code, scope, module, ast.unparse(alias)] += 1
    if show:
        for path, code in sorted(counts):
            print(path, code, counts[path, code])
    totals = Counter()
    for (_, code), count in counts.items():
        totals[code] += count
    print(f"F401={totals['F401']} E402={totals['E402']}")
    return keys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--base", required=True)
    parser.add_argument("--list", action="store_true", help="show current counts per module")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", args.base + "^{commit}"],
            text=True, cwd=root).strip()
        archive = subprocess.check_output(["git", "archive", commit, "src"], cwd=root)
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                files.extractall(tmp, filter="data")
            print("Base", commit)
            base = inventory(Path(tmp).resolve())
        print("Current")
        extra = inventory(root, show=args.list) - base
    except (OSError, ValueError, SyntaxError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"Cannot verify Ruff import diagnostics: {error}")
        return 2
    for (path, code, scope, origin, name), count in sorted(extra.items()):
        print(f"+{count} {path} {code} {scope} {origin} {name}")
    return int(bool(extra))


if __name__ == "__main__":
    raise SystemExit(main())
