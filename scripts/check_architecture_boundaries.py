#!/usr/bin/env python3
"""Check concrete Metis direct-import boundaries without importing product code."""
from __future__ import annotations

import argparse
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER_ONLY_PREFIXES = ("docling", "docling_core", "src.docling_worker_v1")
SDK_OWNER = "src/docling_worker_v1.py"
HASH_OWNER = "src/integrity_kernel.py"
# Persisted formats with different JSON bytes. A new hash belongs in the kernel.
LEGACY_JSON_HASHES = {
    ("src/review/beslisboom_path_v1.py", "extract_boom_fragments"),
    ("src/publication/publication_refusal_store_v1.py", "dedup_key"),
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


def _json_hash_copies(tree: ast.AST, path: str):
    """Find direct JSON-to-SHA-256 flows, including simple local aliases."""
    sha_calls = {"sha256", "hashlib.sha256", "sha256_bytes"}
    dumps_calls = {"json.dumps"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "hashlib" and alias.asname:
                    sha_calls.add(alias.asname + ".sha256")
                if alias.name == "json" and alias.asname:
                    dumps_calls.add(alias.asname + ".dumps")
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (node.module, alias.name) in {("hashlib", "sha256"), ("src.integrity_kernel", "sha256_bytes")}:
                    sha_calls.add(alias.asname or alias.name)
                if node.module == "json" and alias.name == "dumps":
                    dumps_calls.add(alias.asname or alias.name)

    def scan(node, names, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names, function = dict(names), node.name
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            serialized = from_dumps(node.value, names)
            for target in targets:
                if isinstance(target, ast.Name):
                    names[target.id] = serialized
        if (isinstance(node, ast.Call) and node.args and ast.unparse(node.func) in sha_calls
                and from_dumps(node.args[0], names) and (path, function) not in LEGACY_JSON_HASHES):
            yield node.lineno
        for child in ast.iter_child_nodes(node):
            yield from scan(child, names, function)

    def from_dumps(value, names):
        if isinstance(value, ast.Name):
            return names.get(value.id, False)
        if not isinstance(value, ast.Call):
            return False
        if isinstance(value.func, ast.Attribute) and value.func.attr == "encode":
            return from_dumps(value.func.value, names)
        return ast.unparse(value.func) in dumps_calls

    yield from scan(tree, {}, "")


def check_boundaries(root: Path) -> list[str]:
    errors: list[str] = []
    source = root / "src"
    if not source.is_dir():
        return ["src/: source directory is missing"]
    for required in (SDK_OWNER, *PROTECTED_MODULES):
        if not (root / required).is_file():
            errors.append(f"{required}: boundary owner is missing; update the contract explicitly")
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (SyntaxError, UnicodeError, OSError) as exc:
            errors.append(f"{relative}: cannot inspect Python source: {exc}")
            continue
        violations = set()
        if relative != HASH_OWNER:
            errors.extend(f"{relative}:{line}: use integrity_kernel.stable_hash for JSON hashing"
                          for line in sorted(set(_json_hash_copies(tree, relative))))
        for line, module in _imports(tree, relative):
            if relative != SDK_OWNER and _matches(module, WORKER_ONLY_PREFIXES):
                violations.add((line, "docling-worker-only", module))
            if relative in PROTECTED_MODULES and _matches(module, INFRA_PREFIXES):
                violations.add((line, "contract-without-infrastructure", module))
        errors.extend(f"{relative}:{line}: {rule}: forbidden import {module}"
                      for line, rule, module in sorted(violations))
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
