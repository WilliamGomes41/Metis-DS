"""Opt-in file-level parallelism for combined local proof. No change to CI selection."""
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts.agent_proof import junit_identity
from scripts.ci_test_shards import distribute

TIMINGS = Path(__file__).resolve().parents[1] / "config/test-suite-timings.json"


def module(target):
    return target.partition("::")[0]


def eligible(paths, report, routes):
    workers = os.environ.get("METIS_LOCAL_WORKERS")
    modules = {module(p) for p in paths}
    return (workers in {"3", "4"}
            and "METIS_LOCAL_DEADLINE" in os.environ and report is not None
            and not routes and os.environ.get("METIS_MEASURE_OVERLAP") != "1"
            and len(modules) >= int(workers)
            and (workers == "4" or all("::" not in p for p in paths))
            and all(p.endswith(".py") and not Path(p).name.startswith("test_browser")
                    for p in modules))


def covers_once(paths, nodes):
    # A selector may cover a module, class, parametrized function or exact case.
    def matches(target, node):
        if "[" in target:
            return node == target
        return (node == target or node.startswith(target + "::")
                or ("::" in target and node.startswith(target + "[")))

    seen = set()
    for node in nodes:
        selectors = [p for p in paths if matches(p, node)]
        if len(selectors) != 1:
            return False
        seen.add(selectors[0])
    return len(seen) == len(paths)


def collect(paths, directory):
    plan = directory / "plan.json"
    subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-qq",
                    "-p", "scripts.check_move_tests", "--metis-local-plan", str(plan),
                    *paths], check=True, stdout=subprocess.DEVNULL)
    data = json.loads(plan.read_text())
    nodes = data["nodes"]
    if (len(set(nodes)) != len(nodes) or len(set(paths)) != len(paths)
            or len(data["context"]) != 3 or not all(data["context"])
            or not covers_once(paths, nodes)):
        raise ValueError("Incomplete or duplicate local test collection")
    return data


def verify_identities(suite, expected, context):
    """Match unflattened IDs to the original collection and the actual JUnit names."""
    remaining = set(expected)
    for case in suite.findall("testcase"):
        prop, = case.findall("./properties/property[@name='metis_overlap']")
        node, count, *actual = json.loads(prop.attrib["value"])
        if (node not in remaining or count != len(expected) or actual != context
                or junit_identity(node) != (case.get("classname"), case.get("name"))):
            raise ValueError("Inconsistent local test evidence")
        remaining.remove(node)
    if remaining:
        raise ValueError("Missing local test evidence")


def run(paths, report, run_serial, check_budget, characterization):
    deadline = float(os.environ["METIS_LOCAL_DEADLINE"])
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        plan = collect(paths, directory)
        # Apply the budget to the original parameterized collection, before partitioning.
        check_budget(len(plan["nodes"]), plan["browsers"], deadline - time.monotonic(),
                     os.environ.get("METIS_LOCAL_RISK", ""), characterization=characterization)
        # A browser marker discovered during collection keeps one process, but
        # the report must still account for every node we have already seen.
        groups = [paths]
        if not plan["browsers"]:
            timings = json.loads(TIMINGS.read_text())["file_seconds"]
            workers = int(os.environ["METIS_LOCAL_WORKERS"])
            assignment = distribute({module(p) for p in paths}, timings, workers)
            groups = [[path for path in paths if assignment[module(path)] == i] for i in range(workers)]
        if not all(groups) or sorted(p for group in groups for p in group) != sorted(paths):
            raise ValueError("Incomplete local test partition")
        print(f"Local proof: {len(plan['nodes'])} tests in {len(groups)} group(s)", flush=True)
        files = [directory / f"group-{i}.xml" for i in range(len(groups))]
        # Keep every child in the process group owned by bounded(). No new deadline.
        with ThreadPoolExecutor(max_workers=len(groups)) as pool:
            jobs = [pool.submit(run_serial, group, file, isolated_cache=True)
                    for group, file in zip(groups, files, strict=True)]
            if any(job.result() for job in jobs):
                return 1
        combined = ET.Element("testsuites")
        for group, file in zip(groups, files, strict=True):
            suite, = ET.parse(file).getroot()
            modules = {module(p) for p in group}
            expected = {node for node in plan["nodes"] if module(node) in modules}
            verify_identities(suite, expected, plan["context"])
            combined.append(suite)
        if time.monotonic() >= deadline:
            raise TimeoutError("Local verification exceeded its deadline. No proof.")
        with report.open("xb") as target:
            ET.ElementTree(combined).write(target, encoding="utf-8")
    return 0
