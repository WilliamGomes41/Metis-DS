"""Measure src without importing it. Compare each module to the exact PR base."""
from __future__ import annotations

import argparse
import ast
from collections import ChainMap, Counter, defaultdict
from dataclasses import dataclass
import io
from pathlib import Path
import subprocess
import tarfile

from check_architecture_boundaries import _absolute, _imports
from check_import_cycles import git, source_files

ROOT = Path(__file__).resolve().parents[1]
LIMITS = {"lines": 1000, "functions": 35, "domains": 4}
COMPOSITION = {"src.operations_console_app", "src.service_app", "src.console_asgi"}
ALLOWED = {
    "domain": {"domain"},
    "storage": {"domain", "storage"},
    "presentation": {"domain", "presentation"},
    "composition": {"domain", "storage", "presentation", "composition"},
}


def layer(name):
    if name in COMPOSITION:
        return "composition"
    package = name.split(".")[0]
    if package in {"psycopg", "psycopg2", "sqlite3", "sqlalchemy", "asyncpg"}:
        return "storage"
    if package in {"fastapi", "starlette", "flask", "jinja2", "django"}:
        return "presentation"
    if package == "src":
        tokens = set(name.replace(".", "_").split("_"))
        if tokens & {"postgres", "store", "repository", "storage"}:
            return "storage"
        if tokens & {"ui", "routes", "presentation", "app", "page", "api"}:
            return "presentation"
    return "domain"


def domain(path):
    parts = path.split("/")
    return parts[1] if len(parts) > 2 else "root"


@dataclass
class Measurement:
    layer: str
    sizes: dict[str, int]
    domains: list[str]
    # A line is a locator, not an exemption. Keep repeated violations.
    violations: dict[str, list[int]]


def scopes(tree, path, modules, violations):
    """Track named scopes and imported modules without executing product code."""
    names = {}
    package = path.removesuffix(".py").replace("/", ".").rsplit(".", 1)[0]
    accesses = []

    def private(name):
        return name.startswith("_") and not name.startswith("__")

    def record(target, member, scope, line):
        if target in modules and modules[target] != path:
            violations[f"private {target}.{member} in {scope}"].append(line)

    def visit(node, scope, aliases):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = f"{scope}.{node.name}"
            aliases = aliases.new_child()
        elif isinstance(node, ast.Lambda):
            aliases = aliases.new_child()
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)):
            names[node.lineno] = scope
        if isinstance(node, ast.ImportFrom):
            target = _absolute(node.module or "", node.level, package)
            for item in node.names:
                if private(item.name):
                    record(target, item.name, scope, item.lineno)
                aliases[item.asname or item.name] = f"{target}.{item.name}"
        elif isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".")[0]
                aliases[item.asname or root] = item.name if item.asname else root
        elif isinstance(node, ast.arg):
            aliases[node.arg] = None
        elif isinstance(node, ast.Attribute) and private(node.attr):
            accesses.append((node, scope, aliases))
        for child in ast.iter_child_nodes(node):
            visit(child, scope, aliases)

    visit(tree, "module", ChainMap())
    # Imports at the end of the module can bind names used by earlier functions.
    for node, scope, aliases in accesses:
        owner = node.value
        suffix = []
        while isinstance(owner, ast.Attribute):
            suffix.append(owner.attr)
            owner = owner.value
        if isinstance(owner, ast.Name) and (target := aliases.get(owner.id)):
            record(".".join([target, *reversed(suffix)]), node.attr, scope, node.lineno)
    return names


def measure(path, text, modules):
    tree = ast.parse(text, filename=path)
    role = layer(module_name(path))
    functions = sorted(n.lineno for n in ast.walk(tree)
                       if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    violations = defaultdict(list)
    owners = scopes(tree, path, modules, violations)
    targets = {}
    seen = set()
    for line, name in _imports(tree, path):
        # The shared reader also yields imported symbols. Resolve those to
        # their actual module, including from-package and relative imports.
        if name.startswith("src."):
            if name not in modules:
                continue
            area = domain(modules[name])
            if area != domain(path):
                targets[area] = min(line, targets.get(area, line))
        else:
            name = name.split(".")[0]
        if (line, name) in seen:
            continue
        seen.add((line, name))
        target = layer(name)
        if target not in ALLOWED[role]:
            violations[f"{role}->{target} {name} in {owners[line]}"].append(line)

    # Direct execute calls with literal statements also reveal injected DB access.
    for node in ast.walk(tree):
        if (role != "storage" and isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"execute", "executemany", "executescript"}
                and node.args and isinstance(node.args[0], (ast.Constant, ast.JoinedStr))):
            violations[f"{role}->SQL {node.func.attr} in {owners[node.lineno]}"].append(node.lineno)

    sizes = dict(lines=len(text.splitlines()), functions=len(functions), domains=len(targets))
    for key, value in sizes.items():
        limit = LIMITS[key]
        if value > limit:
            if key == "lines":
                violations[key] = [value]
            elif key == "functions":
                violations[key] = [functions[-1]]
            else:
                violations[key] = [max(targets.values())]
    return Measurement(role, sizes, sorted(targets), dict(violations))


def module_name(path):
    return path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def scan(files):
    sources = dict(files)
    if not sources:
        raise ValueError("no Python sources under src")
    modules = {module_name(path): path for path in sources}
    return {path: measure(path, sources[path], modules) for path in sorted(sources)}


def baseline(root, revision):
    sha = git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    with tarfile.open(fileobj=io.BytesIO(git(root, "archive", sha, "src"))) as archive:
        return scan((entry.name, archive.extractfile(entry).read())
                    for entry in archive if entry.isfile() and entry.name.endswith(".py"))


def compare(current, base, listing):
    errors = 0
    private = Counter()
    for path, item in current.items():
        old = base.get(path)
        if listing:
            print(path, item.layer, *(f"{k}={v}" for k, v in item.sizes.items()),
                  ",".join(item.domains))
        for rule, lines in sorted(item.violations.items()):
            if rule in LIMITS:
                value = item.sizes[rule]
                allowed = max(LIMITS[rule], old.sizes[rule] if old else 0)
                action = "split by responsibility"
            else:
                value = len(lines)
                allowed = len(old.violations.get(rule, [])) if old else 0
                action = "move adapter work out and pass the dependency explicitly"
                if rule.startswith("private "):
                    private[domain(path)] += value
                    action = "use the owning module's public interface"
            if value > allowed:
                errors += 1
                location = lines[0] if rule in LIMITS else sorted(lines)[allowed]
                print(f"NEW {path}:{location} {rule}={value} allowed={allowed} - {action}")
            elif listing:
                print(f"BASE {path}:{','.join(map(str, sorted(lines)))} {rule}={value}")
    if listing:
        for area in sorted({domain(path) for path in current}):
            print(f"Private references from {area}: {private[area]}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--base", required=True)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    try:
        base = baseline(args.root, args.base)
        current = scan(source_files(args.root))
        errors = compare(current, base, args.list)
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        print(f"Module boundaries unavailable: {exc}")
        return 2
    print(f"Module boundaries: {len(current)} modules, {errors} new violations")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
