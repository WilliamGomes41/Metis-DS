from __future__ import annotations

import time

from src.review.review_workboard_v1 import review_work_item
from tests.test_console_navigation_performance import NavigationProbe


def measure(documents, objects, evidence_items):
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
