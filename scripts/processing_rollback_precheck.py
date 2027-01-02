#!/usr/bin/env python3
"""Read-only attempt check after closing admission. Only a 1/1 target is supported."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.workflows.workflow_documents_postgres_v1 import checked_attempt_states


def scan_postgres(connection):
    connection.read_only = True
    try:
        connection.execute("SET LOCAL row_security = off")
        rows = checked_attempt_states(connection)
        counts = {"running": 0, "incomplete_budget": 0}
        findings = []
        for row in rows:
            state = row["state"]
            if state in counts:
                counts[state] += 1
                findings.append({key: row[key] for key in ("snapshot_id", "attempt_id", "state")})
        return {"precheck": "processing_rollback", "status": "blocked" if findings else "clean",
                "counts": counts, "findings": findings}
    finally:
        connection.rollback()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true", required=True, help="Check workflow PostgreSQL storage")
    parser.parse_args(argv)
    try:
        from src.workflows.workflow_documents_postgres_v1 import PostgresWorkflowDocumentStore
        with PostgresWorkflowDocumentStore()._connect() as connection:
            report = scan_postgres(connection)
    except Exception as exc:
        print(json.dumps({"precheck": "processing_rollback", "status": "error", "error": type(exc).__name__}))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["status"] == "clean" else 2


if __name__ == "__main__":
    sys.exit(main())
