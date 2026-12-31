#!/usr/bin/env python3
"""Select and run repository tests affected by Python contracts, browser routes and assets before push."""
import argparse
import ast
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import signal
import time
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


def signatures(tree):
    """Compare call contracts, including methods, without comparing function bodies."""
    result = {}
    for entry in tree.body:
        methods = isinstance(entry, ast.ClassDef)
        for node in entry.body if methods else [entry]:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = f"{entry.name}.{node.name}" if methods else node.name
                result[key] = (type(node), ast.dump(node.args), ast.dump(node.returns) if node.returns else None)
    return result


def changed_routes(old, new):
    """Literal browser routes. Compare handler bodies too, not only decorators."""
    def routes(source):
        result = defaultdict(list)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr in {"get", "post", "put", "patch", "delete", "api_route", "route"}):
                    continue
                route = dec.args[0] if dec.args else next((k.value for k in dec.keywords if k.arg == "path"), None)
                if isinstance(route, ast.Constant) and isinstance(route.value, str) and route.value.startswith("/"):
                    result[route.value].append(ast.dump(node))
        return result

    before, after = routes(old), routes(new)
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


def python_literals(tree):
    """Keep f-strings together so their trailing fragments cannot become paths."""
    fragments = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            fragments.update(node.values)
            yield "".join(part.value if isinstance(part, ast.Constant) else "${expr}"
                          for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in fragments:
            yield node.value


def route_paths(literals):
    """Extract whole URL paths, excluding query strings and fragments."""
    for literal in literals:
        match = re.fullmatch(r"(?:https?://[^/?#\s]+|\$\{\w+\})?(/[^?#\s]*)(?:[?#].*)?", literal)
        if match:
            yield match[1]


def route_pattern(route):
    return re.compile("/".join(r"[^/]+" if re.fullmatch(r"\{[^{}]+\}", part) else re.escape(part)
                               for part in route.split("/")))


def browser_links(changes, changed, tests, browser, required):
    """Map URL and asset literals to Python tests, including shared Node helpers."""
    reasons = defaultdict(set)
    scripts = defaultdict(set)
    targets = {p for p in changed if p.startswith("tests/") and p.endswith((".cjs", ".js", ".mjs"))}
    for p in browser.keys() | targets:
        scripts[Path(p).name].add(p)
    watchers = defaultdict(set)
    assets = defaultdict(set)
    for p in changed:
        if p.startswith(("src/", "assets/")) and p.endswith((".js", ".css", ".mjs", ".cjs")):
            assets[Path(p).name].add(p)
    routes = {route for pair in changes.values() for route in changed_routes(*pair)}
    if required is not None:
        required.update(f"route {route}" for route in routes if "{" not in route)
        required.update(targets & browser.keys())
        required.update(p for p in changed if p in tests and p.endswith("_fixture.py"))
    # Asset registry tests exercise versioning even when only a file's contents change.
    registry = "src/vorming/human_annotation_scripts.py"
    if registry in changed or any(p.startswith("src/vorming/") and p.endswith((".js", ".mjs"))
                                  for p in changed):
        reasons["tests/test_annotation_script_cache.py"].add("annotation script cache")
    if not (targets or routes or assets or reasons):
        return {}
    for path in targets:
        reasons[path].add(path)
    patterns = {route: route_pattern(route) for route in routes}
    for path, text in (*tests.items(), *browser.items()):
        if isinstance(text, bytes):
            text = text.decode()
        if not routes and not any(ext in text for ext in (".js", ".cjs", ".mjs", ".css")):
            continue
        if path in tests:
            literals = list(python_literals(ast.parse(text, path)))
            text = "\n".join(literals)
        elif routes:
            literals = (m[2] for m in re.finditer(r"""(['"`])([^'"`\r\n]*)\1""", text))
        for name in re.findall(r"[\w.-]+\.(?:cjs|mjs|js|css)\b", text):
            for script in scripts.get(name, ()):
                watchers[script].add(path)
            if name in assets:
                reasons[path].update(assets[name])
        if routes:
            paths = set(route_paths(literals))
            for route, pattern in patterns.items():
                if any(pattern.fullmatch(candidate) for candidate in paths):
                    reasons[path].add(f"route {route}")
    queue = list(reasons)
    while queue:
        path = queue.pop()
        for parent in watchers[path]:
            extra = reasons[path] - reasons[parent]
            if extra:
                reasons[parent].update(extra)
                queue.append(parent)
    return {p: r for p, r in reasons.items() if p.endswith(".py")}


def affected(changes, contracts=None):
    """Old public names and dependencies whose lookup moved across import scopes."""
    symbols = set()
    formerly_local = set()
    now_bound = set()

    def definitions(tree):
        return {node.name for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    for path, (old, new) in changes.items():
        before, after = ast.parse(old, path), ast.parse(new, path)
        prior, current_signatures = signatures(before), signatures(after)
        for key in prior:
            if contracts is not None and key in current_signatures and current_signatures[key] != prior[key]:
                contracts.add(f"{module(path)}.{key}")
            if current_signatures.get(key) != prior[key]:
                symbols.add(f"{module(path)}.{key}")
                if key.endswith(".__init__"):
                    symbols.add(f"{module(path)}.{key[:-9]}")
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


class InstanceBindings(ast.NodeVisitor):
    """Associate each receiver use with its constructor in the same scope."""

    def __init__(self):
        self.current = {}
        self.receivers = {}

    def visit_scope(self, node):
        outer, self.current = self.current, {}
        self.generic_visit(node)
        self.current = outer

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = visit_scope
    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_scope

    def visit_If(self, node):
        self.visit(node.test)
        before = self.current.copy()
        for statement in node.body:
            self.visit(statement)
        yes, self.current = self.current, before
        for statement in node.orelse:
            self.visit(statement)
        # Keep only bindings known on both paths.
        self.current = {k: v for k, v in yes.items() if self.current.get(k) is v}

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            if node.id in self.current:
                self.receivers[node] = self.current[node.id]
        else:
            self.current.pop(node.id, None)

    def visit_Assign(self, node):
        self.visit(node.value)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            self.visit(target)
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Call):
                self.current[target.id] = node.value.func

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit_Assign(node)


def resolver(tree, path, methods=()):
    aliases = defaultdict(set)
    for node in ast.walk(tree):
        for name, target in imports(node, path):
            aliases[name].add(target)

    instances = InstanceBindings()
    if methods and any(isinstance(n, ast.Attribute) and n.attr in methods for n in ast.walk(tree)):
        instances.visit(tree)

    def names(node):
        if node in instances.receivers:
            yield from names(instances.receivers[node])
        elif isinstance(node, ast.Name):
            yield from aliases.get(node.id, ())
        elif isinstance(node, ast.Call):
            yield from names(node.func)
        elif isinstance(node, ast.Attribute):
            for prefix in names(node.value):
                yield f"{prefix}.{node.attr}"

    return aliases, names


def callers(production, contracts, *, changes=None, unchanged=None):
    """Propagate a changed contract through statically resolvable Python calls."""
    impacted = defaultdict(set)
    if not contracts:
        return impacted
    methods = {ref.rsplit(".", 1)[-1] for ref in contracts}
    direct = defaultdict(set)
    for contract in contracts:
        direct[contract.removesuffix(".__init__")].add(contract)
    for ref, reasons in direct.items():
        impacted[ref].update(reasons)
    for path, text in production.items():
        prior_calls = None
        if changes and path in changes:
            prior_calls = {ast.dump(n) for n in ast.walk(ast.parse(changes[path][0], path))
                           if isinstance(n, ast.Call)}
        tree = ast.parse(text, path)
        aliases, names = resolver(tree, path, methods)
        for name, target in bindings(tree, path):
            if target is None:
                aliases[name].add(f"{module(path)}.{name}")
        for fn in tree.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for call in ast.walk(fn):
                    if isinstance(call, ast.Call):
                        for ref in names(call.func):
                            if ref in direct:
                                adapter = f"{module(path)}.{fn.name}"
                                impacted[adapter].update(direct[ref])
                                # Compare calls rather than files: an unrelated edit does
                                # not make an old invocation compatible with a new API.
                                if unchanged is not None and (prior_calls is None or ast.dump(call) in prior_calls):
                                    unchanged.add(adapter)
    return impacted


def references(path, text, patches, methods=(), *, local_helpers=False):
    tree = ast.parse(text, path)
    aliases, names = resolver(tree, path, methods)
    for targets in aliases.values():
        yield from targets
    for node in ast.walk(tree):
        if local_helpers and isinstance(node, ast.Import):
            # An unaliased dotted import binds only its root in resolver().
            for item in node.names:
                if item.name.startswith("tests.") and not item.asname:
                    yield item.name
        elif isinstance(node, ast.Attribute):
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


def only_sibling_imports(path, source, refs):
    """Distinguish ordinary calls and named callbacks from access to the defining module."""
    tree = ast.parse(source, path)
    aliases = {name: ref for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
               for name, ref in imports(node, path) if ref in refs}
    if set(aliases.values()) != refs:
        return False
    # Passing a function to inspect.getmodule (also by keyword), looking up
    # its __module__ or saving it under another name can expose all helpers.
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            calls.add(node.func)
        if isinstance(node, ast.keyword) and node.arg:
            calls.add(node.value)
        if isinstance(node, ast.alias) and node.name == "getmodule":
            return False
        if isinstance(node, ast.Attribute) and node.attr == "getmodule":
            return False
    return all(node in calls for node in ast.walk(tree)
               if isinstance(node, ast.Name) and node.id in aliases)


def independent_siblings(path, source, contract):
    """Only plain functions beside a single, function-local contract import can be excluded."""
    tree = ast.parse(source, path)
    functions = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.decorator_list and node.name not in functions:
            functions[node.name] = node
        elif not (isinstance(node, (ast.Import, ast.ImportFrom)) or
                  isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
            return set()
    uses = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
            for _, ref in imports(node, path) if ref == contract]
    if len(uses) != 1:
        return set()
    name = next((key for key, fn in functions.items() if uses[0] in fn.body), None)
    if not name or name.startswith(("pytest_", "__")) or "__getattr__" in functions:
        return set()
    # Forwarding, re-exports or dynamic lookup can connect otherwise unrelated siblings.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in {
            name, "globals", "locals", "vars", "eval", "exec", "__import__", "__name__", "import_module",
        }:
            return set()
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and name in node.value:
            return set()
        if isinstance(node, ast.Attribute) and node.attr in {
            name, "__globals__", "__dict__", "__module__", "import_module", "getmodule", "modules",
        }:
            return set()
        if isinstance(node, ast.alias) and node.name in {name, "*", "import_module", "getmodule"}:
            return set()
    return {f"{module(path)}.{other}" for other in functions if other != name}


def select(changes, tests, changed_tests=(), *, browser=None, production=None, required=None,
           local_helpers=False):
    contracts = set()
    symbols, eager = affected(changes, contracts)
    methods = {ref.rsplit(".", 1)[-1] for ref in contracts}
    unchanged = set()
    indirect = callers(production or {}, contracts, changes=changes, unchanged=unchanged)
    if required is not None:
        required.update(contracts)
    selected = defaultdict(set)
    if browser is not None:
        selected.update(browser_links(changes, changed_tests, tests, browser, required))
    # This contract scans all production files without importing the handlers.
    if any(route_declarations(old) != route_declarations(new) for old, new in changes.values()):
        selected["tests/test_domain_workplaces_contract.py"].add("POST route declaration")
    consumers = defaultdict(lambda: defaultdict(set))
    signature_hits = defaultdict(list)
    for path, text in tests.items():
        if path in changed_tests:
            selected[path].add("changed")
        patches = set()
        for ref in references(path, text, patches, methods, local_helpers=local_helpers and bool(contracts)):
            if ref.startswith("tests."):
                consumers[ref][path].add(ref)
                consumers[ref.rpartition(".")[0]][path].add(ref)
            # A string patch may name a child of a removed module alias.
            while ref:
                if ref in symbols:
                    selected[path].add(ref)
                if ref in indirect:
                    signature_hits[path].append(ref)
                    selected[path].update(indirect[ref])
                    if local_helpers and ref in unchanged:
                        selected[path].add("unchanged adapter " + ref)
                ref = ref.rpartition(".")[0]
        for target in patches & eager:
            selected[path].add(target)
    # Follow shared support files and separately launched browser fixtures.
    queue = list(selected)
    visited = set()
    while queue:
        path = queue.pop()
        hits = signature_hits[path]
        # A later dependency on the file also requires a full pass, in either visit order.
        isolated = local_helpers and len(hits) == 1 and hits[0] in contracts and selected[path] == {hits[0]}
        if (path, isolated) in visited:
            continue
        visited.add((path, isolated))
        # Do not expand from a test module into every suite reusing
        # unrelated helpers defined there.
        if Path(path).name.startswith("test_"):
            continue
        if Path(path).name == "conftest.py":
            users = {p for p in tests if Path(p).is_relative_to(Path(path).parent)}
        else:
            users = consumers[module(path)]
            if isolated:
                siblings = independent_siblings(path, tests[path], hits[0])
                if siblings:
                    users = {user for user, refs in users.items()
                             if not refs <= siblings or not only_sibling_imports(user, tests[user], refs)}
        for user in users:
            if user != path and path not in selected[user]:
                selected[user].add(path)
                queue.append(user)
    return dict(selected)


def missing_evidence(selected, paths, tests, required):
    """Only count signals reachable from a runnable test, including fixture chains."""
    seen = set()
    queue = list(paths)
    while queue:
        path = queue.pop()
        if path not in seen:
            seen.add(path)
            queue.extend(selected.get(path, ()))
    return (set(paths) - tests.keys()) | (required - seen)


def route_nodes(path, source, reasons):
    """Narrow only file-local route hits. Shared code keeps the entire file."""
    if not reasons or any(not r.startswith("route ") for r in reasons):
        return [path]
    patterns = [route_pattern(r[6:]) for r in reasons]
    tree = ast.parse(source, path)
    names = []
    for node in tree.body:
        if not any(pattern.fullmatch(url) for url in route_paths(python_literals(node))
                   for pattern in patterns):
            continue
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith("test_"):
            return [path]
        names.append(node.name)
    # A browser script may supply a route without a literal in the Python test.
    if not names or len(set(names)) != len(names):
        return [path]
    if any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(tree)):
        return [path]
    return [f"{path}::{name}" for name in names]


class BrowserCase(ast.NodeTransformer):
    """Specialize literal fixture/script guards without executing test code."""

    def __init__(self, fixture, script):
        self.values = {"fixture": fixture, "script": script}

    def visit_If(self, node):
        match node.test:
            case ast.Compare(left=ast.Name(id=name), ops=[ast.Eq()], comparators=[ast.Constant(value=value)]) if name in self.values:
                branch = node.body if self.values[name] == value else node.orelse
                if isinstance(node, ast.IfExp):
                    return self.visit(branch)
                return self.generic_visit(ast.Module(body=branch, type_ignores=[])).body
        return self.generic_visit(node)

    visit_IfExp = visit_If


def browser_case(source, fixture, script):
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if len(functions) != 1 or any(isinstance(n, (ast.ClassDef, ast.AsyncFunctionDef)) for n in tree.body):
        return None
    fn = functions[0]
    if any(isinstance(n, ast.Name) and n.id in {"script", "fixture"} and
           not isinstance(n.ctx, ast.Load) for n in ast.walk(fn)):
        return None
    BrowserCase(fixture, script).visit(tree)
    # A nested helper without decorators, defaults or annotations has no
    # effects until called. Retain every helper referenced by this case.
    used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    for parent in ast.walk(fn):
        if isinstance(parent, ast.Try):
            parent.body = [n for n in parent.body if not (
                isinstance(n, ast.FunctionDef) and n.name not in used and
                not n.decorator_list and not n.returns and not n.args.defaults and
                not n.args.kwonlyargs and not n.args.vararg and not n.args.kwarg and
                not any(a.annotation for a in n.args.args + n.args.posonlyargs))]
    return tree


def browser_nodes(path, old, source, reasons, browser, changed, changes):
    """Only specialize the repository's literal fixture/Chromium matrix."""
    if not old or any(r != "changed" and not r.startswith(("route ", "tests/")) for r in reasons):
        return [path]
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if len(functions) != 1 or not functions[0].name.startswith("test_"):
        return [path]
    fn = functions[0]
    marks = [d for d in fn.decorator_list if isinstance(d, ast.Call)
             and ast.unparse(d.func) == "pytest.mark.parametrize"]
    if len(marks) != 1 or marks[0].keywords or len(marks[0].args) != 2:
        return [path]
    try:
        labels, rows = map(ast.literal_eval, marks[0].args)
    except (ValueError, SyntaxError):
        return [path]
    if labels != "fixture,script" or not isinstance(rows, list) or not all(
            isinstance(row, tuple) and len(row) == 2 and
            all(isinstance(s, str) and re.fullmatch(r"[\w.]+", s) for s in row) for row in rows):
        return [path]
    if len(set(rows)) != len(rows):
        return [path]
    fixtures = {module(p): p for p in reasons & set(changed)
                if re.fullmatch(r"tests/browser_\w+_fixture\.py", p)}
    if fixtures:
        fn.decorator_list.remove(marks[0])
        body = ast.unparse(tree)
        launches = [n for n in ast.walk(fn) if isinstance(n, ast.BinOp)
                    and ast.unparse(n) == "fixture + ':app'"]
        if (old != source or len(launches) != 1
                or any(ast.unparse(d) != "pytest.mark.browser(requires='executable')" for d in fn.decorator_list)
                or any(name.split(".")[-1] in body for name in fixtures)):
            return [path]
    matched = set()
    probes = {}
    modified = set()
    for fixture, script in rows:
        before = browser_case(old, fixture, script)
        after = browser_case(source, fixture, script)
        if before is None or after is None:
            return [path]
        node = f"{path}::{fn.name}[{fixture}-{script}]"
        if fixture in fixtures:
            matched.add(fixtures[fixture])
            modified.add(node)
        if ast.dump(before) != ast.dump(after):
            modified.add(node)
        # Keep calls to subsidiary scripts in their guarded case. Literal
        # screenshot counts are metadata, not launches of the other cases.
        for item in ast.walk(after):
            if isinstance(item, ast.FunctionDef) and item.name == fn.name:
                item.decorator_list = [d for d in item.decorator_list if ast.dump(d) != ast.dump(marks[0])]
            if (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                    and item.func.attr == "get" and isinstance(item.func.value, ast.Dict)
                    and item.args and isinstance(item.args[0], ast.Name) and item.args[0].id == "script"):
                counts = item.func.value
                if (all(isinstance(v, ast.Constant) and type(v.value) is int for v in counts.values)
                        and all(isinstance(k, ast.Constant) for k in counts.keys)):
                    counts.keys, counts.values = [], []
        probes[node + ".py"] = ast.unparse(after) + "\n" + repr(script)
    links = browser_links(changes, changed, probes, browser, None)
    if not reasons - {"changed"} - matched <= set().union(*(links.get(k, set()) for k in probes)):
        return [path]
    return [k[:-3] for k in probes if k in links or k[:-3] in modified] or [path]


CONSOLE_STARTUP = {
    "src/console_asgi.py", "src/console_auth_config.py", "tests/production_support.py",
    "tests/test_console_auth_startup.py", "tests/test_console_auth_composition.py",
}


def local_selection(paths, tests, selected, browser, *, previous=None, changed=(), changes=None):
    scripts = {Path(p).name.encode() for p in browser}
    nodes = []
    for path in paths:
        # Keep launchers intact, including indirect browser dependencies.
        if scripts.intersection(re.findall(rb"[\w.-]+\.(?:cjs|js|mjs)\b", tests[path])):
            old = previous(path) if previous and path.startswith("tests/test_browser_") else None
            nodes.extend(browser_nodes(path, old, tests[path], selected[path], browser, changed, changes or {}))
        else:
            nodes.extend(route_nodes(path, tests[path], selected[path]))
    # Startup crosses a process boundary and an asynchronously initialized
    # editor. Neither consumer is visible from a change to startup tests alone.
    if CONSOLE_STARTUP.intersection(changed):
        return include_mapped(nodes, [
            "tests/test_bounded_processing_lifecycle.py::test_initial_process_interruption_leaves_durable_recoverable_reservation",
            "tests/test_browser_knowledge_context.py::test_desktop_mobile_review_context_exact_revision_and_separate_paths"
            "[tests.browser_annotation_document_check_fixture-browser_annotation_document_check.cjs]",
        ])
    return nodes


def fixture_bodies(tree, *, legacy=False):
    """Normalize legacy browser skips in the tree and return comparable fixture definitions."""
    fixtures = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(ast.unparse(d).split("(")[0].split(".")[-1] == "fixture" for d in node.decorator_list):
            continue
        if legacy:
            # Only recognize leading capability checks, never arbitrary skip conditions.
            module = "os.environ.get('METIS_PLAYWRIGHT_MODULE')"
            executable = "os.environ.get('METIS_BROWSER_EXECUTABLE')"
            alias = ast.unparse(node.body[0]) == f"module = {module}"
            index = int(alias or isinstance(node.body[0], (ast.Import, ast.ImportFrom)))
            conditions = {f"not {module}", f"not ({executable} or {module})"}
            if index < len(node.body) and isinstance(node.body[index], ast.If):
                check = node.body[index]
                if (not check.orelse and len(check.body) == 1
                        and re.fullmatch(r"pytest\.skip\('[^']+'\)", ast.unparse(check.body[0]))
                        and ast.unparse(check.test) in ({"not module"} if alias else conditions)):
                    del node.body[index]
                    if alias:
                        node.body[0] = ast.parse("module = os.environ['METIS_PLAYWRIGHT_MODULE']").body[0]
        fixtures.append(ast.dump(node))
    return fixtures


def browser_scope(changed, tests, previous):
    """Only specialize an added setup hook that returns before touching ordinary tests."""
    if any(p != "tests/conftest.py" and not re.fullmatch(r"tests/test_\w+\.py", p)
           for p in changed):
        return False
    shared = "tests/conftest.py"
    if shared not in changed or not set(changed) <= tests.keys():
        return False

    if any(fixture_bodies(ast.parse(previous(p) or ""), legacy=True) != fixture_bodies(ast.parse(tests[p]))
           for p in changed if p != shared):
        return False
    old = ast.parse(previous(shared) or "").body
    new = ast.parse(tests[shared]).body
    additions = [n for n in new if isinstance(n, ast.FunctionDef)
                 and n.name in {"_browser_available", "pytest_runtest_setup"}]
    if [ast.dump(n) for n in old] != [ast.dump(n) for n in new if n not in additions]:
        return False
    if [n.name for n in additions] not in (["pytest_runtest_setup"],
                                          ["_browser_available", "pytest_runtest_setup"]):
        return False
    if any(n.returns or n.args.defaults or n.args.kwonlyargs for n in additions):
        return False
    if len(additions) == 2 and (additions[0].decorator_list or ast.unparse(additions[0].args) != "requires"):
        return False
    hook = additions[-1]
    guard = ast.parse('marker = item.get_closest_marker("browser")\nif marker is None: return')
    return (ast.unparse(hook.args) == "item"
            and [ast.unparse(d) for d in hook.decorator_list] == ["pytest.hookimpl(tryfirst=True)"]
            and [ast.dump(n) for n in hook.body[:2]] == [ast.dump(n) for n in guard.body])


def browser_code(source, *, legacy):
    """Ignore marker migration only. Keep assertions, helpers, parameters and other decorators."""
    tree = ast.parse(source)
    fixture_bodies(tree, legacy=legacy)

    def marker(expr):
        if not legacy:
            return isinstance(expr, (ast.Call, ast.Attribute)) and ast.unparse(expr).split("(")[0] == "pytest.mark.browser"
        return (isinstance(expr, ast.Call) and ast.unparse(expr.func) == "pytest.mark.skipif"
                and len(expr.args) == 1 and ast.unparse(expr.args[0]) in {
                    "not BROWSER_ENV", "not os.environ.get('METIS_BROWSER_EXECUTABLE')",
                    "not os.environ.get('METIS_PLAYWRIGHT_MODULE')"})

    code = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            if ast.unparse(node.targets[0]) == "pytestmark" and marker(node.value):
                continue
            if legacy and ast.unparse(node) == "BROWSER_ENV = os.environ.get('METIS_BROWSER_EXECUTABLE')":
                continue
        if isinstance(node, ast.ImportFrom) and legacy:
            node.names = [n for n in node.names if n.name != "pytestmark" or n.asname]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.decorator_list = [d for d in node.decorator_list if not marker(d)]
        code.append(node)
    # Ignore redundant imports only when no remaining behavior uses the binding.
    used = {ref.id for node in code for ref in ast.walk(node) if isinstance(ref, ast.Name)}
    ignored = {"import " + name for name in {"pytest", "os"} - used}
    return [ast.dump(node) for node in code
            if not isinstance(node, ast.Import) or ast.unparse(node) not in ignored]


def changed_browser_modules(paths, tests, previous):
    return {path for path in paths
            if browser_code(previous(path) or "", legacy=True) != browser_code(tests[path], legacy=False)}


def browser_sample(paths, rows, required=()):
    """Run changed modules in full and sample only requirements they do not cover."""
    nodes, seen = [], set()
    requirements = {kind for node, kind in rows if kind and node.split("::")[0] in required}
    for node, requirement in rows:
        if node in seen or requirement not in (None, "module", "both", "either", "executable"):
            raise ValueError("Invalid browser collection")
        seen.add(node)
        if requirement is None or requirement not in requirements or node.split("::")[0] in required:
            nodes.append(node)
        if requirement is not None:
            requirements.add(requirement)
    if not requirements or {node.split("::")[0] for node in seen} != set(paths):
        raise ValueError("Incomplete browser collection")
    return nodes


def collect_browser_sample(paths, required=()):
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "collection.json"
        subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-qq",
                        "-p", "scripts.check_move_tests", "--metis-browser-plan", str(report),
                        *paths], check=True, stdout=subprocess.DEVNULL)
        return browser_sample(paths, json.loads(report.read_text()), required)


def changed_cases(path, before, after, helpers=(), required=()):
    """Run changed functions with every parameter. Ambiguous changes keep the file."""
    if not before:
        return [path]

    def support_names(node):
        aliases = {alias for alias, ref in imports(node, path)
                   if ref in helpers or ref.rpartition(".")[0] in helpers}
        if isinstance(node, ast.Import):
            # An unaliased dotted import binds the package root.
            aliases.update(part.name.split(".")[0] for part in node.names
                           if not part.asname and part.name in helpers)
        return aliases

    def split(source):
        functions, other, shared = {}, [], set()
        for item in ast.parse(source, path).body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name not in functions:
                functions[item.name] = item
            elif isinstance(item, (ast.Import, ast.ImportFrom)):
                shared.update(support_names(item))
                if not (isinstance(item, ast.ImportFrom) and item.module in helpers and not item.level):
                    other.append(ast.dump(item))
            else:
                other.append(ast.dump(item))
        return functions, other, shared

    old, prior, old_shared = split(before)
    new, current, shared = split(after)
    if prior != current or old.keys() - new.keys() or old_shared - shared or "*" in shared:
        return [path]
    changed = {name for name in new if name not in old or ast.dump(new[name]) != ast.dump(old[name])}
    # A top-level helper import alone is not proof: exercise its callers.
    names = shared | {ref.rsplit(".", 1)[-1] for ref in required}
    tree = ast.parse(after, path)
    names.update(alias for alias, ref in bindings(tree, path) if ref in required)

    def consumes(body):
        return any((isinstance(n, ast.Name) and n.id in names)
                   or (isinstance(n, ast.arg) and n.arg in names)
                   or (isinstance(n, (ast.Import, ast.ImportFrom)) and support_names(n))
                   or (isinstance(n, ast.Attribute) and n.attr in names)
                   or (isinstance(n, ast.Constant) and isinstance(n.value, str)
                       and (n.value in names or any(module_ref in n.value for module_ref in helpers)))
                   for n in ast.walk(body))

    dependencies = set()
    for item in tree.body:
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if consumes(item):
                dependencies.add(item.name)
        elif consumes(item) or (isinstance(item, ast.ClassDef) and (
            item.name.startswith("Test") or any(getattr(member, "name", "").startswith("test_")
                                                for member in item.body)
        )):
            # Module aliases and test classes are outside the function-only plan.
            return [path]
    cases = {name for name in changed | dependencies if name.startswith("test_")}
    # A wrapper can forward different argument shapes to the same changed dependency.
    for helper in sorted((changed | dependencies) - cases):
        users = [name for name, body in new.items() if name.startswith("test_")
                 and any((isinstance(node, ast.Name) and node.id == helper)
                         or (isinstance(node, ast.arg) and node.arg == helper) for node in ast.walk(body))]
        if not users:
            return [path]
        args = new[helper].args
        if (args.vararg or args.kwarg or helper not in old
                or ast.dump(args) != ast.dump(old[helper].args)):
            cases.update(users)
        elif cases.isdisjoint(users):
            cases.add(users[0])
    return [f"{path}::{name}" for name in sorted(cases)] or [path]


def unchanged_helpers(path, before, after):
    """Exclude only independent named imports from a plain function-only support file."""
    if not before:
        return set()

    def parts(source):
        functions, rest = {}, []
        for node in ast.parse(source, path).body:
            if isinstance(node, ast.FunctionDef) and not node.decorator_list and node.name not in functions:
                functions[node.name] = node
            elif (isinstance(node, (ast.Import, ast.ImportFrom))
                  or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
                rest.append(ast.dump(node))
            else:
                return {}, []
        return functions, rest

    old, prior = parts(before)
    new, current = parts(after)
    if prior != current or not new or old.keys() != new.keys() or "__getattr__" in new:
        return set()
    affected_names = {name for name in new if ast.dump(new[name]) != ast.dump(old[name])}
    if not affected_names:
        return set()
    while True:
        targets = affected_names | {"globals", "locals", "vars", "eval", "exec", "__import__",
                                     "__name__", "__globals__", "__dict__", "modules", "import_module"}
        callers = {name for name, fn in new.items() if any(
            isinstance(n, ast.Name) and n.id in targets or isinstance(n, ast.Attribute) and n.attr in targets
            or isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in targets
            for n in ast.walk(fn))}
        if callers <= affected_names:
            return {f"{module(path)}.{name}" for name in new.keys() - affected_names}
        affected_names.update(callers)


def launches_module(statements, path, source):
    """Recognize the subprocess probe launched with python -m."""
    if not ast.unparse(ast.parse(source)).endswith("if __name__ == '__main__':\n    run()"):
        return False
    commands = {n.value.args[0].id for block in statements if isinstance(block, ast.With)
                for n in block.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                and ast.unparse(n.value.func) == "subprocess.Popen" and n.value.args
                and isinstance(n.value.args[0], ast.Name)}
    return any(isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
               and n.targets[0].id in commands and isinstance(n.value, ast.List) and len(n.value.elts) >= 3
               and ast.unparse(n.value.elts[0]) == "sys.executable"
               and all(isinstance(e, ast.Constant) for e in n.value.elts[1:3])
               and [e.value for e in n.value.elts[1:3]] == ["-m", module(path)] for n in statements)


def uniform_new_calls(path, name, tests, users):
    """Only sample a new module if direct callers all use the same argument shape."""
    shapes = set()
    for user in users:
        tree = ast.parse(tests[user])
        if not any(isinstance(n, ast.ImportFrom) and n.module == module(path)
                   and any(a.name == name and not a.asname for a in n.names) for n in ast.walk(tree)):
            return False
        uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == name]
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and n.func in uses]
        if not calls or len(calls) != len(uses):
            return False
        for call in calls:
            if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                return False
            shapes.add((len(call.args), tuple(sorted(k.arg for k in call.keywords))))
    return len(shapes) == 1


def helper_witnesses(path, before, after, candidates, tests, users):
    """Require a direct caller for every changed top-level function."""
    def split(source):
        functions, rest = {}, []
        for node in ast.parse(source or "").body:
            if isinstance(node, ast.FunctionDef):
                if node.name in functions:
                    return {}, None
                functions[node.name] = ast.dump(node)
            elif not before and (isinstance(node, (ast.Import, ast.ImportFrom))
                                 or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
                continue
            else:
                rest.append(ast.dump(node))
        return functions, rest

    if before is not None and signatures(ast.parse(before)) != signatures(ast.parse(after)):
        return None
    old, prior = split(before)
    new, current = split(after)
    if current is None or prior != current or old.keys() - new.keys():
        return None
    needed = {name for name in new if old.get(name) != new[name]}
    if any(fn.args.vararg or fn.args.kwarg or fn.decorator_list
           or any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))
           for source in (before or "", after) for fn in ast.parse(source).body
           if isinstance(fn, ast.FunctionDef) and fn.name in needed):
        return None
    if not needed or (before is None and not all(uniform_new_calls(path, n, tests, users) for n in needed)):
        return None
    witnesses = []
    for case in candidates:
        file, name = case.split("::")
        tree = ast.parse(tests[file])
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef) or fn.name != name:
                continue
            # Accept plain tests and literal pytest parameter sets only.
            if any(not isinstance(d, ast.Call) or ast.unparse(d.func) != "pytest.mark.parametrize"
                   or d.keywords or len(d.args) != 2 for d in fn.decorator_list):
                continue
            try:
                for decorator in fn.decorator_list:
                    for arg in decorator.args:
                        ast.literal_eval(arg)
            except (ValueError, SyntaxError):
                continue
            patches = set()
            list(references(file, tests[file], patches, local_helpers=True))
            if any(target == module(path) or target.startswith(module(path) + ".")
                   for target in patches if isinstance(target, str)):
                continue
            if any(isinstance(n, ast.Call) and
                   getattr(n.func, "attr", getattr(n.func, "id", None)) in
                   {"patch", "setattr", "delattr", "setitem", "delitem", "object", "mock_open"}
                   for n in ast.walk(fn)):
                continue
            # A syntactic call after an early exit is not evidence.
            prefix = []
            for statement in fn.body:
                if any(isinstance(n, (ast.Return, ast.Raise)) for n in ast.walk(statement)):
                    break
                prefix.append(statement)
            imported = {a.name for n in [*tree.body, *prefix]
                        if isinstance(n, ast.ImportFrom) and n.module == module(path)
                        for a in n.names if not a.asname}
            calls = {n.value.func.id for n in prefix if isinstance(n, ast.Expr)
                     and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)}
            rebound = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))}
            rebound.update(n.arg for n in ast.walk(fn) if isinstance(n, ast.arg))
            rebound.update(n.name for n in ast.walk(fn) if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
            rebound.update(key for key, target in bindings(tree, file) if target != f"{module(path)}.{key}")
            rebound.update(key for n in ast.walk(fn) for key, target in imports(n, file)
                           if target != f"{module(path)}.{key}")
            hit = (needed & imported & calls) - rebound
            if set(new) == {"run"} and launches_module(prefix, path, after):
                hit |= needed
            if hit:
                witnesses.append(case)
                needed -= hit
                if not needed:
                    return witnesses
    return None


def consumers(seeds, graph):
    reached = set(seeds)
    while reached:
        users = {p for p, reasons in graph.items() if p not in reached and reasons & reached}
        if not users:
            break
        reached.update(users)
    return reached


def direct_production_files(selected, tests, changes, required):
    symbols, eager = affected(changes)
    methods = {ref.rsplit(".", 1)[-1] for ref in required}

    def production_hit(path):
        if not selected[path].intersection(symbols | eager):
            return False
        patches = set()
        refs = references(path, tests[path], patches, methods, local_helpers=True)
        return any(ref == target or ref.startswith(target + ".")
                   for ref in refs for target in symbols) or bool(patches & eager)

    return {p for p in selected if p in tests and production_hit(p)}


def unchanged_adapters(selected):
    return {p for p, reasons in selected.items()
            if any(reason.startswith("unchanged adapter ") for reason in reasons)}


def contract_plan(paths, tests, selected, changed, changes, previous, required, mapped, risk, browser, extra):
    """Local only. Require explicit helper cases and independent signature evidence."""
    root = "tests/conftest.py"
    if (not extra.strip() or not mapped or not risk.strip() or len(paths) <= LOCAL_SECONDS
            or not changes or root not in selected or unchanged_adapters(selected)
            or CONSOLE_STARTUP.intersection(changed)
            or any(root not in selected[p] for p in paths)
            or any(changed_routes(*pair) for pair in changes.values())):
        return None
    fixtures = {p for p in changed if re.fullmatch(r"tests/browser_\w+_fixture\.py", p)}
    if not fixtures or not fixtures <= required or not required - fixtures:
        return None
    new = []
    helpers = set()
    for p in changed:
        if p in changes or p in (BASELINE, "tests/characterization/REPORT.md"):
            continue
        if p not in tests or Path(p).name.startswith(("conftest", "test_browser")):
            return None
        if p in fixtures:
            if not previous(p):
                return None
        elif Path(p).name.startswith("browser_"):
            return None
        elif p in paths:
            if not previous(p):
                new.append(p)
        else:
            helpers.add(p)
    if not new or not helpers & selected[root]:
        return None
    cases = list(dict.fromkeys([n.split("[")[0] for n in mapped] + extra.split()))
    if any(not re.fullmatch(r"tests/[\w/]+\.py::test_\w+", n) or n.split(":")[0] not in paths
           for n in cases):
        return None
    nodes = include_mapped(sorted(new), extra.split())
    for helper in sorted(helpers):
        users = [p for p, reasons in selected.items() if helper in reasons and p in tests]
        hits = helper_witnesses(helper, previous(helper), tests[helper], cases, tests, users)
        if not hits:
            return None
        nodes = include_mapped(nodes, hits)
    for p, reasons in selected.items():
        direct = reasons & fixtures
        if direct:
            if p not in paths or not p.startswith("tests/test_browser_"):
                return None
            # Other unmodified rows are indirect CI consumers. A separate
            # launcher dependency (e.g. a shared seed) prevents narrowing.
            signals = {r for r in reasons - {root}
                       if r in changed or not re.fullmatch(r"tests/browser_\w+_fixture\.py", r)}
            matrix = browser_nodes(p, previous(p), tests[p], signals, browser, changed, changes)
            if matrix == [p]:
                return None
            nodes.extend(matrix)
    # A removed name has callers but no surviving signature in required.
    production = direct_production_files(selected, tests, changes, required)
    evidence = {p: reasons - {root} for p, reasons in selected.items()}
    # A new helper already requires uniform calls and a direct witness above.
    # Preserve all callers of existing support code, including re-exports.
    fresh = {p for p in helpers if previous(p) is None}
    support = production - set(paths) - fresh
    direct_files = (production | consumers(support, evidence)).intersection(paths)
    nodes = [node for node in nodes if "::" not in node or node.split(":")[0] not in direct_files]
    nodes.extend(sorted(direct_files - set(nodes)))
    files = {n.split(":")[0] for n in nodes + list(mapped)}
    if missing_evidence(evidence, files, tests, required | helpers):
        return None
    return nodes


def shared_fixture_plan(paths, tests, selected, changed, changes, previous, required, mapped, risk):
    """Only specialize an indirect root conftest fan-out. CI still uses select()."""
    root = "tests/conftest.py"
    if (not mapped or not risk.strip() or not required or not changes or root not in selected
            or CONSOLE_STARTUP.intersection(changed)
            or any((not p.endswith(".py") and p != BASELINE) or Path(p).name == "conftest.py"
                   or Path(p).name.startswith(("test_browser", "browser_"))
                   or p.startswith("tests/") and p != BASELINE and p not in tests for p in changed)
            or any(changed_routes(*pair) for pair in changes.values())
            or any(root not in selected[p] for p in paths)):
        return None
    direct = [p for p in paths if p in changed]
    # The root dependency by itself cannot witness a changed signature or helper.
    evidence = {p: reasons - {root} for p, reasons in selected.items()}
    helpers = {p for p in changed if p in tests and p not in direct}
    if not direct or not helpers.intersection(selected[root]) or missing_evidence(evidence, direct, tests, required | helpers):
        return None
    # Follow the same dependency chains used for evidence, including re-exports.
    # Exclude conftest so its global fan-out cannot stand in for an actual caller.
    production_files = direct_production_files(selected, tests, changes, required)
    production_support = production_files - set(paths) - {root}
    support = helpers | production_support
    siblings = {p: unchanged_helpers(p, previous(p), tests[p]) for p in helpers - production_support}
    queue = list(support)
    pending = set(evidence) - set(paths) - {root} - support
    while queue:
        child = queue.pop()
        for parent in list(pending):
            if child not in evidence[parent]:
                continue
            if siblings.get(child):
                refs = {ref for ref in references(parent, tests[parent], set(), local_helpers=True)
                        if ref == module(child) or ref.startswith(module(child) + ".")}
                if refs and refs <= siblings[child] and only_sibling_imports(parent, tests[parent], refs):
                    continue
            support.add(parent)
            pending.remove(parent)
            queue.append(parent)
    modules = {module(p) for p in support}
    nodes = []
    adapters = unchanged_adapters(selected)
    full = production_files | consumers(adapters, selected)
    # Unchanged test files have no changed functions to narrow to. Keep their
    # independent production dependencies even across a chain of test adapters.
    full.update(consumers(production_support, evidence) - set(direct))
    for path in paths:
        if path in full:
            nodes.append(path)
        elif path in direct:
            nodes.extend(changed_cases(path, previous(path), tests[path], modules, required))
    return nodes


def include_mapped(nodes, mapped):
    result = list(nodes)
    for node in mapped:
        if not any(node == parent or node.startswith((parent + "::", parent + "[")) for parent in result):
            result.append(node)
    return result


LOCAL_SECONDS = 300


def local_seconds():
    return 600 if os.environ.get("METIS_LOCAL_WORKERS") == "4" else LOCAL_SECONDS


def bounded(command, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Local verification deadline reached. No proof.")
    env = dict(os.environ, METIS_LOCAL_DEADLINE=str(deadline))
    with subprocess.Popen(command, start_new_session=True, env=env) as process:
        try:
            code = process.wait(timeout=remaining)
        except BaseException as exc:
            # pytest can have a server, Chromium and Node children.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if isinstance(exc, subprocess.TimeoutExpired):
                raise TimeoutError(f"Local verification deadline reached in {command[:3]}. No proof.") from exc
            raise
        if code:
            raise subprocess.CalledProcessError(code, command)


def check_budget(count, browsers, remaining, reason, *, characterization=False):
    # Planning estimate only. A deadline still applies to an explained run.
    estimate = count - browsers + 60 * browsers + (120 if characterization else 0)
    print(f"Local selection: {count} cases ({browsers} browser), estimate {estimate}s, "
          f"{remaining:.0f}s remaining", flush=True)
    if estimate > remaining:
        if not reason.strip():
            raise ValueError("Broad selection paused. Inspect --list and record METIS_LOCAL_RISK before retrying.")
        print("Additional local risk:", reason, flush=True)


def pytest_configure(config):
    # The deadline belongs to the scheduler, not to the evidence environment.
    config.metis_observed = set()
    if config.getoption("--metis-browser-plan") or config.getoption("--metis-local-plan"):
        if not config.option.collectonly:
            raise ValueError("Planning requires --collect-only")
        config.metis_collected = []
        if config.getoption("--metis-browser-plan"):
            return
    config.metis_deadline = float(os.environ.pop("METIS_LOCAL_DEADLINE"))


def pytest_itemcollected(item):
    if hasattr(item.config, "metis_collected"):
        item.config.metis_collected.append(item.nodeid)


def pytest_collection_finish(session):
    # Loaded explicitly only by the local move runner, after parametrization.
    import pytest
    plan = session.config.getoption("--metis-browser-plan")
    local = session.config.getoption("--metis-local-plan")
    if plan or local:
        if sorted(session.config.metis_collected) != sorted(item.nodeid for item in session.items):
            raise pytest.UsageError("Incomplete test collection")
        if local:
            from scripts.pytest_overlap import collection_context
            Path(local).write_text(json.dumps({
                "nodes": session.config.metis_collected,
                "browsers": sum(item.get_closest_marker("browser") is not None for item in session.items),
                "context": collection_context(session.config),
            }))
            return
        rows = []
        for item in session.items:
            mark = item.get_closest_marker("browser")
            rows.append((item.nodeid, mark.kwargs.get("requires", "module") if mark else None))
        Path(plan).write_text(json.dumps(rows))
        return
    browsers = sum(Path(item.path).name.startswith("test_browser") or item.get_closest_marker("browser") is not None
                   for item in session.items)
    try:
        check_budget(len(session.items), browsers,
                     session.config.metis_deadline - time.monotonic(),
                     os.environ.get("METIS_LOCAL_RISK", ""))
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc


def error_routes(changes, mapped, selected):
    """Only specialize existing literal endpoints changed inside ConsoleError handlers."""
    covered = {reason for node in mapped for reason in selected.get(node.split("::")[0], ())
               if "changed" in selected.get(node.split("::")[0], ())}
    routes = set()
    for before, after in changes.values():
        affected_paths = changed_routes(before, after)
        if not affected_paths:
            continue
        def normalized(source):
            tree = ast.parse(source)
            for item in ast.walk(tree):
                if isinstance(item, ast.ExceptHandler) and isinstance(item.type, ast.Name) and item.type.id == "ConsoleError":
                    item.name, item.body = None, [ast.Pass()]
            return ast.unparse(tree)

        if changed_routes(normalized(before), normalized(after)):
            return set()
        unchanged = {ast.dump(item) for item in ast.walk(ast.parse(before))
                     if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for item in ast.walk(ast.parse(after)):
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if ast.dump(item) in unchanged:
                continue
            for dec in item.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.args:
                    path = dec.args[0]
                    if isinstance(path, ast.Constant) and path.value in affected_paths:
                        if dec.func.attr not in ("get", "post") or "{" in path.value:
                            return set()
                        routes.add((dec.func.attr.upper(), path.value))
        if not affected_paths <= {path for _, path in routes}:
            return set()
    return routes if all(f"route {path}" in covered for _, path in routes) else set()


def pytest_addoption(parser):
    parser.addoption("--metis-route-proof")
    parser.addoption("--metis-browser-plan")
    parser.addoption("--metis-local-plan")


def pytest_runtest_call(item):
    proof = item.config.getoption("--metis-route-proof")
    if not proof:
        return
    routes, mapped = json.loads(proof)
    if item.nodeid not in mapped:
        return
    from starlette.testclient import TestClient
    original = TestClient.send

    def observe(client, request, **kwargs):
        response = original(client, request, **kwargs)
        if (isinstance(client, TestClient) and not response.history
                and response.request is request):
            item.config.metis_observed.add((request.method, request.url.path, response.status_code))
        return response

    TestClient.send = observe
    item.addfinalizer(lambda: setattr(TestClient, "send", original))


def pytest_sessionfinish(session, exitstatus):
    proof = session.config.getoption("--metis-route-proof")
    if proof and not exitstatus:
        routes, _ = json.loads(proof)
        required = {(method, path, status) for method, path in routes for status in (401, 403)}
        missing = required - session.config.metis_observed
        if missing:
            print("Missing mapped HTTP evidence:", sorted(missing))
            session.exitstatus = 1
        else:
            print(f"Verified mapped HTTP responses: {len(required)}")


def run_tests(paths, overlap=None, route_proof=None, *, characterization=False):
    if os.environ.get("METIS_LOCAL_WORKERS") in {"3", "4"}:
        from scripts import parallel_local_verification as parallel
        if parallel.eligible(paths, overlap, route_proof):
            return parallel.run(paths, overlap, run_serial, check_budget, characterization)
    return run_serial(paths, overlap, route_proof)


def run_serial(paths, overlap=None, route_proof=None, *, isolated_cache=False):
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "results.xml"
        plugin = ["-p", "scripts.pytest_overlap"] if overlap else []
        if isolated_cache:
            plugin += ["-o", f"cache_dir={directory}/cache"]
        if route_proof:
            plugin += ["--metis-route-proof", json.dumps(route_proof)]
        if "METIS_LOCAL_DEADLINE" in os.environ:
            plugin += ["-p", "scripts.check_move_tests"]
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


BASELINE = "tests/characterization/coverage_baseline.json"
EVIDENCE = "tests/characterization/check_evidence.py"


def characterization(changed, baseline):
    modules = set(json.loads(baseline)["modules"]) if baseline else set()
    return sorted(set(changed) & (modules | {BASELINE, EVIDENCE}))


def check_characterization():
    """Run the same branch coverage comparison as CI with its Python AST version."""
    python = os.environ.get("METIS_CHARACTERIZATION_PYTHON") or (
        sys.executable if sys.version_info[:2] == (3, 12) else "python3.12")
    cases = sorted(Path("tests/characterization").glob("test_*.py"))
    if not cases:
        print("Missing characterization tests.", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        report = str(Path(tmp) / "coverage.json")
        env = dict(os.environ, COVERAGE_FILE=str(Path(tmp) / ".coverage"))
        try:
            subprocess.run([python, "-c", "import sys; sys.exit(sys.version_info[:2] != (3, 12))"], check=True)
            sources = subprocess.check_output([python, EVIDENCE, "sources"], text=True).strip()
            subprocess.run([python, "-m", "coverage", "run", "--branch", "--source=" + sources,
                            "-m", "pytest", "-q", "-p", "scripts.pytest_move_proof",
                            *cases], env=env, check=True)
            subprocess.run([python, "-m", "coverage", "json", "-o", report], env=env, check=True)
            subprocess.run([python, EVIDENCE, "coverage", report], check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Characterization proof failed: {error}. Use METIS_CHARACTERIZATION_PYTHON "
                  "with the CI Python 3.12 dependencies.", file=sys.stderr)
            return 1
    return 0


INVENTORY = "docs/change-contracts/met40-formation-evidence-context.md"


def inventory_tests(changed):
    """The inventory references source lines without importing the modules."""
    contract = Path(INVENTORY)
    text = contract.read_text(encoding="utf-8") if contract.is_file() else ""
    if INVENTORY in changed or any(f"`{path}" in text for path in changed if path.startswith("src/")):
        return ["tests/test_met40_formation_evidence_contract.py"]
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--overlap", type=Path, help="copy temporary JUnit for local comparison")
    parser.add_argument("--list", action="store_true", help="preview only, no test proof")
    parser.add_argument("--mapped", nargs="+", help="include exact local acceptance nodes")
    args = parser.parse_args()

    def git(*parts):
        return subprocess.check_output(["git", *parts], text=True).strip()

    head = git("rev-parse", "HEAD")
    base = git("merge-base", args.base, head)
    print(f"Checking {head} against {base}", flush=True)
    if git("rev-parse", "--show-prefix"):
        parser.error("Run from the repository root.")
    scope = ("src", "tests", "assets", INVENTORY)
    if git("status", "--porcelain", "--", *scope):
        parser.error("Commit src, tests and assets first so the tested tree matches the push.")
    changed = git("diff", "--no-renames", "--name-only", base, "HEAD", "--", *scope).splitlines()
    old_paths = set(git("ls-tree", "-r", "--name-only", base, "src").splitlines())
    changes = {p: (subprocess.check_output(["git", "show", f"{base}:{p}"]) if p in old_paths else "",
                   Path(p).read_bytes() if Path(p).exists() else "")
               for p in changed if p.startswith("src/") and p.endswith(".py")}
    tests = {p: Path(p).read_bytes() for p in git("ls-files", "tests/*.py").splitlines()}
    browser = {p: Path(p).read_bytes() for p in git("ls-files", "tests/*.cjs", "tests/*.js", "tests/*.mjs").splitlines()}
    required = set()
    production = {p: Path(p).read_bytes() for p in git("ls-files", "src/*.py").splitlines()} if changes else {}
    selected = select(changes, tests, changed, browser=browser, production=production, required=required,
                      local_helpers=True)
    for path in inventory_tests(changed):
        selected.setdefault(path, set()).add("source inventory")
    baseline = git("show", f"{base}:{BASELINE}") if git("ls-tree", "--name-only", base, BASELINE) else None
    coverage = characterization(changed, baseline)
    if coverage:
        print("Characterization (Python 3.12) <-", ", ".join(coverage), flush=True)
    paths = []
    for path, reasons in sorted(selected.items()):
        print(path, "<-", ", ".join(sorted(reasons)), flush=True)
        if Path(path).name.startswith("test_"):
            paths.append(path)
    print(f"{len(paths)} test files selected", flush=True)
    missing = missing_evidence(selected, paths, tests, required)
    if missing:
        parser.error("Missing regression evidence: " + ", ".join(sorted(missing)))
    def previous(path):
        if path not in changed:
            return tests[path]
        return git("show", f"{base}:{path}") if git("ls-tree", "--name-only", base, path) else None

    routes = error_routes(changes, args.mapped or (), selected)
    if routes:
        print("Require mapped 401 and 403 responses for", sorted(routes), flush=True)
        selected = {path: reasons - {f"route {url}" for _, url in routes}
                    for path, reasons in selected.items()}
        paths = [p for p in paths if selected[p]]
    risk = os.environ.get("METIS_LOCAL_RISK", "")
    focused = contract_plan(paths, tests, selected, changed, changes, previous, required,
                            args.mapped, risk, browser, os.environ.get("METIS_LOCAL_CONTRACT_CASES", ""))
    if focused:
        print("Local contract sample only, full selection in CI:", risk)
    else:
        focused = shared_fixture_plan(paths, tests, selected, changed, changes, previous, required,
                                      args.mapped, risk)
    if focused:
        local = focused
        print(f"Shared fixture: {len(local)} changed targets, {len(paths)} files in CI")
    elif browser_scope(changed, tests, previous):
        direct = [path for path in paths if path in changed]
        if not direct:
            parser.error("Browser setup needs focused regression tests")
        local = collect_browser_sample(direct, changed_browser_modules(direct, tests, previous))
        print(f"Browser setup: {len(direct)} changed test files, full selection in CI")
    else:
        local = local_selection(paths, tests, selected, browser, previous=previous,
                                changed=changed, changes={} if routes else changes)
    nodes = include_mapped(local, args.mapped or ())
    print(f"{len(nodes)} local targets", flush=True)
    if args.list:
        print(*nodes, sep="\n")
        return 0
    if "METIS_LOCAL_DEADLINE" in os.environ:
        check_budget(len(nodes), sum(Path(n).name.startswith("test_browser") for n in nodes),
                     float(os.environ["METIS_LOCAL_DEADLINE"]) - time.monotonic(),
                     os.environ.get("METIS_LOCAL_RISK", ""), characterization=bool(coverage))
    if not paths:
        if selected or any(affected(changes)):
            parser.error("No consumers found for changed bindings. Add focused regression tests.")
    proof = (sorted(routes), args.mapped) if routes else None
    result = run_tests(nodes, args.overlap, proof, characterization=bool(coverage)) if nodes else 0
    if not result and coverage and check_characterization():
        return 1
    if git("rev-parse", "HEAD") != head or git("status", "--porcelain", "--", *scope):
        parser.error("HEAD, src, assets or tests changed during verification. Run again.")
    return result


def move_command(arguments):
    return [sys.executable, "-c", "from scripts.check_move_tests import main; raise SystemExit(main())",
            *arguments]


if __name__ == "__main__":
    if "--list" in sys.argv:
        sys.exit(main())
    try:
        bounded(move_command(sys.argv[1:]), time.monotonic() + local_seconds())
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
    except TimeoutError as error:
        sys.exit(str(error))
