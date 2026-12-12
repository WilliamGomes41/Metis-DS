#!/usr/bin/env python3
"""Compare function-local imports against the exact base tree, without importing src."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import io
from pathlib import Path
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]


class Inventory(ast.NodeVisitor):
    def __init__(self):
        self.scope = []
        self.depth = 0
        self.statements = Counter()
        self.names = Counter()
        self.rows = []
        self.internal = 0
        self.internal_files = set()

    def add(self, path, contents):
        self.path = path
        self.visit(ast.parse(contents, filename=path))

    def visit_scope(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_ClassDef = visit_scope

    def visit_FunctionDef(self, node):
        self.depth += 1
        self.visit_scope(node)
        self.depth -= 1

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node):
        if not self.depth:
            return
        names = [item.name for item in node.names]
        module = ""
        if isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
        modules = [module] if module else names
        if any(name.startswith(".") or name.split(".")[0] == "src" for name in modules):
            self.internal += 1
            self.internal_files.add(self.path)
        prefix = f"from {module} import" if module else "import"
        key = (self.path, ".".join(self.scope), prefix)
        self.statements[key] += 1
        for name in names:
            self.names[(*key, name)] += 1
        self.rows.append((*key, ", ".join(names)))

    visit_ImportFrom = visit_Import

    def additions(self, base):
        # Members catch a name appended to an existing import. Statement counts
        # also catch a split into two statements with the same set of names.
        reported = set()
        for key, count in sorted((self.names - base.names).items()):
            reported.add(key[:-1])
            yield f"+{count} {' '.join(key)}"
        for key, count in sorted((self.statements - base.statements).items()):
            if key not in reported:
                imports = sorted(names for *owner, names in self.rows if tuple(owner) == key)
                yield f"+{count} statement(s) {' '.join(key)} {' / '.join(imports)}"


def base_inventory(root, revision):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    commit = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    result = Inventory()
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit, "src"))) as archive:
        for member in archive:
            if member.isfile() and member.name.endswith(".py"):
                result.add(member.name, archive.extractfile(member).read())
    return result


def current_inventory(root):
    def fail(error):
        raise error

    result = Inventory()
    for folder, _, files in (root / "src").walk(on_error=fail):
        for name in files:
            if name.endswith(".py"):
                path = folder / name
                result.add(path.relative_to(root).as_posix(), path.read_bytes())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--base", help="trusted base revision")
    parser.add_argument("--list", action="store_true", help="print every local import statement")
    args = parser.parse_args()
    if not args.base and not args.list:
        parser.error("provide --base or --list")
    try:
        current = current_inventory(args.root)
        if args.list:
            for row in sorted(current.rows):
                print(" ".join(row))
        files = len({row[0] for row in current.rows})
        print(f"Function-local imports: {len(current.rows)} statements in {files} files")
        print(f"{current.internal} internal in {len(current.internal_files)} files, "
              f"{len(current.rows) - current.internal} other statements")
        if args.base:
            base = base_inventory(args.root, args.base)
            extra = list(current.additions(base))
            if extra:
                print("New function-local imports are blocked. Move imports to module scope.")
                print("\n".join(extra))
                return 1
            print(f"PASS (base {len(base.rows)} statements, {base.internal} internal)")
    except (OSError, ValueError, SyntaxError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"Cannot verify function-local imports: {error}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
