"""One Linear assignment, one immutable test map, one checked branch update."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from scripts import linear_github_sync as sync
from scripts.compare_suite import read_suite
from scripts.ci_move_proof import check_revision

ASSIGNMENT = """query AgentAssignment($id: String!) {
  issue(id: $id) { id identifier description team { id } project { id }
    state { type } assignee { id } archivedAt }
}"""
UPDATE = """mutation RegisterProof($id: String!, $description: String!) {
  issueUpdate(id: $id, input: {description: $description}) { success }
}"""
TASK = re.compile(r"^([ \t]*[-*] \[)([ xX])\]\s+(.+)$")
# Inline code closes with a backtick run of exactly the opening length.
INLINE_CODE = re.compile(r"(?<![\\`])(?:\\\\)*(`+)(?!`).*?(?<!`)\1(?!`)")
MAP = "docs/change-contracts/{}-agent-proof.json"
BLOCKED = {"needs-info", "needs-triage", "ready-for-human", "wontfix"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate proof field")
    return result


def read_json(raw):
    return json.loads(raw, object_pairs_hook=unique)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def criteria(description):
    rows = []
    for number, line in enumerate(description.splitlines(), 1):
        task = TASK.match(line)
        if task:
            label = re.match(r"AC[0-9]+\b", task[3])
            if label:
                expected = f"AC{len(rows) + 1}"
                require(label[0] == expected, f"line {number}: {label[0]} expected {expected}")
            rows.append(task[3])
        elif rows and line.startswith(("  ", "\t")) and line.strip():
            rows[-1] += " " + line.strip()
    require(rows, "No Linear acceptance criteria")
    for i, row in enumerate(rows, 1):
        # Inspect markup only. Keep the original text, including code, in the hash.
        prose = INLINE_CODE.sub(" ", row)
        require(not re.search(r"<issue\s+[^>]*/>", prose),
                f"AC{i}: use inline code for the issue identifier and move the link to context")
    # Hash rather than publish the Linear text. A reordered or edited row needs a new map.
    hashes = {}
    for i, row in enumerate(rows, 1):
        normalized = " ".join(row.split())
        digest = hashlib.sha256(normalized.encode()).hexdigest()
        # Opt-in only. Keep the existing hash format for ordinary criteria.
        _, marker, evidence = normalized.rpartition(" | bewijs: ")
        if marker:
            digest += ":" + hashlib.sha256(evidence.casefold().encode()).hexdigest()
        hashes[f"AC{i}"] = digest
    return hashes


def assignment(linear, registration):
    labels = {label["name"] for label in registration["labels"]}
    require(registration["state"] == "open" and "ready-for-agent" in labels
            and not labels & BLOCKED and not any(s.startswith("wayfinder:") for s in labels),
            "GitHub registration is not ready")
    require(linear["team"]["id"] == sync.TEAM_ID and linear["project"] and linear["project"]["id"]
            and not linear["archivedAt"] and linear["state"]["type"] == "started"
            and linear["assignee"] and linear["assignee"]["id"], "Missing active, assigned MET project")
    description = linear["description"]
    hashes = criteria(description)
    bindings = {}
    locations = {}
    rows = []
    for number, line in enumerate(description.splitlines(), 1):
        if TASK.match(line):
            rows.append(number)
        match = re.fullmatch(r"(AC[0-9]+) = (.*)", line)
        if match:
            key, node = match.groups()
            require(key in hashes, f"line {number}: {key} unknown criterion")
            require(key not in bindings, f"line {number}: {key} duplicate mapping")
            bindings[key] = node
            locations[key] = number
    for key, number in zip(hashes, rows):
        require(key in bindings, f"line {number}: {key} missing test mapping")
    plan = {"linear": linear["identifier"], "github": registration["number"],
            "tests": {k: bindings[k] for k in hashes if bindings[k] != "after-deploy"},
            "after_deploy": {k: "open" for k in hashes if bindings[k] == "after-deploy"},
            "project": linear["project"]["id"], "criteria": hashes}
    validate_map(plan, plan, locations=locations)
    return plan


def live_issue(api, identifier):
    require(re.fullmatch(r"MET-[1-9]\d*", identifier), "Expected one MET issue")
    github = sync.GitHub(api)
    bindings = sync.issue_bindings(sync.load_bindings(), github, identifier)
    require(len(bindings) == 1, "Missing or ambiguous issue registration")
    registration = github.issue(bindings[0].github_issue)
    row = api.linear(ASSIGNMENT, {"id": identifier})["issue"]
    require(row["identifier"] == identifier, "Wrong Linear issue")
    return row, assignment(row, registration)


def live(api, identifier):
    return live_issue(api, identifier)[1]


def register_verified(api, expected):
    def read():
        row, current = live_issue(api, expected["linear"])
        require(current == expected, "Assignment changed during verification")
        return row

    row = read()
    lines = row["description"].splitlines(keepends=True)
    index = 0
    for pos, line in enumerate(lines):
        match = TASK.match(line)
        if not match:
            continue
        index += 1
        key = f"AC{index}"
        if key in expected["after_deploy"]:
            require(match[2] == " ", f"{key}: deployment observation must remain open")
        elif match[2] == " ":
            lines[pos] = line[:match.start(2)] + "x" + line[match.end(2):]
    description = "".join(lines)
    if description != row["description"]:
        result = api.linear(UPDATE, {"id": row["id"], "description": description})
        require(result["issueUpdate"]["success"] is True, "Linear update failed")
    confirmed = read()
    # Linear normalizes checked tasks to [X]. Ignore only the marker's case.
    def normalized(text):
        return re.sub(r"^([ \t]*[-*] \[)X(?=\]\s)", r"\1x", text, flags=re.M)

    require(confirmed["id"] == row["id"] and normalized(confirmed["description"]) == normalized(description),
            "Linear did not confirm verified criteria")
    return sorted(expected["tests"])


MAP_FIELDS = {"linear", "github", "project", "criteria", "tests", "after_deploy"}


class MapMismatch(ValueError):
    """Keep tracker and PR values out of the public status."""

    def __init__(self, plan, expected):
        self.public_message = self._describe(plan, expected)
        super().__init__("Assignment or criteria changed: " + self.public_message)

    @staticmethod
    def _describe(plan, expected):
        invalid = "Ongeldige toetslijst"
        if not isinstance(plan, dict) or plan.keys() != MAP_FIELDS or expected.keys() != MAP_FIELDS:
            return invalid
        for field, message in (("linear", "Linear-opdracht gewijzigd"),
                               ("github", "GitHub-registratie gewijzigd"),
                               ("project", "Project gewijzigd")):
            if plan[field] != expected[field]:
                return message
        for field, message in (("criteria", "Criterium gewijzigd"),
                               ("tests", "Testkoppeling gewijzigd"),
                               ("after_deploy", "Controle na uitrol gewijzigd")):
            actual, wanted = plan[field], expected[field]
            if not isinstance(actual, dict) or actual.keys() != wanted.keys():
                return invalid
            for key, value in wanted.items():
                if actual[key] != value:
                    if not re.fullmatch(r"AC[1-9][0-9]{0,8}", key) or key not in expected["criteria"]:
                        return invalid
                    return f"{message} ({key})"
        return invalid


def validate_map(plan, expected, *, locations=None):
    if not isinstance(plan, dict) or plan.keys() != MAP_FIELDS or plan != expected:
        raise MapMismatch(plan, expected)
    tests, later = plan["tests"], plan["after_deploy"]
    require(isinstance(tests, dict) and isinstance(later, dict)
            and tests.keys().isdisjoint(later)
            and tests.keys() | later.keys() == expected["criteria"].keys(), "Incomplete criterion map")
    require(all(note == "open" for note in later.values()),
            "Missing post-deploy observation")
    require(tests, "No local acceptance test mapped")
    seen = {}
    for key, node in tests.items():
        where = f"line {locations[key]}: {key}" if locations else key
        require(isinstance(node, str) and re.fullmatch(
            r"tests/(?:\w+/)*test_\w+\.py::(?:\w+::)*test_\w+(?:\[.+\])?", node),
            f"{where} expected concrete pytest node ID or after-deploy")
        seen.setdefault(node, []).append(key)
    for keys in seen.values():
        if len(keys) < 2:
            continue
        evidence = set()
        for key in keys:
            digest = plan["criteria"][key]
            duplicate = keys[1] if key == keys[0] else key
            where = f"line {locations[duplicate]}: {duplicate}" if locations else duplicate
            require(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}:[a-f0-9]{64}", digest),
                    f"{where} duplicate test for {keys[0]}: {key} requires ' | bewijs: ' with a specific assertion")
            check = digest.split(":")[1]
            require(check not in evidence, f"{key}: repeated assertion for shared test")
            evidence.add(check)
    return tests


def require_passes(tests, status):
    for criterion, node in tests.items():
        require(status.get(node) == "passed", f"{criterion}: missing, skipped or failed test")


def junit_identity(node):
    parts = node.partition("[")[0].split("::")
    module = parts[0].removesuffix(".py").replace("/", ".")
    return ".".join([module, *parts[1:-1]]), node.split("::", len(parts) - 1)[-1]


def local_results(path, tests):
    # Match exact pytest identities, including the class and parametrization.
    cases = {}
    for case in ET.parse(path).iter("testcase"):
        skipped = case.find("skipped")
        if skipped is not None and "postgres" in ET.tostring(case, encoding="unicode").lower():
            # The lean suite collects the separate docling-acceptance job too.
            # Only its explicit opt-in marker is expected here. It cannot satisfy an AC below.
            separate_pdf = (case.get("classname") == "tests.test_docling_real_pdf"
                            and os.environ.get("METIS_DOCLING_REAL_ACCEPTANCE") != "1"
                            and skipped.get("type") == "pytest.skip"
                            and skipped.get("message") == (
                                "Real Docling/models acceptance environment required; not proven by unit tests"))
            require(separate_pdf, "PostgreSQL evidence skipped")
        key = case.get("classname"), case.get("name")
        cases.setdefault(key, []).append(case)
    passed = {}
    for node in tests.values():
        rows = cases.get(junit_identity(node), [])
        if len(rows) == 1 and not any(rows[0].find(x) is not None for x in ("skipped", "failure", "error")):
            passed[node] = "passed"
    require_passes(tests, passed)


def snapshot(head, base):
    require(git("rev-parse", "HEAD") == head and not git("status", "--porcelain"),
            "HEAD changed or uncommitted files present")
    require(git("rev-parse", "origin/main") == base and git("merge-base", head, base) == base
            and git("ls-remote", "--exit-code", "origin", "refs/heads/main").split()[0] == base,
            "Stale base. Fetch and update the branch first")


def target(lines, branch, head):
    require(len(lines) == 1 and branch and branch != "main", "Expected one work branch")
    source, oid, destination, _ = lines[0].split()
    require(source == destination == "refs/heads/" + branch and oid == head,
            "Push must match the checked branch and commit")


def overlap_phase(path):
    root = ET.parse(path).getroot()
    if root.tag != "testsuites" or len(root) != 1:
        return None
    suite = root.find("testsuite")
    if suite is None or any(suite.get(k) != "0" for k in ("errors", "failures", "skipped")):
        return None
    cases = suite.findall("testcase")
    subtests = suite.findall("./testcase/properties/property[@name='metis_subtest']")
    if suite.get("tests") != str(len(cases) + len(subtests)):
        return None
    seconds = float(suite.attrib["time"])
    if not cases or not math.isfinite(seconds) or seconds < 0:
        return None
    nodes = set()
    contexts = set()
    for case in cases:
        if any(case.find(tag) is not None for tag in ("error", "failure", "skipped")):
            return None
        prop, = case.findall("./properties/property[@name='metis_overlap']")
        node, count, head, base, environment = json.loads(prop.attrib["value"])
        if not isinstance(node, str) or not node or node in nodes or count != len(cases):
            return None
        if not all(isinstance(value, str) and value for value in (head, base, environment)):
            return None
        nodes.add(node)
        contexts.add((head, base, environment))
    context, = contexts
    return context, nodes, seconds


def compare_overlap(directory, head, base, tests):
    try:
        move = overlap_phase(Path(directory) / "move.xml")
        mapped = overlap_phase(Path(directory) / "acceptance.xml")
    except (OSError, ET.ParseError, KeyError, TypeError, ValueError):
        return {"status": "incomplete"}
    if not move or not mapped or mapped[1] != set(tests.values()):
        return {"status": "incomplete"}
    if move[0] != mapped[0] or mapped[0][:2] != (head, base):
        return {"status": "incomparable"}
    shared = move[1] & mapped[1]
    return {
        "status": "complete", "executions": len(move[1]) + len(mapped[1]),
        "unique": len(move[1] | mapped[1]), "repetitions": len(shared),
        "shared": sorted(shared),
        "move": {"seconds": move[2], "only": sorted(move[1] - shared)},
        "mapped": {"seconds": mapped[2], "only": sorted(mapped[1] - shared)},
    }


def verify_local(tests, base, measure_head=None, *, report=None):
    # Without positional arguments pytest would collect the full CI suite.
    require(tests, "No local acceptance tests selected")
    commands = [
        ["-I", "scripts/verify_local_imports.py", "--base", base],
        ["scripts/repository_preflight.py"],
        ["scripts/release_control_preflight.py", "--base", base],
        ["-m", "compileall", "-q", "src", "tests"],
        ["scripts/check_architecture_boundaries.py"],
        ["-m", "pytest", "-q", "tests/test_architecture_invariants.py"],
    ]
    if report is not None:
        from scripts.check_move_tests import bounded, local_seconds, move_command
        deadline = time.monotonic() + local_seconds()
        for command in commands:
            bounded([sys.executable, *command], deadline)
        bounded(move_command(["--base", base, "--overlap", str(report), "--mapped", *dict.fromkeys(tests.values())]), deadline)
        local_results(report, tests)
        require(time.monotonic() <= deadline, "Local verification exceeded its deadline")
        return
    for command in commands:
        subprocess.run([sys.executable, *command], check=True)
    move = [sys.executable, "scripts/check_move_tests.py", "--base", base]
    if not measure_head:
        subprocess.run(move, check=True)
        verify_mapped(tests)
        return
    with tempfile.TemporaryDirectory() as tmp:
        result = {"status": "incomplete"}
        try:
            subprocess.run([*move, "--overlap", str(Path(tmp) / "move.xml")], check=True)
            verify_mapped(tests, overlap=tmp)
            result = compare_overlap(tmp, measure_head, base, tests)
        finally:
            print("Local push overlap", json.dumps(result, sort_keys=True))


def verify_mapped(tests, *, overlap=None):
    require(tests, "No local acceptance tests selected")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(overlap or tmp) / "acceptance.xml"
        plugin = ["-p", "scripts.pytest_overlap"] if overlap else []
        subprocess.run([sys.executable, "-m", "pytest", "-q", f"--junitxml={report}",
                        *plugin, *dict.fromkeys(tests.values())], check=True)
        local_results(report, tests)


def assignment_path():
    return Path(git("rev-parse", "--absolute-git-dir")) / "metis-assignment.json"


def probe_marker(remote, url, data):
    payload = f"{remote}\0{url}\0{data}".encode()
    return "metis-pre-push:" + hashlib.sha256(payload).hexdigest()


def verify_hook():
    hook = Path(git("rev-parse", "--git-path", "hooks/pre-push")).absolute()
    require(hook.is_file() and os.access(hook, os.X_OK), "Enable .githooks/pre-push")
    # Probe the hook Git selects, even when it lives at the expected path.
    ref = "refs/heads/metis-probe-" + os.urandom(16).hex()
    data = f"{ref} {git('rev-parse', 'HEAD')} {ref} {'0' * 40}\n"
    env = {k: v for k, v in os.environ.items()
           if k not in ("GH_TOKEN", "GITHUB_TOKEN", "LINEAR_API_KEY")}
    result = subprocess.run([str(hook), "origin", sync.REPO_URL], input=data, text=True,
                            capture_output=True, timeout=30, env={**env, "METIS_HOOK_PROBE": "1"})
    require(result.returncode > 0 and
            probe_marker("origin", sync.REPO_URL, data) in result.stderr.splitlines(),
            "Chain .githooks/pre-push with arguments, stdin and failure propagation")


def local_context(record, report, *, hook_path=None):
    from importlib.metadata import distributions
    # Git supplies transient hook variables. Keep the actual test configuration.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in {"_", "PWD", "OLDPWD", "SHLVL", "PS1", "COLUMNS", "LINES"}}
    if hook_path is not None:
        env["PATH"] = hook_path
    packages = sorted((d.name or "", d.version or "") for d in distributions())
    inputs = [record, sys.executable, sys.version, str(Path.cwd()), packages, env,
              hashlib.sha256(report.read_bytes()).hexdigest()]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def verify_receipt(record, report):
    unsigned = dict(record)
    digest = unsigned.pop("verification", None)
    message = "Missing proof or changed local environment. Repeat prepare"
    require(report.is_file() and digest, message)
    if digest != local_context(unsigned, report):
        # Git prepends its exec directory when invoking hooks. Only accept
        # that single extra entry, preserving the original search order.
        first, separator, rest = os.environ.get("PATH", "").partition(os.pathsep)
        require(separator and first == git("--exec-path")
                and digest == local_context(unsigned, report, hook_path=rest), message)
    local_results(report, record["assignment"]["tests"])


def prepare_local(tests, base, report):
    require(not any(os.environ.get(key) for key in ("LINEAR_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")),
            "Run tests in a credential-free checkout")
    report.unlink(missing_ok=True)
    verify_local(tests, base, report=report)


def prepare_push(api, identifier):
    path = assignment_path()
    path.unlink(missing_ok=True)
    verify_hook()
    expected = live(api, identifier)
    head, base = git("rev-parse", "HEAD"), git("rev-parse", "origin/main")
    branch = git("branch", "--show-current")
    require(branch and branch != "main", "Expected one work branch")
    snapshot(head, base)
    plan = read_json(git("show", f"{head}:" + MAP.format(expected["github"])))
    tests = validate_map(plan, expected)
    report = path.with_suffix(".xml")
    measure = os.environ.get("METIS_MEASURE_OVERLAP") == "1"
    if measure:
        verify_mapped(tests)
    else:
        prepare_local(tests, base, report)
    snapshot(head, base)
    confirmed = register_verified(api, expected)
    record = {"assignment": expected, "issued": int(time.time()), "head": head,
              "base": base, "branch": branch, "confirmed": confirmed}
    if not measure:
        record["mode"] = "combined"
        record["verification"] = local_context(record, report)
    path.write_text(json.dumps(record))
    print(json.dumps(expected, sort_keys=True, indent=2))


def push(remote, url, lines):
    require(remote == "origin" and url in {sync.REPO_URL, sync.REPO_URL + ".git",
            f"git@github.com:{sync.REPOSITORY}.git"}, "Unexpected push target")
    require(assignment_path().is_file(), "Missing Linear confirmation. Run prepare first")
    record = read_json(assignment_path().read_bytes())
    head, base = record["head"], record["base"]
    require(record.get("confirmed") == sorted(record["assignment"]["tests"]),
            "Missing Linear confirmation. Run prepare again")
    require(0 <= time.time() - record["issued"] <= 900, "Refresh assignment before push")
    target(lines, record["branch"], head)
    require(git("branch", "--show-current") == record["branch"], "Wrong checked out branch")
    snapshot(head, base)
    expected = record["assignment"]
    plan = read_json(git("show", f"{head}:" + MAP.format(expected["github"])))
    tests = validate_map(plan, expected)
    require(not any(os.environ.get(key) for key in ("LINEAR_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")),
            "Run tests in a credential-free checkout")
    if record.get("mode") == "combined" or "verification" in record:
        verify_receipt(record, assignment_path().with_suffix(".xml"))
    else:
        # Legacy controllers and explicit overlap diagnostics require fresh proof.
        verify_local(tests, base, head if os.environ.get("METIS_MEASURE_OVERLAP") == "1" else None)
    snapshot(head, base)
    require(read_json(assignment_path().read_bytes()) == record, "Assignment changed")
    print(f"PASS {expected['linear']} {head} base {base}", tests, "open after deploy", list(plan["after_deploy"]))


def verify_suite(base, head, report):
    merge = git("rev-parse", "HEAD")
    check_revision(base, head)
    paths = git("diff", "--name-only", base, head, "--", "docs/change-contracts/*-agent-proof.json").splitlines()
    require(len(paths) == 1, "Expected exactly one changed proof map")
    plan = read_json(git("show", f"{head}:{paths[0]}"))
    require(paths[0] == MAP.format(plan["github"]), "Wrong proof filename")
    tests = validate_map(plan, plan)
    status = read_suite(report, merge).status.copy()
    # The required browser job ran separately on this merge. Never replace
    # a failed or absent result, or accept a partial parameter match.
    browser = read_json(os.environ.get("BROWSER_CASES") or "[]")
    require(isinstance(browser, list), "Invalid browser evidence")
    if browser:
        require(os.environ.get("BROWSER_COMMIT") == merge, "Stale browser evidence")
        for node in tests.values():
            if status.get(node) == "skipped" and browser.count(list(junit_identity(node))) == 1:
                status[node] = "passed"
    require_passes(tests, status)
    print("Verified", head, tests, "open after deploy", list(plan["after_deploy"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    mapping = modes.add_parser("map")
    mapping.add_argument("assigned_issue")
    prepare = modes.add_parser("prepare")
    prepare.add_argument("assigned_issue")
    prepare.add_argument("worktree", type=Path, help="Clean candidate checkout without credentials")
    hook = modes.add_parser("push")
    hook.add_argument("remote")
    hook.add_argument("url")
    modes.add_parser("suite")
    args = parser.parse_args()
    if args.mode == "map":
        api = sync.Api(os.environ["GITHUB_TOKEN"], os.environ["LINEAR_API_KEY"])
        print(json.dumps(live(api, args.assigned_issue), indent=2))
    elif args.mode == "prepare":
        api = sync.Api(os.environ["GITHUB_TOKEN"], os.environ["LINEAR_API_KEY"])
        for key in ("GITHUB_TOKEN", "LINEAR_API_KEY", "GH_TOKEN"):
            os.environ.pop(key, None)
        os.chdir(args.worktree)
        prepare_push(api, args.assigned_issue)
    elif args.mode == "push":
        if os.environ.get("METIS_HOOK_PROBE") == "1":
            print(probe_marker(args.remote, args.url, sys.stdin.read()), file=sys.stderr)
            raise SystemExit(1)
        push(args.remote, args.url, sys.stdin.readlines())
    else:
        verify_suite(os.environ["BASE_SHA"], os.environ["HEAD_SHA"], Path("output/d6a-after.json"))


if __name__ == "__main__":
    main()
