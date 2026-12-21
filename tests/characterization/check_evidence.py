"""Check CI characterization evidence against coverage_baseline.json.

Usage:
  python tests/characterization/check_evidence.py coverage <coverage.json>
  python tests/characterization/check_evidence.py mutation review <exitcode> <junit.xml>

coverage: all scoped modules must match their source and exact statement and
branch evidence. See REPORT.md for deliberate remeasurement.
mutation: pytest MUST exit 1 with zero errors/skips, and the set of red cases
MUST equal the recorded `<name>-mutation` run.
"""
import ast
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BASELINE_PATH = HERE / "coverage_baseline.json"


def baseline():
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def _fail(message):
    print(f"::error::{message}")
    return 1


MODULES = (
    "src/operations_console_v1.py",
    "src/operations_console_app.py",
    "src/console/insight_routes.py",
    "src/console/origin_policy.py",
    "src/review/review_room_ui_v1.py",
    "src/review/review_index_ui_v1.py",
    "src/review/review_inventory_ui_v1.py",
    "src/review/first_review_card_ui_v1.py",
    "src/review/second_review_ui_v1.py",
    "src/review/review_source_context_ui_v1.py",
    "src/review/proportionate_review_v1.py",
    "src/review/review_workboard_v1.py",
    "src/vorming/source_selection_ui_v1.py",
)


def source_identity(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return hashlib.sha256(ast.dump(tree).encode()).hexdigest()


def measure(report_path):
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    files = report["files"]
    if not files or report["meta"]["branch_coverage"] is not True:
        raise ValueError("empty report or missing --branch measurement")
    modules = {}
    for name in MODULES:
        if name not in files:
            raise ValueError(f"{name} missing from coverage report")
        data = files[name]
        evidence = {"ast_sha256": source_identity(ROOT / name)}
        for field in ("executed_lines", "missing_lines", "executed_branches", "missing_branches"):
            if not isinstance(data.get(field), list):
                raise ValueError(f"{name} missing {field} (run with --branch)")
            if field == "executed_lines" and not data[field]:
                raise ValueError(f"{name} has no {field}")
            # Keep exact positions reviewable without thousands of JSON array lines.
            evidence[field] = " ".join(
                f"{v[0]}:{v[1]}" if field.endswith("branches") else str(v)
                for v in sorted(data[field])
            )
        modules[name] = evidence
    return modules


def check_coverage(report_path):
    try:
        actual = measure(report_path)
        reference = baseline()
        expected = reference["modules"]
        if set(expected) != set(MODULES):
            raise ValueError("coverage baseline scope differs from expected modules")
        for name, evidence in actual.items():
            for field, value in evidence.items():
                if value != expected[name].get(field):
                    raise ValueError(f"{name} {field} differs from baseline {reference['base']}")
            print(f"{name}: {len(evidence['executed_lines'].split())} executed lines, "
                  f"{len(evidence['executed_branches'].split())} executed branches")
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        return _fail(f"Invalid coverage evidence: {exc}. See tests/characterization/REPORT.md "
                     "to remeasure and review the baseline.")
    return 0


def check_mutation(name, exit_code, junit_path):
    expected = baseline()["runs"][f"{name}-mutation"]
    if int(exit_code) != 1:
        return _fail(f"{name} mutation: pytest exit code {exit_code}, expected 1")
    root = ET.parse(junit_path).getroot()
    cases = list(root.iter("testcase"))
    red, errors, skipped = set(), 0, 0
    for case in cases:
        if case.find("error") is not None:
            errors += 1
        if case.find("skipped") is not None:
            skipped += 1
        if case.find("failure") is not None:
            red.add(case.get("classname") + "::" + case.get("name"))
    if errors or skipped:
        return _fail(f"{name} mutation: {errors} errors, {skipped} skipped; expected 0")
    if len(cases) != expected["tests"] or red != set(expected["failed_cases"]):
        return _fail(f"{name} mutation: {len(red)}/{len(cases)} red, expected "
                     f"{expected['failures']}/{expected['tests']} with the recorded cases")
    print(f"{name} mutation: {len(red)}/{len(cases)} red as recorded, exit code 1")
    return 0


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode == "sources":
        print(",".join(name[:-3].replace("/", ".") for name in MODULES))
    elif mode == "reference":
        report_path, commit = args
        print(json.dumps({"base": commit, "modules": measure(report_path), "runs": baseline()["runs"]}, indent=2))
    else:
        sys.exit(check_coverage(*args) if mode == "coverage" else check_mutation(*args))
