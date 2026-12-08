#!/usr/bin/env python3
"""Check src import cycles without loading product code. Print the baseline with --print-allowlist."""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict
import io
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tarfile

from check_architecture_boundaries import _imports


ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = Path("config/import_cycle_allowlist.v1.json")


def source_files(root):
    def on_error(error):
        raise error

    for directory, _, filenames in os.walk(root / "src", onerror=on_error):
        for name in sorted(filenames):
            if name.endswith(".py"):
                path = Path(directory) / name
                yield path.relative_to(root).as_posix(), path.read_bytes()


def runtime_tree(contents, path):
    try:
        tree = ast.parse(contents, filename=path)
    except SyntaxError as error:
        raise ValueError(f"{path}:{error.lineno or 1}: {error.msg}") from error
    # Only skip a positively identified typing guard. If the name is rebound,
    # conservatively count the import as a possible runtime dependency.
    guards = set()
    typing_modules = set()
    other_bindings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                if isinstance(node, ast.Import) and alias.name == "typing":
                    typing_modules.add(name)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "typing" and alias.name == "TYPE_CHECKING":
                    guards.add(name)
                else:
                    other_bindings.add(name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            other_bindings.add(node.id)
        elif isinstance(node, ast.arg):
            other_bindings.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            other_bindings.add(node.name)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            other_bindings.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            other_bindings.add(node.rest)
    guards -= other_bindings | typing_modules
    typing_modules -= other_bindings
    package = path.removesuffix(".py").replace("/", ".").rsplit(".", 1)[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            test = node.test
            negated = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
            guard = test.operand if negated else test
            type_only = isinstance(guard, ast.Name) and guard.id in guards
            qualified = (isinstance(guard, ast.Attribute) and guard.attr == "TYPE_CHECKING"
                         and isinstance(guard.value, ast.Name) and guard.value.id in typing_modules)
            if type_only or qualified:
                if negated:
                    node.orelse = []
                else:
                    node.body = []
        # The shared parser resolves literal package arguments. __package__ in
        # an import_module call represents the package of this source file.
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "package" and isinstance(keyword.value, ast.Name) and keyword.value.id == "__package__":
                    keyword.value = ast.Constant(package)
            if len(node.args) > 1 and isinstance(node.args[1], ast.Name) and node.args[1].id == "__package__":
                node.args[1] = ast.Constant(package)
    return tree


def reachable(graph, start):
    found = {start}
    pending = [start]
    while pending:
        for target in graph[pending.pop()]:
            if target not in found:
                found.add(target)
                pending.append(target)
    return found


def cycle_edges(files):
    imports = {}
    modules = set()
    packages = set()
    for path, contents in files:
        module = path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        modules.add(module)
        if path.endswith("/__init__.py"):
            packages.add(module)
        for line, target in _imports(runtime_tree(contents, path), path):
            if target != module:
                imports.setdefault((module, target), f"{path}:{line}")
    if not modules:
        raise ValueError("src/: no Python modules to inspect")
    locations = {}
    for (source, target), location in imports.items():
        if target not in modules:
            continue
        locations.setdefault((source, target), location)
        # Importing a child from outside its package runs the parent
        # initializers first. The source's enclosing packages are already active.
        parent = target.rpartition(".")[0]
        while parent and parent != source and not source.startswith(parent + "."):
            if parent in packages:
                locations.setdefault((source, parent), location)
            parent = parent.rpartition(".")[0]
    graph = defaultdict(set)
    reverse = defaultdict(set)
    for source, target in locations:
        graph[source].add(target)
        reverse[target].add(source)
    edges = {}
    remaining = modules.copy()
    while remaining:
        start = next(iter(remaining))
        # Two modules share an SCC exactly when each can reach the other.
        component = reachable(graph, start) & reachable(reverse, start)
        remaining -= component
        if len(component) > 1:
            for source in component:
                for target in graph[source] & component:
                    edges[f"{source} -> {target}"] = locations[source, target]
    return edges


def read_allowlist(contents):
    entries = json.loads(contents)
    if not isinstance(entries, list) or not all(isinstance(edge, str) for edge in entries):
        raise ValueError("allowlist must be a JSON array of directed edges")
    if len(set(entries)) != len(entries):
        raise ValueError("duplicate allowlist entry")
    # Match the JSON string tokens in document order so even escaped names
    # and a compact or reformatted manifest retain exact source locations.
    tokens = re.finditer(r'"(?:\\.|[^"\\])*"', contents)
    lines = {}
    line = 1
    previous = 0
    for edge, token in zip(entries, tokens, strict=True):
        line += contents.count("\n", previous, token.start())
        lines[edge] = line
        previous = token.end()
    return lines


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, stdout=subprocess.PIPE, check=True).stdout


def base_edges(root, revision, path):
    commit = git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    if git(root, "ls-tree", commit, "--", path):
        return set(read_allowlist(git(root, "show", f"{commit}:{path}").decode("utf-8")))
    # Bootstrap uses only immutable Git objects from the base, even when both
    # product code and the first allowlist are changed in the working tree.
    archive = git(root, "archive", commit, "src")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return set(cycle_edges((member.name, tar.extractfile(member).read())
                               for member in tar if member.isfile() and member.name.endswith(".py")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--allowlist", type=Path)
    parser.add_argument("--base", help="trusted Git commit whose allowances may only shrink")
    parser.add_argument("--print-allowlist", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    path = args.allowlist or root / ALLOWLIST
    try:
        edges = cycle_edges(source_files(root))
        if args.print_allowlist:
            print(json.dumps(sorted(edges), indent=2))
            return 0
        contents = path.read_text(encoding="utf-8")
        allowance_lines = read_allowlist(contents)
        allowed = set(allowance_lines)
        actual = set(edges)
        errors = [f"{edges[edge]}: new cycle edge: {edge}" for edge in sorted(actual - allowed)]
        # An allowance may outlive its entire source module. Locate that
        # entry in the manifest itself so the diagnostic still opens a file.
        relative = path.resolve().relative_to(root).as_posix()
        for edge in sorted(allowed - actual):
            errors.append(f"{relative}:{allowance_lines[edge]}: stale cycle edge: {edge}")
        if args.base:
            for edge in sorted(allowed - base_edges(root, args.base, relative)):
                errors.append(f"{relative}:{allowance_lines[edge]}: new allowance: {edge}")
        if errors:
            print("\n".join(errors))
            return 1
        print(f"Import cycles: PASS ({len(actual)} existing directed edges)")
        return 0
    except (OSError, UnicodeError, SyntaxError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"Import cycles: cannot inspect input: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
