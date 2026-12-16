#!/usr/bin/env python3
"""Measure real ASGI composition on an isolated PG database, without schema caches."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmarks.console_startup import measure


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--repeats", type=int, default=25)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    root = args.checkout.resolve()
    report = measure(root, args.repeats)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
