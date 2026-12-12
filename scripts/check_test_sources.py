#!/usr/bin/env python3
"""Find pytest assertions over Python source, without importing test or product code."""
from __future__ import annotations

import argparse
import ast
import io
from pathlib import Path
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]
# Reviewed structural constraints remain visible and subject to the same growth check.
CONTRACTS = {
    # Retired entry points, dependency boundaries and the single creator rule.
    "tests/test_1191_decision_tree_annotation_route_doc.py::test_mapped_model_route_is_removed_and_historical_readers_remain",
    "tests/test_forensic_trace_v1.py::test_module_does_not_import_workflow_or_provider_clients",
    "tests/test_llm_provider_v1.py::test_active_llm_runtime_has_no_capability_specific_provider_keys_or_models",
    "tests/test_release_control_preflight.py::test_preflight_script_stays_stdlib_only",
    "tests/test_review_configuration_model_v1.py::test_only_ingest_and_publish_gate_read_the_configuration",
    "tests/test_semantic_only_formation_v1.py::test_decision_tree_model_is_removed_from_production",
    "tests/test_semantic_only_formation_v1.py::test_no_deterministic_formation_route_or_its_configuration_remains",
    "tests/test_v230_phase3_review_cockpit.py::test_phase3_does_not_mutate_passage_register_or_add_gold_metrics",
    "tests/test_vsa_code_boundaries_v1.py::test_document_status_has_no_publisher_impersonation_boundary",
    # Startup must never perform a legacy migration implicitly.
    "tests/test_workflow_documents_cutover_v1.py::test_cutover_is_explicit_and_never_runs_legacy_migration_on_startup",
    "tests/test_workflow_remaining_cutover_v1.py::test_remaining_store_is_explicit_and_requires_previous_cutovers",
    "tests/test_workflow_review_postgres_v1.py::test_review_cutover_is_explicit_and_prerequisite_bound",
}


class Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.scope = []
        self.aliases = {}
        self.paths = {}
        self.sources = {}
        self.hits = []

    def visit_Module(self, node):
        # Resolve simple file readers even if their definition follows the test.
        self.readers = set()
        self.structural = set()
        for fn in node.body:
            if not isinstance(fn, ast.FunctionDef) or not fn.args.args:
                continue
            # Helpers that only consume the first argument through ast.parse
            # measure structure (e.g. complexity), not literal Python text.
            param = fn.args.args[0].arg
            uses = {n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == param}
            parsed = {n.args[0] for n in ast.walk(fn) if isinstance(n, ast.Call) and n.args
                      and self.resolve(n.func) == "ast.parse"}
            if uses and uses <= parsed:
                self.structural.add(fn.name)
            last = fn.body[-1]
            if isinstance(last, ast.Return) and isinstance(last.value, ast.Call):
                reader = last.value.func
                if (isinstance(reader, ast.Attribute) and reader.attr == "read_text"
                        and isinstance(reader.value, ast.Name) and reader.value.id == fn.args.args[0].arg):
                    self.readers.add(fn.name)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        saved = self.aliases, self.paths, self.sources
        self.aliases, self.paths, self.sources = (mapping.copy() for mapping in saved)
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()
        self.aliases, self.paths, self.sources = saved

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Import(self, node):
        for item in node.names:
            self.aliases[item.asname or item.name] = item.name

    def visit_ImportFrom(self, node):
        for item in node.names:
            self.aliases[item.asname or item.name] = f"{node.module}.{item.name}"

    def resolve(self, node):
        if isinstance(node, ast.Name):
            return self.aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return self.resolve(node.value) + "." + node.attr
        return ""

    def python_path(self, node):
        if isinstance(node, ast.Name):
            return self.paths.get(node.id)
        if isinstance(node, ast.Attribute) and node.attr == "__file__":
            return ast.unparse(node)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value if node.value.endswith(".py") else None
        if isinstance(node, ast.BinOp):
            if self.python_path(node.right):
                return ast.unparse(node)
        if isinstance(node, ast.Call) and node.args:
            if self.resolve(node.func).split(".")[-1] in {"Path", "joinpath", "glob", "rglob"}:
                return self.python_path(node.args[-1])
        return None

    def origins(self, node):
        if isinstance(node, ast.Name):
            return self.sources.get(node.id, set())
        if isinstance(node, ast.Call):
            name = self.resolve(node.func)
            if name == "ast.parse":
                return set()
            if name in self.structural and node.args:
                return set().union(*(self.origins(arg) for arg in [*node.args[1:], *node.keywords]))
            if name == "inspect.getsource":
                return {"getsource " + ast.unparse(node)}
            if node.args and (name in self.readers or name == "pathlib.Path.read_text"):
                path = self.python_path(node.args[0])
                return {"read_text " + path} if path else set()
            if isinstance(node.func, ast.Attribute) and node.func.attr == "read_text":
                path = self.python_path(node.func.value)
                return {"read_text " + path} if path else set()
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            saved = self.paths.copy()
            for generator in node.generators:
                self.bind_path(generator.target, generator.iter)
            result = self.child_origins(node)
            self.paths = saved
            return result
        return self.child_origins(node)

    def child_origins(self, node):
        result = set()
        for child in ast.iter_child_nodes(node):
            result.update(self.origins(child))
        return result

    def bind_path(self, target, expr):
        if isinstance(target, ast.Name):
            path = self.python_path(expr)
            if isinstance(expr, (ast.Tuple, ast.List)) and any(self.python_path(e) for e in expr.elts):
                path = ast.unparse(expr)
            self.paths[target.id] = path

    def visit_Assign(self, node):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if node.value is None:
            return
        origins = self.origins(node.value)
        for target in targets:
            if isinstance(target, ast.Name):
                self.bind_path(target, node.value)
                self.sources[target.id] = origins
                self.aliases[target.id] = self.resolve(node.value)
                if isinstance(node.value, ast.Attribute) and node.value.attr == "read_text":
                    path = self.python_path(node.value.value)
                    if path:
                        self.sources[target.id] = {"read_text " + path}

    visit_AnnAssign = visit_Assign

    def visit_For(self, node):
        self.bind_path(node.target, node.iter)
        if isinstance(node.target, ast.Name):
            self.sources[node.target.id] = self.origins(node.iter)
        self.generic_visit(node)

    def visit_Assert(self, node):
        origins = self.origins(node.test)
        if origins:
            test = self.path + "::" + ".".join(self.scope)
            key = test, tuple(sorted(origins)), ast.dump(node.test)
            self.hits.append((key, node.lineno))


def inventory(files):
    hits = {}
    for path, data in files:
        tree = ast.parse(data, filename=path)
        if b"getsource" not in data and b"read_text" not in data:
            continue
        scanner = Scanner(path)
        scanner.visit(tree)
        for key, line in scanner.hits:
            hits.setdefault(key, []).append(line)
    return hits


def base_files(root, ref):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit, "tests"))) as archive:
        for member in archive:
            if member.isfile() and member.name.endswith(".py"):
                yield member.name, archive.extractfile(member).read()


def current_files(root):
    def fail(error):
        raise error

    for folder, _, names in (root / "tests").walk(on_error=fail):
        for name in sorted(names):
            if name.endswith(".py"):
                path = folder / name
                yield path.relative_to(root).as_posix(), path.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--base", help="trusted base commit")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if not args.base and not args.list:
        parser.error("provide --base or --list")
    try:
        hits = inventory(current_files(args.root))
        base = inventory(base_files(args.root, args.base)) if args.base else hits
    except (OSError, ValueError, SyntaxError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"Cannot inspect tests: {error}")
        return 2
    locations = {}
    additions = []
    for key, lines in hits.items():
        test, origins, _ = key
        location = locations.setdefault(test, {})
        for origin in origins:
            location.setdefault(origin.split()[0], set()).update(lines)
        for line in lines[len(base.get(key, ())):]:
            additions.append(f"NEW {test}:{line} {' | '.join(origins)}")

    helpers = {name for name in locations if not name.rsplit("::", 1)[1].split(".")[-1].startswith("test")}
    print(f"Implementation tests: {len(locations.keys() - helpers - CONTRACTS)}, "
          f"contracts: {len(locations.keys() & CONTRACTS)}, helpers: {len(helpers)}, "
          f"assertions: {sum(map(len, hits.values()))}")
    if args.list:
        for name, rules in sorted(locations.items()):
            kind = "contract" if name in CONTRACTS else "helper" if name in helpers else "implementation"
            for rule, lines in sorted(rules.items()):
                print(kind, name, rule, ",".join(map(str, sorted(lines))))
    for addition in sorted(additions):
        print(addition)
    return int(bool(additions))


if __name__ == "__main__":
    raise SystemExit(main())
