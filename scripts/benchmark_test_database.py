#!/usr/bin/env python3
"""Compare schema rebuild, template clone and rollback on the same commit/read probe.

The independent observer is essential: a faster rollback-only fixture must not
turn a restart/concurrency test into a read of its own uncommitted transaction.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmarks.database_isolation import committed, measure, probe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    schema_seconds, rows = measure(os.environ["METIS_TEST_POSTGRES_DSN"], args.repeats)
    print(json.dumps(dict(schema_once_seconds=round(schema_seconds, 6), methods=rows), indent=2))


if __name__ == "__main__":
    main()
