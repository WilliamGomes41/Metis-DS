"""Loopback-only fixture over a fresh native copy of an identical pre-formed corpus."""

import asyncio
import atexit
import contextvars
import json
import os
import shutil
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

import psycopg
from fastapi.responses import JSONResponse
from fixture import BUSY_SIZE, make_source, receive

from tests.postgres_support import ROOT, database
from tests.production_support import production_application

w = Path(os.environ["CLICK_DATA"])
n = int(os.environ["CLICK_DOCS"])
resources = ExitStack()
atexit.register(resources.close)
config = resources.enter_context(database(os.environ["METIS_TEST_POSTGRES_DSN"]))
subprocess.run(
    [
        "pg_restore",
        "--exit-on-error",
        "--no-owner",
        "--no-privileges",
        "-d",
        config.dsn,
        str(w / "seed" / f"db-{n}.dump"),
    ],
    check=True,
    capture_output=True,
)
with psycopg.connect(config.dsn, autocommit=True) as conn:
    for schema in sorted((ROOT / "db/migrations").glob("*.sql")):
        if int(schema.name.split("_")[0]) > 47:
            conn.execute(schema.read_text())
console_dir = (
    Path(resources.enter_context(TemporaryDirectory(prefix="metis-klik-1237-")))
    / "console"
)
shutil.copytree(w / "seed" / f"files-{n}", console_dir)
app = production_application(console_dir, config)
c = app.state.operations_kernel
meta = json.loads((w / "seed/manifest.json").read_text())
target = meta["target"]
# Restrict the measured reviewer to the named target and the N formed documents.
# Historical busy sources remain private to the other user and never join this list.
c.workflow_identity_store.update_roles(meta["peer"], ["reviewer"])
assert set(c._account(meta["peer"], current=True)["roles"]) == {"reviewer"}
fixed = meta["meta"]
document_snap = {c._envelope(target)["document_id"]: target}
events = []
source_reads = []
request_path = contextvars.ContextVar("measured_request_path", default=None)
lock = Lock()
workers = {}


def clock():
    return time.time_ns() // 1_000_000


def observe(owner, method, ident):
    original = getattr(owner, method)

    def wrapped(*args, **kwargs):
        sid = ident(args, kwargs)
        when = clock()
        with lock:
            events.append((method, sid, "start"))
            if method == "_verified_source_bytes" and sid == target:
                from src.request_diagnostics_v1 import current_request_id

                source_reads.append(
                    {
                        "path": request_path.get(),
                        "request": current_request_id(),
                        "ms": when,
                    }
                )
            current = workers.get(sid)
            if current is not None:
                current[method + "_start"] = when
                if method == "_extract":
                    current["begun"].set()
        try:
            return original(*args, **kwargs)
        finally:
            with lock:
                events.append((method, sid, "finish"))
                if current is not None:
                    current[method + "_finish"] = clock()
                    if method == "execute":
                        current["done"].set()

    setattr(owner, method, wrapped)


observe(
    c,
    "_extract",
    lambda a, k: document_snap.get(k.get("document_id"), k.get("document_id")),
)
observe(c, "_verified_source_bytes", lambda a, k: a[0]["snapshot_id"])
observe(c, "execute_source_selection", lambda a, k: k.get("snapshot_id"))
from src.vorming import human_annotation_source_v1 as prep

observe(prep, "execute", lambda a, k: k["snapshot_id"])


def counters():
    with c.workflow_document_store._connect() as con:
        row = con.execute(
            """SELECT
         (SELECT count(*) FROM workflow.processing_attempts WHERE snapshot_id=%s) AS attempts,
         (SELECT count(*) FROM workflow.annotation_build_commands WHERE snapshot_id=%s) AS builds,
         (SELECT generation FROM workflow.annotation_sets WHERE snapshot_id=%s) AS generation,
         (SELECT count(*) FROM workflow.annotation_heads WHERE snapshot_id=%s) AS annotations""",
            (target,) * 4,
        ).fetchone()
    with lock:
        raw = {
            method: sum(
                1
                for m, sid, ev in events
                if m == method and sid == target and ev == "start"
            )
            for method in (
                "_extract",
                "_verified_source_bytes",
                "execute_source_selection",
                "execute",
            )
        }
    return {**row, **raw}


@app.get("/fixture/state")
def state():
    with c.workflow_document_store._connect() as con:
        visible = con.execute(
            "SELECT COUNT(DISTINCT snapshot_id) AS count FROM workflow.document_reviewers WHERE account_id=%s",
            (meta["peer"],),
        ).fetchone()["count"]
        formed = con.execute(
            "SELECT COUNT(DISTINCT o.snapshot_id) AS count FROM workflow.document_objects o JOIN workflow.document_reviewers r USING(snapshot_id) WHERE r.account_id=%s AND o.payload->'metadata' ? 'human_annotation'",
            (meta["peer"],),
        ).fetchone()["count"]
    assert visible == n + 1
    from src import console_performance_v1
    from src.vorming.llm_provider_v1 import load_llm_provider_config

    return {
        "n": n,
        "visible": visible,
        "formed": formed,
        "model_configured": load_llm_provider_config().configured,
        "telemetry": hasattr(console_performance_v1, "record_annotation_click"),
        "target": target,
        "anchor": fixed["anchor"],
        "begin": fixed["begin"],
        "end": fixed["end"],
        "quote_hash": fixed["quote_hash"],
        "saved": fixed["saved"],
        "sections": fixed["sections"],
        "blocks": fixed["blocks"],
        "objects": fixed["objects"],
        "counters": counters(),
        "digest": meta["source_digest"],
        "extraction_hash": fixed["extraction_hash"],
    }


@app.post("/fixture/busy")
def busy():
    sid = receive(
        c,
        meta["worker"],
        meta["reader"],
        make_source(1, BUSY_SIZE),
        f"Andere lange bron {len(workers):04d}",
    )
    with lock:
        document_snap[c._envelope(sid)["document_id"]] = sid
        workers[sid] = {"begun": Event(), "done": Event()}
    return {"busy": sid}


@app.get("/fixture/interval")
def interval(sid: str, wait: str):
    current = workers[sid]
    if wait in ("begun", "done") and not current[wait].wait(timeout=45):
        return JSONResponse({"timeout": wait}, status_code=504)
    with lock:
        result = {k: v for k, v in current.items() if isinstance(v, int)}
    if wait == "done":
        with c.workflow_document_store._connect() as con:
            result["prepared"] = bool(
                con.execute(
                    "SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=%s",
                    (sid,),
                ).fetchone()
            )
    return result


@app.get("/fixture/saved")
def saved(aid: str):
    from src.vorming.human_annotation_v1 import overview

    state = overview(c, actor_id=meta["reader"], snapshot_id=target)
    e = next((v for v in state["entries"] if v["annotation_id"] == aid), {})
    from hashlib import sha256

    ranges = [
        {
            "role": r["role"],
            "block": r["block_id"],
            "begin": r["start"],
            "end": r["end"],
            "quote_hash": sha256(r["quote"].encode()).hexdigest(),
        }
        for r in e.get("ranges", [])
    ]
    return {"ranges": ranges}


normal_app = app


# Timing ends with the user's range and a live role. Defer only the consequent autosave
# in measurement tabs so every sample opens an identical sealed corpus. The separate
# full verification uses the real writer and native state. All GET, worker and model
# routes use the production composition without interception.
async def fixture_application(scope, receive_event, send):
    if (
        scope.get("type") == "http"
        and scope.get("method") == "POST"
        and scope.get("path") == "/annotations/api"
        and (b"x-click-measure", b"1") in scope.get("headers", ())
    ):
        for i in range(100):
            try:
                evt = await asyncio.wait_for(receive_event(), timeout=0.1)
            except TimeoutError:
                continue
            if evt["type"] == "http.disconnect":
                return
        await JSONResponse(
            {
                "message": "Uitsluitend de volgende opslag is gepauzeerd in deze tijdproef."
            },
            status_code=503,
        )(scope, receive_event, send)
    else:
        token = request_path.set(scope.get("path"))
        try:
            await normal_app(scope, receive_event, send)
        finally:
            request_path.reset(token)


@app.post("/fixture/build-late")
def build_late():
    from src.vorming import human_annotation_build_v1 as build
    from src.vorming.worker_handover_v1 import native_attempt
    from tests.test_human_annotation_build_postgres import closing, open_document_check

    scope = {"snapshot_id": target, "actor_id": meta["reader"]}
    open_document_check(c, scope["actor_id"], target)
    receipt = build.finalize(
        c, actor_id=meta["reader"], **closing(build.overview(c, **scope))
    )
    c.execute_source_selection(
        **scope, attempt=native_attempt(c, target, receipt["attempt_id"])
    )
    late = fixed["saved"][-1]
    matches = [
        row
        for row in c.snapshot_objects(target)
        if row.get("metadata", {}).get("human_annotation", {}).get("annotation_id")
        == late["id"]
    ]
    assert len(matches) == 1
    native = saved(late["id"])
    assert len(native["ranges"]) == 1 and native["ranges"][0]["role"] == "core"
    return {
        "target": target,
        "annotation": late["id"],
        "block": late["block"],
        "object": matches[0]["object_id"],
        "core": native["ranges"][0],
        "counters": counters(),
    }


@app.get("/fixture/telemetry")
def click_telemetry():
    from src.telemetry.hub import HUB

    return [
        {
            "id": event["sample_id"],
            "selectable_ms": event["selectable_ms"],
            "first_selection_ms": event["first_selection_ms"],
            "opening": event.get("opening"),
        }
        for event in HUB.events()
        if event.get("event") == "annotation_click_observed"
    ]


@app.get("/fixture/original-reads")
def original_reads():
    with lock:
        return list(source_reads)


if os.environ.get("CLICK_PREFILL") == "1":
    from backfill import install

    install(app, c.workflow_document_store, target)
