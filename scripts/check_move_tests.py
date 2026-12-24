#!/usr/bin/env python3
"""Select and run repository tests affected by moved Python bindings before push."""
import argparse
import ast
from collections import defaultdict
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def imports(node, path):
    if isinstance(node, ast.Import):
        for item in node.names:
            root = item.name.split(".")[0]
            yield item.asname or root, item.name if item.asname else root
    elif isinstance(node, ast.ImportFrom):
        package = node.module or ""
        if node.level:
            parent = Path(path).parts[:-node.level]
            package = ".".join((*parent, package)).rstrip(".")
        for item in node.names:
            yield item.asname or item.name, f"{package}.{item.name}"


def bindings(tree, path):
    for node in tree.body:
        yield from imports(node, path)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name, None
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    yield target.id, None


def module(path):
    return path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def affected(changes):
    """Old public names and dependencies whose lookup moved across import scopes."""
    symbols = set()
    formerly_local = set()
    now_bound = set()

    def definitions(tree):
        return {node.name for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    for path, (old, new) in changes.items():
        before, after = ast.parse(old, path), ast.parse(new, path)
        # Include nested handlers referenced by legacy source-based tests.
        symbols.update("def " + name for name in definitions(before) - definitions(after))
        previous, current = dict(bindings(before, path)), dict(bindings(after, path))
        for name, value in previous.items():
            if name not in current or current[name] != value:
                symbols.add(f"{module(path)}.{name}")
        # A local import sees a fixture patch at request time. A module-level
        # import can already have captured the unpatched callable at startup.
        top_level = set(before.body)
        formerly_local.update(target for node in ast.walk(before) if node not in top_level
                              for _, target in imports(node, path))
        now_bound.update(target for name, target in current.items()
                         if target and target != previous.get(name))
    return symbols, formerly_local & now_bound


def references(path, text, patches):
    tree = ast.parse(text, path)
    aliases = defaultdict(set)
    for node in ast.walk(tree):
        for name, target in imports(node, path):
            aliases[name].add(target)
            yield target

    def names(node):
        if isinstance(node, ast.Name):
            yield from aliases.get(node.id, ())
        elif isinstance(node, ast.Attribute):
            for prefix in names(node.value):
                yield f"{prefix}.{node.attr}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if isinstance(node.ctx, ast.Store):
                patches.update(names(node))
            yield from names(node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            # Includes uvicorn's 'tests.browser_fixture:app' and patch strings.
            yield from re.findall(r"\b(?:src|tests)(?:\.\w+)+", node.value)
            yield from re.findall(r"\bdef \w+", node.value)
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            method = getattr(func, "attr", None) or getattr(func, "id", None)
            target = node.args[0]
            if method in {"patch", "setattr", "delattr"} and isinstance(target, ast.Constant):
                patches.add(target.value)
            if len(node.args) < 2:
                continue
            attr = node.args[1]
            if method in {"getattr", "setattr", "delattr", "object"} and isinstance(attr, ast.Constant):
                for prefix in names(node.args[0]):
                    patches.add(f"{prefix}.{attr.value}")
                    yield f"{prefix}.{attr.value}"


def route_declarations(source):
    """Track route calls per file, including paths replaced by a variable."""
    routes = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                        and decorator.func.attr == "post"):
                    routes.add(ast.dump(decorator))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "add_api_route"):
            routes.add(ast.dump(node))
    return routes


def select(changes, tests, changed_tests=()):
    symbols, eager = affected(changes)
    selected = defaultdict(set)
    # This contract scans all production files without importing the handlers.
    if any(route_declarations(old) != route_declarations(new) for old, new in changes.values()):
        selected["tests/test_domain_workplaces_contract.py"].add("POST route declaration")
    consumers = defaultdict(set)
    for path, text in tests.items():
        if path in changed_tests:
            selected[path].add("changed")
        patches = set()
        for ref in references(path, text, patches):
            if ref.startswith("tests."):
                consumers[ref].add(path)
                consumers[ref.rpartition(".")[0]].add(path)
            # A string patch may name a child of a removed module alias.
            while ref:
                if ref in symbols:
                    selected[path].add(ref)
                ref = ref.rpartition(".")[0]
        for target in patches & eager:
            selected[path].add(target)
    # Follow shared support files and separately launched browser fixtures.
    queue = list(selected)
    while queue:
        path = queue.pop()
        # Do not expand from a test module into every suite reusing
        # unrelated helpers defined there.
        if Path(path).name.startswith("test_"):
            continue
        if Path(path).name == "conftest.py":
            users = {p for p in tests if Path(p).is_relative_to(Path(path).parent)}
        else:
            users = consumers[module(path)]
        for user in users:
            if user not in selected:
                queue.append(user)
            if user != path:
                selected[user].add(path)
    return dict(selected)


def run_tests(paths, overlap=None):
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "results.xml"
        plugin = ["-p", "scripts.pytest_overlap"] if overlap else []
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs",
                                 "-p", "scripts.pytest_move_proof", f"--junitxml={report}", *plugin, *paths])
        if result.returncode:
            return result.returncode
        try:
            root = ET.parse(report).getroot()
        except (OSError, ET.ParseError):
            print("Incomplete proof: missing or invalid pytest report.")
            return 1
        suite = root.find("testsuite")
        if root.tag != "testsuites" or len(root) != 1 or suite is None:
            print("Incomplete proof: invalid pytest suite.")
            return 1
        cases = suite.findall("testcase")
        xfailed = 0
        subtests = 0
        for case in cases:
            for subtest in case.findall("./properties/property[@name='metis_subtest']"):
                if subtest.get("value") != "passed":
                    return 1
                subtests += 1
            skips = case.findall("skipped")
            proof = case.findall("./properties/property[@name='metis_move_proof']")
            if case.find("failure") is not None or case.find("error") is not None:
                return 1
            if skips:
                if len(skips) != 1 or skips[0].get("type") != "pytest.xfail":
                    print("Incomplete proof: skipped test. Check PostgreSQL and Chromium.")
                    return 1
                xfailed += 1
            outcome = "strict_xfail" if skips else "passed"
            if len(proof) != 1 or proof[0].get("value") != f"{outcome}/{len(cases)}":
                print("Incomplete proof: missing or inconsistent pytest call evidence.")
                return 1
        counts = {"tests": len(cases) + subtests, "skipped": xfailed, "errors": 0, "failures": 0}
        if not cases or any(suite.get(key) != str(value) for key, value in counts.items()):
            print("Incomplete proof: missing or inconsistent test counts.")
            return 1
        if overlap:
            try:
                with report.open("rb") as source, overlap.open("xb") as target:
                    shutil.copyfileobj(source, target)
            except OSError:
                print("Incomplete overlap measurement.")
        print(f"Move proof: {len(cases) - xfailed} passed, {xfailed} strict xfailed, {subtests} subtests passed.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--overlap", type=Path, help="copy temporary JUnit for local comparison")
    parser.add_argument("--list", action="store_true", help="preview only, no test proof")
    args = parser.parse_args()

    def git(*parts):
        return subprocess.check_output(["git", *parts], text=True).strip()

    head = git("rev-parse", "HEAD")
    base = git("merge-base", args.base, head)
    print(f"Checking {head} against {base}", flush=True)
    if git("rev-parse", "--show-prefix"):
        parser.error("Run from the repository root.")
    if git("status", "--porcelain", "--", "src", "tests"):
        parser.error("Commit src and tests first so the tested tree matches the push.")
    changed = git("diff", "--no-renames", "--name-only", base, "HEAD", "--", "src", "tests").splitlines()
    old_paths = set(git("ls-tree", "-r", "--name-only", base, "src").splitlines())
    changes = {p: (subprocess.check_output(["git", "show", f"{base}:{p}"]) if p in old_paths else "",
                   Path(p).read_bytes() if Path(p).exists() else "")
               for p in changed if p.startswith("src/") and p.endswith(".py")}
    tests = {p: Path(p).read_bytes() for p in git("ls-files", "tests/*.py").splitlines()}
    selected = select(changes, tests, changed)
    paths = []
    for path, reasons in sorted(selected.items()):
        print(path, "<-", ", ".join(sorted(reasons)), flush=True)
        if Path(path).name.startswith("test_"):
            paths.append(path)
    print(f"{len(paths)} test files selected", flush=True)
    if args.list:
        return 0
    if not paths:
        if selected or any(affected(changes)):
            parser.error("No consumers found for changed bindings. Add focused regression tests.")
        return 0
    result = run_tests(paths, args.overlap)
    if git("rev-parse", "HEAD") != head or git("status", "--porcelain", "--", "src", "tests"):
        parser.error("HEAD, src or tests changed during verification. Run again.")
    return result


if __name__ == "__main__":
    sys.exit(main())
