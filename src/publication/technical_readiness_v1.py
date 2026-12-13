"""Read-only publication checks for a document or one selected knowledge object."""
from __future__ import annotations

from typing import Any, Callable

from src.console_error import ConsoleError
from src.g2_source_store import G2SourceStoreError, is_g2_locator
from src.integrity_kernel import schema_errors, sha256_bytes
from src.review import four_eyes_v1
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.four_eyes_v1 import advice_applies, eligible_tuple_reviewers, four_eyes_advice_unfollowed
from src.review.knowledge_path_v1 import is_structural_projection
from src.review.review_configuration_v1 import configured_approval, effective_configuration
from src.review.review_duty_v1 import review_duties
from src.review.review_policy_v1 import (
    archived_required, object_policy, participants, required_reviewers, validate_policy,
)
from src.review.source_context_review_v1 import context_issues
from src.vorming.decision_graph_v1 import publication_issues, verify_source_evidence
from src.vorming.recoverable_formation_v1 import incomplete
from src.vorming.source_extraction_record_v1 import stored_extraction
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED


def _source_blocker(console, envelope):
    locator = envelope.get("immutable_storage_locator")
    if not is_g2_locator(locator):
        return "blocked_pending_immutable_locator"
    if console.immutable_source_store is None:
        return "g2_source_store_unavailable"
    try:
        source_bytes = console.immutable_source_store.load_verified(str(locator))
        if sha256_bytes(source_bytes) != str(envelope.get("sha256") or ""):
            return "g2_source_checksum_mismatch"
    except (G2SourceStoreError, ValueError):
        return "g2_source_verification_failed"
    return None


def _policy_blockers(console, policy, envelope, objects, forbidden_identity):
    blockers = []
    try:
        policy = validate_policy(policy)
        if archived_required(policy):
            blockers.append("archived_required_review_unfilled")
        for reviewer_id in required_reviewers(policy):
            account = console._require_role(reviewer_id, "reviewer")
            if account.get("retirement") or forbidden_identity(account["username"]):
                raise ConsoleError("invalid_review_policy")
        if set(envelope["named_reviewers"]) != set(participants(policy)):
            blockers.append("review_policy_membership_conflict")
        if any(object_policy(obj) != policy for obj in objects):
            blockers.append("review_policy_projection_mismatch")
    except (ValueError, ConsoleError):
        blockers.append("invalid_review_policy")
    return blockers


def _configured_approval(effective, bindings, object_id, uploader):
    reviewers = eligible_tuple_reviewers(bindings, object_id=object_id, uploader_id=uploader)
    ids = {str(row.get("reviewer_id") or "") for row in reviewers}
    return configured_approval(effective, ids, uploader_id=uploader)[0]


def evaluate(
    console,
    *,
    forbidden_identity: Callable[[str], bool],
    snapshot_id: str,
    envelope: dict[str, Any] | None = None,
    objects: list[dict[str, Any]] | None = None,
    bindings: list[dict[str, Any]] | None = None,
    fragments: list[dict[str, Any]] | None = None,
    object_id: str | None = None,
) -> dict[str, Any]:
    """Read the existing technical gates without action authorization."""
    context_supplied = objects is not None
    envelope = console._formation_envelope(snapshot_id, envelope=envelope)
    if envelope.get('decision_graph'):
        envelope = console._tree_envelope(snapshot_id, envelope=envelope)
    if console.snapshot_is_published(snapshot_id):
        return {
            "snapshot_id": snapshot_id,
            "publish_allowed": False,
            "state": "published",
            "blockers": ["already_published"],
            "g2": "PASS",
            "publishable_object_ids": [],
            "publishable_object_count": 0,
            "four_eyes_advice_count": _four_eyes_advice_count(console, snapshot_id, envelope),
        }
    if envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
        return {
            "snapshot_id": snapshot_id,
            "independence_satisfied": False,
            "tuple_authorization": False,
            "four_eyes_required": False,
            "four_eyes_satisfied": True,
            "envelope_review_passes_authorizes": False,
            "publish_allowed": False,
            "state": envelope["state"],
            "blockers": ["pre_review_processing_incomplete"],
            "g2": (
                "PASS"
                if is_g2_locator(envelope.get("immutable_storage_locator"))
                else "BLOCKED"
            ),
            "object_contracts": [],
            "publishable_object_ids": [],
            "publishable_object_count": 0,
        }
    objects = console.snapshot_objects(snapshot_id) if objects is None else list(objects)
    all_bindings = (
        console.object_review_bindings(snapshot_id, objects=objects)
        if bindings is None
        else list(bindings)
    )
    bindings = [
        row
        for row in all_bindings
        if row.get("valid") and row.get("decision") == "approve"
        and (object_id is None or row.get("object_id") == object_id)
    ]
    review_path = review_path_for_klasse(envelope["class"])
    approved_ids = {str(row.get("object_id") or "") for row in bindings}
    publishable = [
        obj
        for obj in objects
        if obj.get("object_type") != "document"
        and not is_structural_projection(obj)
        and str(obj.get("object_id") or "") in approved_ids
        and (obj.get("governance") or {}).get("validation_status") == "approved"
    ]
    uploader = envelope.get("uploader_account_id")
    uploader = uploader if isinstance(uploader, str) and uploader.strip() else ""
    blockers: list[str] = []
    if not uploader:
        # Sherlock-voorwaarde 3: lege of ontbrekende uploader MOET fail-closed.
        blockers.append("uploader_identity_missing")
    if incomplete(envelope) and fragments is None and not context_supplied:
        try:
            fragments = stored_extraction(envelope)
        except ConsoleError:
            fragments = None
    if incomplete(envelope, objects=objects, bindings=all_bindings, fragments=fragments):
        blockers.append("source_formation_incomplete")
    independence = any(row.get("reviewer_id") != uploader for row in bindings)
    policy = envelope.get("review_policy")
    if policy is not None:
        blockers.extend(_policy_blockers(console, policy, envelope, objects, forbidden_identity))
        independence = True
    review_configuration = None
    if policy is None and envelope.get("review_configuration") is not None:
        # 2b-3: de poort leest de opgeslagen B10-configuratie; alleen ``chosen`` wijzigt het gedrag.
        effective = effective_configuration({**envelope, "uploader_account_id": uploader})
        if effective["needs_choice"]:
            blockers.append("review_configuration_invalid")
        elif effective["source"] == "chosen":
            review_configuration = envelope["review_configuration"]
            # Review #631 A/A2 (Metis optie b): elk publiceerbaar object én elk object met een
            # open reviewplicht (dezelfde set als de readiness telt) MOET de regel van het contract halen.
            duty_fragments = fragments
            if duty_fragments is None and not context_supplied:
                try:
                    duty_fragments = stored_extraction(envelope)
                except ConsoleError:
                    duty_fragments = None
            # Zonder brontekst zijn open plichten onzichtbaar: dan MOET de check dicht (fail-closed).
            if duty_fragments is None and review_path != "boom":
                blockers.append("review_configuration_source_text_unavailable")
                independence = False
            else:
                counted = {str(obj.get("object_id") or "") for obj in publishable}
                counted.update(
                    duty["object_id"] for duty in review_duties(
                        objects, review_path=review_path, bindings=all_bindings, fragments=duty_fragments,
                    ) if object_id is None or duty["object_id"] == object_id
                )
                independence = bool(counted) and all(
                    _configured_approval(effective, all_bindings, candidate_id, uploader)
                    for candidate_id in counted
                )
    blockers.extend(publication_issues(envelope, objects))
    if any((o.get("metadata") or {}).get("decision_graph_contract") for o in objects) and "decision_graph" not in envelope:
        blockers.append("decision_graph_missing")
    try:
        verify_source_evidence(console, envelope, fragments=fragments)
    except (ValueError, OSError):
        blockers.append("decision_graph_source_evidence_mismatch")
    context_blockers = context_issues(objects)
    if context_blockers and (object_id is None or object_id in context_blockers):
        blockers.append("source_context_review_incomplete")
    if not independence:
        blockers.append("second_named_reviewer_required")
    if not bindings:
        blockers.append("object_tuple_required")
    four_eyes_needed = False
    four_eyes_ok = True
    contracts = []
    if review_path != "boom" and publishable and fragments is None:
        if context_supplied:
            blockers.append("source_lineage_unavailable")
        else:
            try:
                source_path, _ = console._verified_source_bytes(envelope)
                fragments = console._read_source_fragments(envelope, source_path)
            except (ConsoleError, ValueError, OSError):
                blockers.append("source_lineage_unavailable")
    for obj in publishable:
        contract = four_eyes_v1.publish_authorization_contract(
            obj=obj,
            bindings=bindings,
            uploader_id=uploader,
            immutable_locator=envelope.get("immutable_storage_locator"),
            review_path=review_path,
            fragments=fragments,
            review_configuration=review_configuration,
        )
        contracts.append(contract)
        # D-SEC-3: het contract beslist; de console filtert NOOIT zelf.
        blockers.extend(contract["authorization_blockers"])
        if not contract["authorization_ok"] and not contract["authorization_blockers"]:
            blockers.append("publish_authorization_contract_refused")
        if contract["four_eyes_required"]:
            four_eyes_needed = True
            if not contract["four_eyes_satisfied"]:
                four_eyes_ok = False
    if four_eyes_needed and not four_eyes_ok:
        blockers.append("four_eyes_required")
    source_blocker = _source_blocker(console, envelope)
    if source_blocker:
        blockers.append(source_blocker)
    if any(schema_errors(obj, console.schema_path) for obj in publishable):
        blockers.append("prepublication_schema_invalid")
    unique = list(dict.fromkeys(blockers))
    g2_blocked = any(code in {
        "blocked_pending_immutable_locator",
        "g2_source_store_unavailable",
        "g2_source_checksum_mismatch",
        "g2_source_verification_failed",
    } for code in unique)
    return {
        "snapshot_id": snapshot_id,
        "independence_satisfied": independence,
        "tuple_authorization": bool(contracts) and all(c["tuple_authorization"] for c in contracts),
        "four_eyes_required": four_eyes_needed,
        "four_eyes_satisfied": four_eyes_ok if four_eyes_needed else True,
        "envelope_review_passes_authorizes": False,
        "publish_allowed": not unique and bool(publishable),
        "state": envelope["state"],
        "blockers": unique,
        "g2": "BLOCKED" if g2_blocked else "PASS",
        "object_contracts": contracts,
        "four_eyes_advice_count": _four_eyes_advice_count(
            console, snapshot_id, envelope, objects=objects, bindings=bindings,
        ),
        "publishable_object_ids": [obj["object_id"] for obj in publishable],
        "publishable_object_count": len(publishable),
    }


def _four_eyes_advice_count(console, snapshot_id, envelope, *, objects=None, bindings=None):
    """Every current risky passage whose advice is not followed, whatever else blocks publication."""
    objects = console.snapshot_objects(snapshot_id) if objects is None else objects
    if bindings is None:
        bindings = [row for row in console.object_review_bindings(snapshot_id)
                    if row.get("valid") and row.get("decision") == "approve"]
    uploader = envelope.get("uploader_account_id")
    uploader = uploader if isinstance(uploader, str) and uploader.strip() else ""
    try:
        effective = effective_configuration({**envelope, "uploader_account_id": uploader})
    except (ValueError, KeyError):
        effective = {"source": None}
    configuration = envelope.get("review_configuration") if effective.get("source") == "chosen" else None
    return sum(four_eyes_advice_unfollowed(obj, bindings, uploader_id=uploader, review_configuration=configuration)
               for obj in objects if advice_applies(obj))
