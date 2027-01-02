"""Read-only B8 snapshot. Only aggregate values leave PostgreSQL."""
import argparse
import json
import sys

import psycopg

BUCKETS = ("NULL", "0", "1", "other")
TARGET = ("1", "1")

# Aggregate attempts per snapshot before counting documents. Read the compact
# payload from the same authority as worker_handover_v1.native_attempt.
QUERY = """
WITH attempts AS (
    SELECT a.snapshot_id, i.payload
    FROM workflow.processing_attempts a
    JOIN workflow.documents d USING (snapshot_id)
    LEFT JOIN workflow.processing_attempt_inputs i
      ON i.attempt_id = a.attempt_id AND i.snapshot_id = a.snapshot_id
     AND i.record_version = a.record_version AND i.state = i.payload->>'state'
     AND i.state IN ('running','succeeded','failed','interrupted','incomplete_budget')
    WHERE d.document_storage_version = 1 AND d.processing_storage_version = 1
), tasks AS (
    SELECT snapshot_id,
           count(*) FILTER (WHERE payload->>'state' = 'running' AND
               (payload->>'expires_at' IS NULL OR (payload->>'expires_at')::timestamptz > now())) AS running,
           count(*) FILTER (WHERE payload->>'state' IS NULL) AS missing
    FROM attempts GROUP BY snapshot_id
)
SELECT d.document_storage_version, d.processing_storage_version, count(*),
       coalesce(sum(t.running), 0)::bigint,
       coalesce(sum(t.missing), 0)::bigint,
       count(*) FILTER (WHERE d.document_storage_version = 1 AND i.snapshot_id IS NULL)
FROM workflow.documents d
LEFT JOIN tasks t USING (snapshot_id)
LEFT JOIN workflow.document_inputs i USING (snapshot_id)
GROUP BY 1, 2
"""


def bucket(value):
    return "NULL" if value is None else str(value) if value in (0, 1) else "other"


def summarize(total, rows):
    documents = dict.fromkeys(BUCKETS, 0)
    processing = dict.fromkeys(BUCKETS, 0)
    matrix = {d: dict.fromkeys(BUCKETS, 0) for d in BUCKETS}
    active = {d: dict.fromkeys(BUCKETS) for d in BUCKETS}
    active["1"]["1"] = 0
    stops = set()
    for doc, task, count, running, missing_tasks, missing_docs in rows:
        d, p = bucket(doc), bucket(task)
        documents[d] += count
        processing[p] += count
        matrix[d][p] += count
        if (d, p) != TARGET:
            stops.add("outside_target")
            stops.add("unverified_combination")
        else:
            active[d][p] += running
        if missing_tasks or missing_docs:
            stops.add("incomplete_inputs")
        if running:
            stops.add("active_attempts")
    if not total:
        stops.add("empty_inventory")
    if not (total == sum(documents.values()) == sum(processing.values())
            == sum(sum(row.values()) for row in matrix.values())):
        stops.add("count_mismatch")
    return dict(total=total, document_storage_version=documents,
                processing_storage_version=processing, documents=matrix,
                running_attempts=active, blockers=sorted(stops))


def inventory(connection):
    connection.read_only = True
    connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    with connection.transaction():
        connection.execute("SET LOCAL statement_timeout = '60s'")
        connection.execute("SET LOCAL row_security = off")  # Fail on a filtered view of the population.
        at, total = connection.execute("SELECT now(), count(*) FROM workflow.documents").fetchone()
        return dict(measured_at=at.isoformat(), **summarize(total, connection.execute(QUERY)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", required=True, choices=["test", "staging", "production", "restore"])
    args = parser.parse_args()
    try:
        with psycopg.connect(connect_timeout=10) as connection:
            result = inventory(connection)
    except psycopg.Error:
        print("STOP: meting mislukt. Controleer verbinding, leesrechten, schema en invoer.", file=sys.stderr)
        return 1
    print(json.dumps(dict(environment=args.environment, **result), indent=2))
    return 2 if result["blockers"] else 0


if __name__ == "__main__":
    sys.exit(main())
