"""Report physical Git additions/deletions and renames for #1321. Stdlib only."""
import argparse
from collections import defaultdict
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import subprocess

INVENTORY = "config/vorming_cleanup_1321.v1.json"
UNASSIGNED = "Overig buiten de getelde bereiken"


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def numstat(root, base, head):
    # Count with the same zero-context alignment as the hunks below; context can shift moved lines.
    fields = iter(git(root, "diff", "--numstat", "--unified=0", "-z", "-M", f"{base}..{head}").decode().split("\0"))
    for field in fields:
        if not field:
            break
        added, deleted, path = field.split("\t", 2)
        old, new = (path, path) if path else (next(fields), next(fields))
        yield old, new, added, deleted


def kind(path):
    if path.startswith("src/"):
        return "productcode"
    return "tests" if path.startswith("tests/") else "overig"


def line_routes(root, inv, path, source_path, rev, fallback):
    entries = [e for e in inv["entries"] if e["path"] == source_path]
    if not entries:
        return {}
    current = git(root, "show", f"{rev}:{path}").decode().splitlines()
    by_revision = defaultdict(list)
    for entry in entries:
        by_revision[entry.get("measured_at", inv["baseline"])].append(entry)
    mapped = {}
    for reference, ranges in by_revision.items():
        original = git(root, "show", f"{reference}:{source_path}").decode().splitlines()
        owners = {}
        for entry in ranges:
            start, end = entry["lines"]
            for line in range(start, end + 1):
                owners[line] = entry["category"]
        if original == current:
            mapped.update(owners)
            continue
        for tag, a, b, x, y in SequenceMatcher(None, original, current, autojunk=False).get_opcodes():
            if tag == "equal":
                for pos in range(y - x):
                    if a + pos + 1 in owners:
                        mapped[x + pos + 1] = owners[a + pos + 1]
            elif tag in {"replace", "insert"}:
                # A replacement must have one owner. For an insertion both neighbours must agree.
                covered = range(a + 1, b + 1) if a != b else (a, a + 1)
                labels = {owners.get(i, fallback) for i in covered}
                if len(labels) == 1:
                    label, = labels
                    mapped.update(dict.fromkeys(range(x + 1, y + 1), label))
    return mapped


def report(root, inventory, base, head):
    base, head = [git(root, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip() for ref in (base, head)]
    paths = {e["path"] for e in inventory["entries"]}
    files, moves = [], []
    totals = defaultdict(lambda: {"added": 0, "deleted": 0})
    for old, new, added, deleted in numstat(root, base, head):
        if old != new:
            moves.append({"from": old, "to": new})
        row = {"path": new, "old_path": old, "added": None, "deleted": None, "routes": []}
        files.append(row)
        if added == "-":
            continue
        row.update(added=int(added), deleted=int(deleted))
        if not int(added) + int(deleted):
            continue
        diff = git(root, "diff", "-M", "--no-ext-diff", "--no-textconv", "--unified=0",
                   base, head, "--", *dict.fromkeys([old, new])).decode(errors="replace")
        hunks = re.findall(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M)
        counts = defaultdict(lambda: {"added": 0, "deleted": 0})
        for side, path, rev, offset, total in (("deleted", old, base, 0, int(deleted)),
                                               ("added", new, head, 2, int(added))):
            if not total:
                continue
            origin = path if path in paths else (old if old in paths else new)
            fallback = inventory.get("related_files", {}).get(path, UNASSIGNED)
            owners = line_routes(root, inventory, path, origin, rev, fallback)
            for hunk in hunks:
                start, length = int(hunk[offset]), int(hunk[offset + 1] or 1)
                for n in range(start, start + length):
                    key = owners.get(n, fallback), kind(path)
                    counts[key][side] += 1
                    totals[key][side] += 1
            if sum(v[side] for v in counts.values()) != total:
                raise ValueError(f"{path}: {side} does not reconcile with git numstat")
        row["routes"] = [{"route": route, "kind": group, **values} for (route, group), values in sorted(counts.items())]
    added = sum(v["added"] for v in totals.values())
    deleted = sum(v["deleted"] for v in totals.values())
    by_kind = {}
    for group in ("productcode", "tests", "overig"):
        values = [v for (_, k), v in totals.items() if k == group]
        plus, minus = (sum(v[side] for v in values) for side in ("added", "deleted"))
        by_kind[group] = {"added": plus, "deleted": minus, "net": plus - minus}
    return {"base": base, "head": head, "added": added, "deleted": deleted, "net": added - deleted, "by_kind": by_kind,
            "routes": [{"route": route, "kind": group, **v, "net": v["added"] - v["deleted"]}
                       for (route, group), v in sorted(totals.items())], "renames": moves, "files": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    result = report(root, json.loads((root / INVENTORY).read_text()), args.base, args.head)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
