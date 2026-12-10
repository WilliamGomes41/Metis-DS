"""Attempt-owned evidence. Never an admission or validated replay authority."""
from __future__ import annotations

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.vorming.processing_document_budget_v1 import leased, document_scoped

import hashlib
import json
import platform
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

VERSION = "attempt-diagnostics-v1"
MAX_DIAGNOSTIC_BYTES = 16_000_000
VALIDATOR_FILES = ("semantic_passage_v1.py", "recommendation_semantics_v1.py",
                   "source_bound_fields_v2.py", "source_bound_fields_v3.py", "recommendation_coverage_v1.py", "object_taxonomy_v1.py",
                   "semantic_replay_v1.py", "knowledge_relations_v1.py", "knowledge_relation_proposal_v1.py",
                   "source_reconstruction_v1.py", "source_layout_v1.py", "source_reference_primitives_v1.py",
                   "serving_relations_v1.py", "source_context_review_v1.py",
                   "attempt_diagnostics_v1.py", "pre_review_semantic_v1.py",
                   "source_evidence_resolution_v1.py", "recoverable_formation_v1.py", "bounded_formation_v1.py",
                   "source_containers_v1.py", "source_accounting_rules_v1.py", "source_accountability_v1.py",
                   "integrity_kernel.py", "source_block_reads_v1.py", "source_view_carriers_v1.py",
                   "source_bound_field_schema_v2.py", "source_context_binding_v1.py",
                   "human_annotation_fields_v1.py", "review_card_proof_v1.py")


def _validator_source(name: str) -> Path:
    """Read the named module from its room package. Filenames stay unique."""
    src = Path(__file__).resolve().parents[1]
    sibling = Path(__file__).resolve().parent / name
    if sibling.is_file():
        return sibling
    matches = [path for path in src.rglob(name) if path.is_file()]
    if len(matches) != 1:
        raise FileNotFoundError(name)
    return matches[0]


def validator_identity():
    return {"python_version": platform.python_version(),
            **{name: hashlib.sha256(_validator_source(name).read_bytes()).hexdigest()
               for name in VALIDATOR_FILES}}


def _compatible_validator(recorded, current):
    if recorded == current:
        return True
    if not isinstance(recorded, dict) or recorded.get("python_version") != current["python_version"]:
        return False
    from src.vorming.diagnostic_hash_transition_v1 import (
        ACYCLIC_SOURCE_RULES, CARD_SOURCE_RULES, CENTRALIZED_SOURCES, FORMATION_SOURCE_RULES, PREVIOUS_SOURCES,
    )

    recorded_sources = stable_hash({key: value for key, value in recorded.items() if key != "python_version"})
    current_sources = stable_hash({key: value for key, value in current.items() if key != "python_version"})
    return (
        (recorded_sources == PREVIOUS_SOURCES and current_sources == CENTRALIZED_SOURCES)
        or (recorded_sources in (PREVIOUS_SOURCES, CENTRALIZED_SOURCES) and current_sources == CARD_SOURCE_RULES)
        or (
            recorded_sources in (PREVIOUS_SOURCES, CENTRALIZED_SOURCES, CARD_SOURCE_RULES)
            and current_sources == FORMATION_SOURCE_RULES
        )
        or (
            recorded_sources in (PREVIOUS_SOURCES, CENTRALIZED_SOURCES, CARD_SOURCE_RULES, FORMATION_SOURCE_RULES)
            and current_sources == ACYCLIC_SOURCE_RULES
        )
    )


def classification(code):
    """Preserve the exact code; categories are only an operator-facing projection."""
    if code.startswith(("semantic_", "recommendation_", "source_bound_")):
        return "validation", "inspect_exact_source_evidence"
    if any(word in code for word in ("timeout", "connect", "network", "rate_limit", "provider")):
        return "transport", "inspect_transport_before_retry"
    if any(word in code for word in ("response", "abstain", "output_limit", "input_limit")):
        return "model_output", "inspect_recorded_request_and_output"
    if any(word in code for word in ("source", "freeze", "extract", "reconstruct")):
        return "source", "verify_immutable_source_and_extraction"
    if any(word in code for word in ("permission", "role", "named")):
        return "authorization", "verify_document_permissions"
    if any(word in code for word in ("conflict", "revision", "expired", "attempt", "cooldown", "existing_work", "published")):
        return "workflow", "inspect_current_work_and_attempt_history"
    if any(word in code for word in ("store", "database", "persist", "diagnostic")):
        return "persistence", "verify_storage_before_recovery"
    return "unknown", "inspect_failure_phase_no_automatic_retry"


def deployment_identity():
    try:
        commit = (Path(__file__).resolve().parents[2] / "config/deployed_commit.txt").read_text().strip()
    except OSError:
        return None
    return commit if len(commit) == 40 and all(c in "0123456789abcdef" for c in commit) else None


def checkpoint(attempt, phase, values):
    diagnostic = attempt.setdefault("diagnostic", {"version": VERSION, "checkpoints": []})
    proposed = {**diagnostic, **deepcopy(values)}
    size = len(json.dumps(proposed, ensure_ascii=False).encode())
    if size > MAX_DIAGNOSTIC_BYTES:
        omitted = []
        for key in sorted(values, key=lambda k: len(json.dumps(values[k], ensure_ascii=False)), reverse=True):
            proposed.pop(key, None)
            omitted.append(key)
            if len(json.dumps(proposed, ensure_ascii=False).encode()) <= MAX_DIAGNOSTIC_BYTES:
                break
        proposed["omitted_evidence"] = sorted(set(diagnostic.get("omitted_evidence", []) + omitted))
        proposed["evidence_limit_bytes"] = MAX_DIAGNOSTIC_BYTES
    diagnostic.clear()
    diagnostic.update(proposed)
    diagnostic["phase"] = phase
    # Size before trimming: what this checkpoint asked to persist.
    diagnostic["checkpoints"].append({"phase": phase, "at": datetime.now(timezone.utc).isoformat(), "bytes": size})


def finish_diagnostic(attempt, error=None):
    diagnostic = attempt.setdefault("diagnostic", {"version": VERSION, "checkpoints": []})
    code = attempt.get("validation_code") or attempt.get("error_code") or "succeeded"
    category, advice = classification(code) if error else ("success", "continue_review")
    pages = getattr(error, "unverified_pages", None)
    # The extractor accepts at most 1,000 pages: the complete list fits, never truncated.
    if (isinstance(pages, list) and 0 < len(pages) <= 1000
            and all(type(p) is int and 0 < p <= 1000 for p in pages)):
        diagnostic["unverified_pages"] = sorted(set(pages))
    findings = getattr(error, "page_findings", None)
    if (isinstance(findings, list) and 0 < len(findings) <= 1000
            and all(isinstance(row, dict) and type(row.get("page")) is int and 0 < row["page"] <= 1000
                    and isinstance(row.get("reasons"), list)
                    and all(isinstance(code, str) and code.startswith("docling_") and len(code) <= 95
                            for code in row["reasons"]) for row in findings)):
        # Page numbers and bounded codes only; the source text never enters evidence.
        diagnostic["page_findings"] = [{"page": row["page"], "reasons": sorted(set(row["reasons"]))}
                                       for row in sorted(findings, key=lambda row: row["page"])]
    diagnostic.update(outcome=attempt["state"], reason_code=code, category=category,
                      recovery_advice=advice,
                      evidence_availability="partial_limit" if diagnostic.get("omitted_evidence") else "recorded" if "validator_input" in diagnostic or "validator_input_ref" in diagnostic else "not_recorded")


def comparable_envelope(envelope):
    result = deepcopy(envelope)
    if '_document_inputs' in result:
        # Artifact identity is carried by the fixed owner refs; attempt claims
        # have their own existing fences. No raw execution input under doc CAS.
        for key in ('semantic_replay','quality_processing_runs','prepared_source_extraction',
                    'processing_attempts','_processing_counts','_prepared_document_write'):
            result.pop(key,None)
        return result
    for attempt in result.get("processing_attempts", []):
        attempt.pop("diagnostic", None)
        attempt.pop("_record_version",None)
        # Task checkpoint progress is derived from committed results, including
        # non-document-budget contexts that can now activate partial review.
        attempt.pop("formation_progress_made", None)
        if document_scoped(attempt):
            attempt["document_budget"] = {k:v for k,v in attempt["document_budget"].items()
                if k not in {"calls_reserved","planned_tasks","plan_hash","max_model_calls"}}
        if leased(attempt):
            attempt["dispatch"] = {"version":attempt["dispatch"]["version"]}
    return result


def merge_diagnostics(prepared, current):
    by_id = {a["attempt_id"]: a for a in current.get("processing_attempts", [])}
    for attempt in prepared.get("processing_attempts", []):
        recorded = by_id.get(attempt["attempt_id"], {})
        if "formation_progress_made" in recorded:
            attempt["formation_progress_made"] = recorded["formation_progress_made"]
        if document_scoped(recorded):
            attempt["document_budget"] = deepcopy(recorded["document_budget"])
        if leased(recorded):
            attempt["dispatch"] = deepcopy(recorded["dispatch"])
        if "diagnostic" in recorded:
            attempt["diagnostic"] = deepcopy(recorded["diagnostic"])
        if "_record_version" in recorded:
            attempt["_record_version"] = recorded["_record_version"]


def resolve_validator_input(diagnostic, resolver=None):
    """One resolver contract for live diagnostics, portable export and replay."""
    if "validator_input_ref" in diagnostic:
        if resolver is None:
            raise ValueError("diagnostic_input_resolver_required")
        data = resolver(diagnostic["validator_input_ref"])
    else:
        data = diagnostic.get("validator_input")
    if not isinstance(data, dict):
        raise ValueError("diagnostic_input_not_recorded")
    if stable_hash(data) != diagnostic.get("validator_input_hash"):
        raise ValueError("diagnostic_input_integrity_failed")
    return data


def replay_diagnostic(attempt, *, input_resolver=None):
    """Validate recorded input without calling a provider or changing workflow state."""
    diagnostic = attempt.get("diagnostic") or {}
    if not diagnostic:
        return {"status": "unavailable", "reason_code": "diagnostic_input_not_recorded"}
    if not _compatible_validator(diagnostic.get("validator_identity"), validator_identity()):
        return {"status": "unavailable", "reason_code": "diagnostic_validator_version_unavailable"}
    try:
        data = resolve_validator_input(diagnostic,input_resolver)
    except (ValueError, RuntimeError) as error:
        return {"status":"unavailable","reason_code":str(error)}
    if "proposal" not in diagnostic and isinstance(diagnostic.get("resolved_proposal"),dict):
        if diagnostic.get("resolved_proposal_hash") != stable_hash(diagnostic["resolved_proposal"]):
            return {"status":"unavailable","reason_code":"diagnostic_input_integrity_failed"}
        from src.vorming.semantic_passage_v1 import semantic_units_from_proposal, SemanticPassageError
        try:
            units = semantic_units_from_proposal(**data,proposal=diagnostic["resolved_proposal"])
        except SemanticPassageError as error:
            return {"status":"rejected","reason_code":error.code,"finding":error.finding}
        return {"status":"validated","unit_count":len(units),"admission_authority":False}
    if not isinstance(data, dict) or "proposal" not in diagnostic:
        return {"status": "unavailable", "reason_code": "diagnostic_input_not_recorded"}
    if diagnostic.get("proposal_hash") != stable_hash(diagnostic["proposal"]):
        return {"status": "unavailable", "reason_code": "diagnostic_input_integrity_failed"}
    expected = diagnostic.get("validator_input_hash")
    if expected != stable_hash(data):
        return {"status": "unavailable", "reason_code": "diagnostic_input_integrity_failed"}
    from src.vorming.semantic_proposal_contract_v1 import validate_provider_proposal
    try:
        validate_provider_proposal(diagnostic["proposal"], field_contract_v2=data.get("field_contract_v2", False),
                                   field_contract_v3=data.get("field_contract_v3", False))
    except ConsoleError as error:
        finding = getattr(error, "validation_finding", {"reason_code": error.code})
        return {"status": "rejected", "reason_code": finding["reason_code"], "finding": finding}
    from src.vorming.semantic_passage_v1 import semantic_units_from_proposal, semantic_source_blocks, SemanticPassageError
    from src.vorming.source_evidence_resolution_v1 import resolve_proposal_evidence
    try:
        proposal = resolve_proposal_evidence(diagnostic["proposal"],
            blocks=semantic_source_blocks(data["fragments"]),
            evidence_blocks=semantic_source_blocks(data["evidence_fragments"]),
            field_contract_v3=data.get("field_contract_v3", False))
        units = semantic_units_from_proposal(**deepcopy(data), proposal=proposal)
    except SemanticPassageError as error:
        return {"status": "rejected", "reason_code": error.code, "finding": error.finding}
    return {"status": "validated", "unit_count": len(units), "admission_authority": False}
