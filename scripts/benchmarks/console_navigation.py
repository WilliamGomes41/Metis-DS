from __future__ import annotations

from pathlib import Path
import time

import pytest

from src.review.review_workboard_v1 import review_work_item
from tests.test_console_navigation_performance import NavigationProbe, detach_read_transaction


def measure(documents, objects, evidence_items):
    # Match the pytest setup used by the synthetic stores, including fixture imports.
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tests"))
        detach_read_transaction(patch)
        return _compare(documents, objects, evidence_items)


def _compare(documents, objects, evidence_items):
    results = []
    for mode in ("previous_duplicate_route", "batched_navigation"):
        probe = NavigationProbe(objects, documents, evidence_items)
        start = time.perf_counter()
        if mode == "previous_duplicate_route":
            # Reproduce summary enrichment followed by workboard reconstruction.
            for env in probe.envelopes.values():
                review_work_item(probe, account=probe.account, envelope=env)
            count = probe.old_review_count()
        else:
            count = probe.waiting_task_counts(probe.account["account_id"])["review"]
        results.append({"mode": mode, "seconds": round(time.perf_counter() - start, 6),
                        "review_documents": count, "read_calls": dict(probe.calls)})
    assert results[0]["review_documents"] == results[1]["review_documents"]
    return results
