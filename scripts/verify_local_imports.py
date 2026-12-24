"""Run the base revision's import checker against the current working tree."""

import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main", help="trusted Git revision")
    parser.add_argument("--list", action="store_true", help="also list existing imports")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        # Resolve once so the checker and inventory always come from the same commit.
        base = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", args.base + "^{commit}"],
            cwd=root, text=True).strip()
        checker = subprocess.check_output(
            ["git", "show", f"{base}:scripts/check_local_imports.py"], cwd=root)
    except subprocess.CalledProcessError:
        print(f"Cannot load scripts/check_local_imports.py from {args.base}", file=sys.stderr)
        return 2

    command = [sys.executable, "-I", "-", "--root", str(root), "--base", base]
    if args.list:
        command.append("--list")
    return subprocess.run(command, input=checker, cwd=root).returncode


if __name__ == "__main__":
    raise SystemExit(main())
