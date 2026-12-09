"""Durable derived-report lifecycle, local or PostgreSQL (never a PG fallback).

One calculation key fixes owner/scope/definition/input. Exclusive locks cover
short status transactions and computation; a dropped connection/process releases
the claim. A later claimant records the interrupted attempt before retrying.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable

from src.integrity_kernel import stable_hash
from src.settings.quality_evidence_v1 import instant
from src.settings.quality_metrics_v1 import DEFINITION_VERSION


class QualityStoreError(RuntimeError):
    pass


def calculation_key(owner, definition, inputs):
    return stable_hash({'owner': owner, 'definition': definition,
                        'inputs': {k:v for k,v in inputs.items() if k != 'observed_at'}})


class QualityReportStore:
    def __init__(self, directory: Path, *, connect: Callable | None = None):
        self.directory = directory
        self.connect = connect

    @contextmanager
    def _locked(self, key: str):
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise QualityStoreError("invalid_calculation_id")
        if self.connect is not None:
            with self.connect() as con:
                con.autocommit = True
                lock_key = int(key[:15], 16)
                con.execute("SELECT pg_advisory_lock(%s)", (lock_key,))
                try:
                    yield con
                finally:
                    con.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
        else:
            self.directory.mkdir(parents=True, exist_ok=True)
            with (self.directory / (key + ".lock")).open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield None
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def _read(self, key: str, con: Any = None) -> dict[str, Any] | None:
        if con is not None:
            row = con.execute("SELECT payload FROM workflow.quality_measurements WHERE calculation_id=%s", (key,)).fetchone()
            return deepcopy(row["payload"]) if row else None
        path = self.directory / (key + ".json")
        return json.loads(path.read_text()) if path.exists() else None

    def _write(self, record: dict[str, Any], con: Any = None) -> None:
        payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
        if con is not None:
            with con.transaction():
                con.execute("INSERT INTO workflow.quality_measurements(calculation_id,owner_account_id,payload) "
                            "VALUES(%s,%s,%s::jsonb) ON CONFLICT(calculation_id) DO UPDATE "
                            "SET payload=EXCLUDED.payload,updated_at=CURRENT_TIMESTAMP",
                            (record["calculation_id"], record["owner_account_id"], payload))
        else:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / (record["calculation_id"] + ".json")
            name = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as tmp:
                    name = tmp.name
                    tmp.write(payload)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(name, path)
                fd = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                if name and os.path.exists(name):
                    os.unlink(name)

    def calculate(self, *, owner: str, inputs: dict[str, Any], build: Callable[[dict[str, Any]], dict[str, Any]],
                  definition: str = DEFINITION_VERSION) -> dict[str, Any]:
        frozen = deepcopy(inputs)
        key = calculation_key(owner, definition, frozen)
        with self._locked(key) as con:
            record = self._read(key, con)
            if record and record["status"] == "available":
                return record
            if record is None:
                record = {"calculation_id": key, "owner_account_id": owner,
                          "definition_version": definition, "status": "requested",
                          "created_at": instant(), "inputs": frozen, "attempts": []}
                self._write(record, con)
            elif record["status"] == "running":
                record["attempts"][-1].update(status="interrupted", finished_at=instant())
                record["status"] = "interrupted"
                self._write(record, con)
            record["status"] = "requested"
            self._write(record, con)
            attempt = {"number": len(record["attempts"]) + 1, "started_at": instant(), "status": "running"}
            record["attempts"].append(attempt)
            record["status"] = "running"
            self._write(record, con)
            try:
                report = build(deepcopy(record["inputs"]))
            except Exception as exc:
                attempt.update(status="failed", finished_at=instant(), error_type=type(exc).__name__)
                record["status"] = "failed"
                self._write(record, con)
                raise QualityStoreError("quality_calculation_failed") from exc
            attempt.update(status="available", finished_at=instant())
            record.update(status="available", report=report, completed_at=instant())
            self._write(record, con)
            return deepcopy(record)

    def get_measurement(self, key: str, *, owner: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            return None
        if self.connect is not None:
            with self.connect() as con:
                row = con.execute("SELECT payload FROM workflow.quality_measurements "
                                  "WHERE calculation_id=%s AND owner_account_id=%s", (key, owner)).fetchone()
                record = row["payload"] if row else None
        else:
            record = self._read(key)
        if record and record.get("owner_account_id") == owner and record.get("status") == "available":
            return record
        return None

    def workprocess_view(self, key, *, owner, definition, metric=None, snapshot_id=None, cached_stamp=None):
        """Read summary or one drill-down. A matching stamp reads only the ordinary row columns.

        Return (storage_stamp, projected report). A null projection with the same non-null
        stamp confirms the caller's immutable summary, including on a compressed PG row.
        """
        if not re.fullmatch(r'[0-9a-f]{64}', key):
            return None
        if self.connect is not None:
            projection = "((payload->'report') - 'members')"
            if metric:
                projection += """ || jsonb_build_object('members',jsonb_build_object(%(metric)s::text,
                    COALESCE((SELECT jsonb_agg(m.value ORDER BY m.n) FROM jsonb_array_elements(
                        payload #> ARRAY['report','members',%(metric)s::text]) WITH ORDINALITY m(value,n)
                      WHERE %(sid)s::text IS NULL OR m.value->>'snapshot_id'=%(sid)s), '[]'::jsonb)))"""
            with self.connect() as con:
                row = con.execute(f"""SELECT updated_at, xmin::text AS row_version,
                    CASE WHEN (updated_at,xmin::text)=(%(stamp)s::timestamptz,%(version)s::text) THEN NULL
                    WHEN payload->>'status'='available' AND payload->>'definition_version'=%(definition)s
                    THEN {projection} END AS report FROM workflow.quality_measurements
                    WHERE calculation_id=%(key)s AND owner_account_id=%(owner)s""",
                    {'key':key,'owner':owner,'definition':definition,'metric':metric,'sid':snapshot_id,
                     'stamp':cached_stamp[0] if cached_stamp else None,
                     'version':cached_stamp[1] if cached_stamp else None}).fetchone()
            return ((row['updated_at'],row['row_version']),row['report']) if row else None
        path = self.directory / (key + '.json')
        try:
            with path.open() as handle:
                stat = os.fstat(handle.fileno())
                stamp = (stat.st_mtime_ns, stat.st_ino)
                if stamp == cached_stamp:
                    return stamp,None
                record = json.load(handle)
        except FileNotFoundError:
            return None
        if (record.get('owner_account_id') != owner or record.get('definition_version') != definition
                or record.get('status') != 'available'):
            return None
        report = record['report']
        projected = {k:v for k,v in report.items() if k != 'members'}
        if metric:
            projected['members'] = {metric:[m for m in report['members'][metric]
                                            if snapshot_id is None or m['snapshot_id'] == snapshot_id]}
        return stamp,projected

    def history_headers(self, *, owner: str, allowed_scope: set[str], limit: int = 40,
                        legacy_only: bool = False) -> list[dict[str, Any]]:
        """Only report headers and trend scalars cross the SQL boundary for a history list."""
        if self.connect is not None:
            with self.connect() as con:
                rows = con.execute("""
                    SELECT calculation_id, payload->>'completed_at' AS completed_at,
                           jsonb_array_length(payload->'attempts') AS attempt_count,
                           jsonb_build_object('definition_version',payload->>'definition_version',
                             'as_of',payload#>'{report,as_of}', 'filters',payload#>'{report,filters}',
                             'cohort_size',jsonb_array_length(payload#>'{report,documents}'),
                             'open_passages',payload#>'{report,open_passages}',
                             'routes',payload#>'{report,routes}') AS report
                      FROM workflow.quality_measurements
                     WHERE owner_account_id=%s AND payload->>'status'='available'
                       AND (NOT %s OR payload->>'definition_version' LIKE 'quality-workprocess-%%')
                       AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(payload#>'{inputs,documents}') d
                                      WHERE (d#>>'{envelope,snapshot_id}'=ANY(%s::text[])) IS NOT TRUE)
                     ORDER BY payload->>'completed_at' DESC,calculation_id DESC LIMIT %s
                    """, (owner, legacy_only, list(allowed_scope), limit)).fetchall()
            return [dict(row) for row in rows]
        files = self.directory.glob('*.json') if self.directory.exists() else ()
        headers = []
        for path in files:
            r = json.loads(path.read_text())
            if r.get('owner_account_id') != owner or r.get('status') != 'available':
                continue
            if legacy_only and not r['definition_version'].startswith('quality-workprocess-'):
                continue
            if not {d['envelope']['snapshot_id'] for d in r['inputs']['documents']} <= allowed_scope:
                continue
            report = r['report']
            headers.append({'calculation_id': r['calculation_id'], 'completed_at': r['completed_at'],
                            'attempt_count': len(r['attempts']), 'report': {
                                **{k: report.get(k) for k in ('definition_version','as_of','filters','open_passages','routes')},
                                'cohort_size': len(report['documents'])}})
        return sorted(headers, key=lambda r: (r['completed_at'],r['calculation_id']), reverse=True)[:limit]

    def history(self, *, owner: str, allowed_scope: set[str]) -> list[dict[str, Any]]:
        if self.connect is not None:
            with self.connect() as con:
                rows = [r["payload"] for r in con.execute(
                    "SELECT payload FROM workflow.quality_measurements WHERE owner_account_id=%s "
                    "AND payload->>'definition_version' LIKE 'quality-workprocess-%%' ORDER BY updated_at DESC",
                    (owner,)).fetchall()]
        else:
            rows = [json.loads(p.read_text()) for p in self.directory.glob("*.json")] if self.directory.exists() else []
        return sorted([r for r in rows if r.get("owner_account_id") == owner
                       and str(r.get("definition_version", "")).startswith("quality-workprocess-")
                       and r.get("status") == "available"
                       and {d["envelope"]["snapshot_id"] for d in r.get("inputs", {}).get("documents", [])} <= allowed_scope],
                      key=lambda r: r["completed_at"], reverse=True)


def quality_store(state):
    owner = getattr(state, "workflow_document_store", None)
    connect = getattr(owner, "_metis_workflow_original_connect", None) or (owner._connect if owner else None)
    return QualityReportStore(state.runtime / "quality_reports", connect=connect)
