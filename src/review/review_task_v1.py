"""Canonical task identifiers for Review navigation and form return targets."""


REVIEW_TASKS = frozenset({
    "structure",
    "contextual",
    "batch",
    "second_review",
    "disposition",
    "inventory",
    "waiting",
})


def normalize_review_task(value: str) -> str:
    task = str(value or "").strip()
    return task if task in REVIEW_TASKS else ""
