"""Compare the two production consoles with the PR base, in separate interpreters."""
import argparse
from collections import defaultdict
from functools import partialmethod
import importlib
import inspect
import io
import json
from pathlib import Path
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
            before = measure(tmp)
    after = measure(Path.cwd())
    errors = []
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
