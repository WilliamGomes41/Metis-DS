"""Count historical source construction and window reads on an isolated restored fixture."""

from collections import Counter
from functools import wraps
from threading import Lock
from time import perf_counter_ns

from src.vorming import annotation_source_window_v1 as windows
from src.vorming import human_annotation_v1 as annotations
from src.workflows.formation_task_store_v1 import FormationTaskStore


def install(app, store, target):
    calls = Counter()
    mutex = Lock()

    def track(owner, name, snapshot):
        original = getattr(owner, name)

        @wraps(original)
        def counted(*args, **kwargs):
            if snapshot(args, kwargs) == target:
                with mutex:
                    calls[name] += 1
            return original(*args, **kwargs)

        setattr(owner, name, counted)

    def record(args, _):
        return args[1]["source"]["snapshot_id"]

    track(windows, "upgrade_legacy", lambda args, _: args[1]["snapshot_id"])
    track(windows, "prepare_index", record)
    track(FormationTaskStore, "prepare_annotation_source", record)
    track(annotations, "source_record", lambda args, _: args[1]["snapshot_id"])
    track(windows, "read_blocks", lambda args, _: args[1]["source"]["snapshot_id"])

    @app.get("/fixture/historical-work")
    def historical_work():
        with mutex:
            return {
                key: calls[key]
                for key in (
                    "upgrade_legacy",
                    "prepare_index",
                    "prepare_annotation_source",
                    "source_record",
                    "read_blocks",
                )
            }

    @app.post("/fixture/prepare-historical")
    def prepare_historical():
        before = windows.prepare_existing_windows(store, snapshot_id=target)
        start = perf_counter_ns()
        applied = windows.prepare_existing_windows(
            store, apply=True, snapshot_id=target
        )
        elapsed_ms = round((perf_counter_ns() - start) / 1e6, 3)
        after = windows.prepare_existing_windows(store, snapshot_id=target)
        repeated = windows.prepare_existing_windows(
            store, apply=True, snapshot_id=target
        )
        return {
            "before": before,
            "applied": applied,
            "after": after,
            "repeated": repeated,
            "preparation_ms": elapsed_ms,
            "calls": historical_work(),
        }
