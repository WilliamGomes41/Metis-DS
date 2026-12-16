#!/usr/bin/env python3
"""Synthetic payload/call benchmark; no production data or database access."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmarks.console_navigation import measure


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=2)
    parser.add_argument("--objects", type=int, default=100)
    parser.add_argument("--evidence-items", type=int, default=64)
    args = parser.parse_args()
    results = measure(args.documents, args.objects, args.evidence_items)
    print(json.dumps({"synthetic": True, "documents": args.documents,
                      "objects_per_document": args.objects,
                      "evidence_items_per_object": args.evidence_items,
                      "limitations": "Counting fake stores; excludes actual SQL, network and full readiness cost.",
                      "results": results}, indent=2))


if __name__ == "__main__":
    main()
