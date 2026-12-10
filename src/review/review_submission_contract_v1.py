"""Shared limits and errors for Review submissions."""

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError

NORMAL_RISK_BATCH_MAX = 20

EINDOORDEEL_VALUES = (
    "goedkeuren",
    "goedkeuren_na_correctie",
    "afwijzen",
    "later_beoordelen",
)
EINDOORDEEL_TO_DECISION = {
    "goedkeuren": "approve",
    "goedkeuren_na_correctie": "revise",
    "afwijzen": "reject",
    "later_beoordelen": "later",
}

ALLOWED_FINAL_BY_SUITABILITY = {
    'ja': {'approve', 'revise', 'reject'},
    'mist_context': {'revise', 'reject'},
    'samenvoegen': {'revise', 'reject'},
    'alleen_onderbouwing': {'revise', 'approve', 'reject'},
    'geen_kenniseenheid': {'reject'},
}


class ReviewDispositionConflict(ConsoleError):
    """``review_disposition_conflict`` that names the refused combination."""

    def __init__(self, suitability: str, decision: str) -> None:
        super().__init__("review_disposition_conflict")
        self.suitability = suitability
        self.decision = decision


class StructuredRepairRequired(ConsoleError):
    """Internal control-flow signal: no review state has been written yet."""

    def __init__(self, submission: dict[str, Any]) -> None:
        self.submission = deepcopy(submission)
        super().__init__("structured_repair_required")


def map_eindoordeel(eindoordeel: str, decision: str = "") -> str:
    mapped = EINDOORDEEL_TO_DECISION.get((eindoordeel or "").strip(), "")
    if mapped:
        return mapped
    return (decision or "").strip()


def require_allowed_review_disposition(submission):
    suitability = str(submission.get('suitability') or '').strip()
    if not suitability:
        return
    decision = map_eindoordeel(str(submission.get('eindoordeel') or ''),
                              str(submission.get('decision') or ''))
    if decision == 'later':
        return
    if decision not in ALLOWED_FINAL_BY_SUITABILITY.get(suitability, ()):
        raise ReviewDispositionConflict(suitability, decision)
