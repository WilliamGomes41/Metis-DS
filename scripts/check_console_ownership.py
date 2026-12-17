"""Compare the two production consoles with the PR base, in separate interpreters."""
import argparse
import ast
from collections import Counter, defaultdict
from functools import partialmethod
import importlib
import inspect
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

CONSOLES = {
    "Azure": "FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole",
    "Durable": "FastBadgePostgresCompleteWorkflowDurablePublicationConsole",
}
CRITICAL = (
    "correct_object", "review_object", "batch_review_normal_risk", "submit_review_resolution",
    "_correct_source_bound_object", "_correct_object_revision", "_apply_review_submission",
    "_review_with_repair_gate", "_review_with_follow_up", "_apply_review_decision",
    "_submit_review_resolution", "object_review_bindings", "_require_review_store_configured",
    "_require_role", "_require_mutable_working_revision", "_disposition_conflicts",
    "consider_publish", "publication_readiness", "technical_publication_readiness",
    "_read_publication_readiness", "publish", "_publish_locked", "_verify_publication_sources",
)


# Only the named operations own these tables. Borrowing a connection by
# itself is valid and does not transfer ownership of the SQL on it.
ANNOTATION_COMMANDS = {
    "src/vorming/human_annotation_v1.py": {"pin_source", "save"},
    "src/vorming/human_annotation_build_v1.py": {"finalize"},
}
ANNOTATION_READERS = {
    "src/vorming/human_annotation_records_v1.py": {"owns_source", "read_set", "read_heads"},
    "src/workflows/formation_recovery_v1.py": {"_validate_annotations"},
    "src/vorming/human_annotation_recovery_v1.py": {"_stale_target"},
}
BINDING_OWNERS = {
    "src/operations_console_v1.py": {"OperationsConsole.__init__"},
    "src/review/review_command_state_v1.py": {"ReviewChangeSet.__init__", "ReviewChangeSet.savepoint", "ReviewChangeSet.stage"},
    "src/workflows/workflow_review_cutover_v1.py": {
        "_PostgresWorkflowReviewMixin._refresh_review_runtime", "_PostgresWorkflowReviewMixin._save_bindings",
        "_PostgresWorkflowReviewMixin._reload_store_locked", "_PostgresWorkflowReviewMixin._refresh_runtime_in_command",
        "_PostgresWorkflowReviewMixin._commit_prepared_store.write_document_state",
    },
    "src/workflows/workflow_documents_cutover_v1.py": {"_PostgresWorkflowDocumentsMixin._write_prepared_document_bundle"},
}
MUTATORS = {"update", "pop", "popitem", "clear", "setdefault", "append", "extend",
            "insert", "remove", "sort", "reverse", "__setitem__", "__delitem__"}


def binding_receiver(node):
    while isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute) and node.attr == "_bindings":
        return node.value


class ExternalAccess(ast.NodeVisitor):
    def __init__(self, path, findings):
        self.path = path
        self.findings = findings
        self.scope = []

    def visit_ClassDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef

    def record(self, kind, node):
        # Retain the complete operation (including receiver and arguments)
        # for comparison. Do not print SQL or literal values in diagnostics.
        self.findings[self.path, ".".join(self.scope), kind, ast.dump(node)] += 1

    def write(self, target, node):
        if isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self.write(element, node)
            return
        receiver = binding_receiver(target)
        if receiver is None:
            return
        if (isinstance(receiver, ast.Name) and receiver.id == "self"
                and ".".join(self.scope) in BINDING_OWNERS.get(self.path, ())):
            return
        self.record("_bindings", node)

    def visit_Assign(self, node):
        for target in node.targets:
            self.write(target, node)
        self.generic_visit(node)

    visit_Delete = visit_Assign

    def visit_AugAssign(self, node):
        self.write(node.target, node)
        self.generic_visit(node)

    visit_AnnAssign = visit_AugAssign

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in MUTATORS:
                self.write(node.func.value, node)
            if node.func.attr in {"execute", "executemany"}:
                query = node.args[0] if node.args else next(
                    (kw.value for kw in node.keywords if kw.arg == "query"), None
                )
                if isinstance(query, ast.Constant) and isinstance(query.value, str):
                    self.sql(node, query.value.lower().replace('"', ''))
        self.generic_visit(node)

    def sql(self, node, sql):
        if not re.search(r"\bworkflow\s*\.\s*annotation_sets\b", sql):
            return
        operation = ".".join(self.scope)
        if operation in ANNOTATION_COMMANDS.get(self.path, ()):
            return
        if (operation in ANNOTATION_READERS.get(self.path, ())
                and re.match(r"\s*select\b", sql) and ";" not in sql):
            return
        self.record("workflow.annotation_sets", node)


def external_access(root):
    findings = Counter()
    for path in sorted((root / "src").rglob("*.py")):
        code = path.read_bytes()
        if b"_bindings" in code or b"annotation_sets" in code.lower():
            ExternalAccess(path.relative_to(root).as_posix(), findings).visit(ast.parse(code, filename=str(path)))
    return findings


def inventory(console):
    chain = [cls for cls in console.__mro__ if cls is not object]
    methods = defaultdict(list)
    functions = defaultdict(int)
    names = []
    for cls in chain:
        owner = f"{cls.__module__}.{cls.__qualname__}"
        names.append(owner)
        for name, value in vars(cls).items():
            if inspect.isfunction(value):
                functions[name] += 1
            elif not isinstance(value, (staticmethod, classmethod, partialmethod)):
                if name in CRITICAL:
                    raise TypeError(f"{owner}.{name} shadows a critical method")
                continue
            methods[name].append(owner)
    return {"mro": names, "methods": dict(methods),
            "function_overlaps": sum(n > 1 for n in functions.values())}


def violations(before, after):
    if len(after["mro"]) > len(before["mro"]):
        yield f'MRO depth {len(before["mro"])} -> {len(after["mro"])}'
    for name in sorted(set(after["methods"]) | set(CRITICAL)):
        old = before["methods"].get(name, [])
        new = after["methods"].get(name, [])
        if name in CRITICAL and (not new or old[:1] != new[:1]):
            yield f"{name}: critical owner {old[:1]} -> {new[:1]}"
        # Deleting a redundant implementation is fine. Never trade one
        # overlap for another or silently reorder the remaining owners.
        if len(new) > 1 and (len(new) > len(old) or new != [owner for owner in old if owner in new]):
            yield f"{name}: implementation order {old} -> {new}"


def snapshot(root):
    sys.path.insert(0, str(root))
    module = importlib.import_module("src.workflows.workflow_badge_counts_postgres_v1")
    if not Path(module.__file__).resolve().is_relative_to(root / "src"):
        raise RuntimeError(f"Console imported outside {root}")
    return {key: inventory(getattr(module, name)) for key, name in CONSOLES.items()}


def measure(root):
    output = subprocess.check_output(
        [sys.executable, "-I", Path(__file__).resolve(), "--snapshot"], cwd=root, text=True
    )
    return json.loads(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="trusted Git commit, e.g. origin/main")
    parser.add_argument("--snapshot", action="store_true", help="emit full JSON inventory")
    args = parser.parse_args()
    if args.snapshot:
        print(json.dumps(snapshot(Path.cwd()), sort_keys=True))
        return 0
    before = None
    if args.base:
        with tempfile.TemporaryDirectory() as tmp:
            archive = subprocess.check_output(["git", "archive", args.base, "src"])
            with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                files.extractall(tmp, filter="data")
            baseline = external_access(Path(tmp))
            before = measure(tmp)
    errors = []
    if args.base:
        growth = external_access(Path.cwd()) - baseline
        for (path, scope, kind, _), count in growth.items():
            errors.append(f"{path}:{scope} new external access to {kind} (+{count})")
    after = measure(Path.cwd())
    for key in CONSOLES:
        info = after[key]
        methods = info["methods"]
        print(f'{key}: depth={len(info["mro"])} function overlaps={info["function_overlaps"]} '
              f'overlaps including descriptors={sum(len(v) > 1 for v in methods.values())} '
              f'constructors={len(methods["__init__"])}')
        for name in sorted(set(CRITICAL) | {k for k, v in methods.items() if len(v) > 1}):
            owners = methods.get(name, [])
            print(f"  {name} ({len(owners)}): " + " -> ".join(owners))
        if before is not None:
            errors.extend(f"{key}: {error}" for error in violations(before[key], info))
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
