#!/usr/bin/env python3
"""Check Metis imports and JSON hash flows without importing product code."""
from __future__ import annotations

import argparse
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER_ONLY_PREFIXES = ("docling", "docling_core", "src.docling_worker_v1")
SDK_OWNER = "src/docling_worker_v1.py"
HASH_OWNER = "src/integrity_kernel.py"
# One call per historical byte format. Never exempt a whole function.
LEGACY_JSON_HASHES = {
    # Provenance of ordered JSONL fragments, including the final LF.
    ("src/vorming/semantic_transform_generic_v1.py", "transform",
     "hashlib.sha256(''.join((json.dumps(r, ensure_ascii=False, sort_keys=True) + '\\n' "
     "for r in raw_rows)).encode('utf-8'))"),
    # Persisted tree fragment and publication refusal keys.
    ("src/review/beslisboom_path_v1.py", "extract_boom_fragments",
     "hashlib.sha256(json.dumps({key: fragment[key] for key in ('fragment_id', 'clean_text', 'source_locator')}, "
     "ensure_ascii=False, sort_keys=True).encode('utf-8'))"),
    ("src/publication/publication_refusal_store_v1.py", "dedup_key",
     "hashlib.sha256(json.dumps([key, bucket], separators=(',', ':')).encode())"),
    # Stored context fingerprint for deduplication across worker restarts.
    ("src/settings/view_check_store.py", "ViewCheckStore.register", "digest(encoded)"),
    # Trace and revision.csv share sorted, ASCII-escaped JSON with default spaces.
    ("src/vorming/processing_trace_v1.py", "project_attempt",
     "digest(json.dumps(attempt['processing_configuration'], sort_keys=True))"),
    ("src/vorming/blockage_diagnostics_v1.py", "revision_context",
     "digest(json.dumps(configuration, sort_keys=True))"),
    # Transient before/after envelope comparison, never a canonical object ID.
    ("src/vorming/processing_evidence_export_v1.py", "collect_blockage",
     "digest(json.dumps(envelope, sort_keys=True))"),
    ("src/vorming/processing_evidence_export_v1.py", "collect_blockage",
     "digest(json.dumps(after, sort_keys=True))"),
}
PROTECTED_MODULES = (
    "src/integrity_kernel.py",
    "src/object_taxonomy_v1.py",
    "src/vorming/docling_contract_v1.py",
    "src/vorming/candidate_eligibility_v1.py",
    "src/vorming/recommendation_semantics_v1.py",
)
INFRA_PREFIXES = (
    "fastapi", "starlette", "psycopg", "psycopg2", "sqlite3", "azure",
    "requests", "httpx", "urllib.request",
    "src.operations_console_app", "src.console_asgi", "src.service_app",
    "src.product_api_v1", "src.operations_console_v1",
    "src.durable_publication_console_v1", "src.azure_authoritative_publication_console_v1",
    "src.canonical_publication_postgres_v1",
    "src.publication.durable_publication_console_v1", "src.publication.azure_authoritative_publication_console_v1",
    "src.publication.canonical_publication_postgres_v1", "src.g2_source_store", "src.workflows",
)


def _matches(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)


def _absolute(module: str, level: int, package: str) -> str:
    if not level:
        return module
    parts = package.split(".")
    base = parts[:len(parts) - level + 1]
    return ".".join([*base, *([module] if module else [])])


def _imports(tree: ast.AST, path: str):
    package = path.removesuffix(".py").replace("/", ".").rsplit(".", 1)[0]
    loaders = {"__import__"}
    importlibs = {"importlib"}
    # Collect common aliases first so local imports are checked too.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "importlib":
                    importlibs.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "importlib":
            loaders.update(alias.asname or alias.name for alias in node.names
                           if alias.name == "import_module")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            module = _absolute(node.module or "", node.level, package)
            yield node.lineno, module
            for alias in node.names:
                if alias.name != "*":
                    yield node.lineno, module + "." + alias.name
        elif isinstance(node, ast.Call):
            fn = node.func
            loader = (isinstance(fn, ast.Name) and fn.id in loaders) or (
                isinstance(fn, ast.Attribute) and fn.attr == "import_module"
                and isinstance(fn.value, ast.Name) and fn.value.id in importlibs)
            name = node.args[0] if node.args else next(
                (kw.value for kw in node.keywords if kw.arg == "name"), None)
            if loader and isinstance(name, ast.Constant):
                module = name.value
                if isinstance(module, str):
                    if module.startswith("."):
                        anchor = node.args[1] if len(node.args) > 1 else next(
                            (kw.value for kw in node.keywords if kw.arg == "package"), None)
                        if isinstance(anchor, ast.Constant) and isinstance(anchor.value, str):
                            level = len(module) - len(module.lstrip("."))
                            module = _absolute(module.lstrip("."), level, anchor.value)
                    yield node.lineno, module


def _hash_flows(tree, path, forwards, calls):
    """Record which parameters reach other calls, without importing product code."""
    module = path.removesuffix(".py").replace("/", ".")
    package = module.rsplit(".", 1)[0]
    if module.endswith(".__init__"):
        module = package

    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def resolve(expr, aliases):
        if isinstance(expr, ast.Name):
            return aliases.get(expr.id, expr.id)
        if isinstance(expr, ast.Attribute):
            return resolve(expr.value, aliases) + "." + expr.attr
        return ""

    def sources(expr, aliases, values):
        """Track payloads, not arbitrary calls or comprehension filters."""
        if isinstance(expr, ast.Name):
            return values.get(expr.id, set())
        if isinstance(expr, ast.Call):
            if resolve(expr.func, aliases) == "json.dumps":
                return {"json"}
            if resolve(expr.func, aliases) == "map" and len(expr.args) == 2:
                if resolve(expr.args[0], aliases) == "json.dumps":
                    return {"json"}
            if isinstance(expr.func, ast.Attribute):
                if expr.func.attr == "encode":
                    return sources(expr.func.value, aliases, values)
                if expr.func.attr == "join" and len(expr.args) == 1:
                    return sources(expr.func.value, aliases, values) | sources(expr.args[0], aliases, values)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return sources(expr.left, aliases, values) | sources(expr.right, aliases, values)
        if isinstance(expr, ast.IfExp):
            return sources(expr.body, aliases, values) | sources(expr.orelse, aliases, values)
        if isinstance(expr, ast.Starred):
            return sources(expr.value, aliases, values)
        if isinstance(expr, ast.JoinedStr):
            return set().union(*(sources(item.value, aliases, values) for item in expr.values
                                 if isinstance(item, ast.FormattedValue)))
        if isinstance(expr, (ast.List, ast.Tuple)):
            return set().union(*(sources(item, aliases, values) for item in expr.elts))
        if isinstance(expr, (ast.GeneratorExp, ast.ListComp)):
            local = values.copy()
            for generator in expr.generators:
                if isinstance(generator.target, ast.Name):
                    local[generator.target.id] = sources(generator.iter, aliases, local)
            return sources(expr.elt, aliases, local)
        return set()

    def bind_parameters(args, scope, aliases, values):
        for index, arg in enumerate([*args.posonlyargs, *args.args, *args.kwonlyargs]):
            aliases.pop(arg.arg, None)
            values[arg.arg] = {(scope, index)}
            forwards.setdefault((scope, index), set()).add((scope, arg.arg))

    def scan(node, scope, aliases, values):
        if isinstance(node, ast.Module) or isinstance(node, definitions):
            if not isinstance(node, ast.Module):
                scope += "." + node.name
                aliases, values = aliases.copy(), values.copy()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                bind_parameters(node.args, scope, aliases, values)
            # Function bodies can use helpers or imports defined later in their scope.
            bodies = [child for child in node.body if isinstance(child, definitions)]
            for child in bodies:
                aliases[child.name] = scope + "." + child.name
            for child in ast.iter_child_nodes(node):
                if not isinstance(child, definitions):
                    scan(child, scope, aliases, values)
            for child in bodies:
                scan(child, scope, aliases, values)
            return
        if isinstance(node, ast.Import):
            for item in node.names:
                name = item.asname or item.name.split(".")[0]
                aliases[name] = item.name if item.asname else name
        elif isinstance(node, ast.ImportFrom):
            owner = _absolute(node.module or "", node.level, package)
            for item in node.names:
                aliases[item.asname or item.name] = owner + "." + item.name
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(node.value, ast.Lambda) and len(targets) == 1 and isinstance(targets[0], ast.Name):
                name = targets[0].id
                aliases[name] = scope + "." + name
                local, params = aliases.copy(), values.copy()
                bind_parameters(node.value.args, aliases[name], local, params)
                scan(node.value.body, aliases[name], local, params)
                return
            origins = sources(node.value, aliases, values)
            name = resolve(node.value, aliases)
            for target in targets:
                if isinstance(target, ast.Name):
                    values[target.id] = origins
                    aliases[target.id] = name
        elif isinstance(node, ast.Call):
            callee = resolve(node.func, aliases)
            arguments = list(enumerate(node.args)) + [(kw.arg, kw.value) for kw in node.keywords if kw.arg]
            for key, value in arguments:
                origins = sources(value, aliases, values)
                target = (callee, key)
                if "json" in origins:
                    calls.append((target, path, scope.removeprefix(module + "."), node))
                if origins and callee:
                    forwards.setdefault(target, set()).update(origins - {"json"})
        for child in ast.iter_child_nodes(node):
            scan(child, scope, aliases, values)

    scan(tree, module, {}, {})


def _json_hash_copies(forwards, calls):
    # Walk backwards from SHA-256 arguments to wrapper parameters, including
    # imported helpers. Each parameter is visited once, even for recursion.
    sinks = {("hashlib.sha256", 0), ("sha256", 0), ("sha256_bytes", 0),
             ("src.integrity_kernel.sha256_bytes", 0), ("src.integrity_kernel.sha256_bytes", "data")}
    pending = list(sinks)
    while pending:
        for param in forwards.get(pending.pop(), ()):
            if param not in sinks:
                sinks.add(param)
                pending.append(param)

    remaining = set(LEGACY_JSON_HASHES)
    for target, path, function, node in calls:
        if target not in sinks:
            continue
        exception = (path, function, ast.unparse(node))
        if exception in remaining:
            remaining.remove(exception)
        else:
            yield path, node.lineno


def _direct_marker_reads(tree):
    """Track marker paths, not the commit values returned by the shared reader."""
    names = {"DEPLOYED_COMMIT_MARKER", "DEPLOY_COMMIT_MARKER"}

    def marker(expr):
        if isinstance(expr, ast.Constant):
            return isinstance(expr.value, str) and expr.value.split("/")[-1] == "deployed_commit.txt"
        if isinstance(expr, ast.Name):
            return expr.id in names
        if isinstance(expr, ast.Attribute):
            return expr.attr in names
        if isinstance(expr, ast.BinOp):
            return marker(expr.right)
        if isinstance(expr, ast.Call) and isinstance(expr.func, (ast.Name, ast.Attribute)):
            name = expr.func.id if isinstance(expr.func, ast.Name) else expr.func.attr
            return name in {"Path", "join", "joinpath"} and any(map(marker, expr.args))
        return False

    def visit(node):
        nonlocal names
        outer = names
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = names.copy()
            if hasattr(node, "args"):
                names.difference_update(a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg))
        if isinstance(node, ast.ImportFrom):
            names.update(alias.asname for alias in node.names if alias.name in names and alias.asname)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            update = names.add if marker(node.value) else names.discard
            for target in targets:
                if isinstance(target, ast.Name):
                    update(target.id)
        if isinstance(node, ast.Call) and reads_marker(node):
            yield node.lineno
        for child in ast.iter_child_nodes(node):
            yield from visit(child)
        names = outer

    def reads_marker(call):
        func = call.func
        bound = isinstance(func, ast.Attribute) and marker(func.value)
        if bound and func.attr in {"read_text", "read_bytes"}:
            return True
        if not (isinstance(func, ast.Name) and func.id == "open" or
                isinstance(func, ast.Attribute) and func.attr == "open"):
            return False
        keywords = {kw.arg: kw.value for kw in call.keywords}
        if not bound and not marker(call.args[0] if call.args else keywords.get("file")):
            return False
        index = 0 if bound else 1
        mode = call.args[index] if len(call.args) > index else keywords.get("mode")
        return not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
                    and "+" not in mode.value and any(flag in mode.value for flag in "wax"))

    yield from visit(tree)


def check_boundaries(root: Path) -> list[str]:
    errors: list[str] = []
    source = root / "src"
    if not source.is_dir():
        return ["src/: source directory is missing"]
    for required in (SDK_OWNER, *PROTECTED_MODULES):
        if not (root / required).is_file():
            errors.append(f"{required}: boundary owner is missing; update the contract explicitly")
    # Map (qualified callee, argument position or name) to the caller parameters
    # forwarded there. Resolve JSON arguments after every module has been seen.
    forwards: dict[tuple[str, int | str], set[tuple[str, int | str]]] = {}
    calls: list[tuple[tuple[str, int | str], str, str, ast.Call]] = []
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        try:
            code = path.read_text(encoding="utf-8")
            tree = ast.parse(code, filename=relative)
        except (SyntaxError, UnicodeError, OSError) as exc:
            errors.append(f"{relative}: cannot inspect Python source: {exc}")
            continue
        violations = set()
        if relative != "src/deployment_identity_v1.py" and "deploy" in code.lower():
            errors.extend(f"{relative}:{line}: use read_deployed_commit for the package marker"
                          for line in _direct_marker_reads(tree))
        if relative != HASH_OWNER:
            _hash_flows(tree, relative, forwards, calls)
        for line, module in _imports(tree, relative):
            if relative != SDK_OWNER and _matches(module, WORKER_ONLY_PREFIXES):
                violations.add((line, "docling-worker-only", module))
            if relative in PROTECTED_MODULES and _matches(module, INFRA_PREFIXES):
                violations.add((line, "contract-without-infrastructure", module))
        errors.extend(f"{relative}:{line}: {rule}: forbidden import {module}"
                      for line, rule, module in sorted(violations))
    errors.extend(f"{path}:{line}: use integrity_kernel.stable_hash for JSON hashing"
                  for path, line in sorted(set(_json_hash_copies(forwards, calls))))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    errors = check_boundaries(args.root)
    if errors:
        print("Architecture boundaries: BLOCKED")
        print("\n".join(errors))
        return 1
    print("Architecture boundaries: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
