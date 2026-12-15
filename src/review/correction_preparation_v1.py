"""Build a source-checked revision without writing history, bindings or audit events."""
from __future__ import annotations

from copy import deepcopy

from src.console_error import ConsoleError
from src.integrity_kernel import schema_errors, stamp_canonical_hashes
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.revision_workflow import create_revision, revise_object
from src.vorming import knowledge_materialisation_v1 as materialisation
from src.vorming import source_bound_fields_v2
from src.vorming.admission_gate_v1 import admission_of, apply_admission_gate
from src.vorming.decision_graph_v1 import apply_graph_admission
from src.vorming.decision_unit_construction_v1 import KEY as LEGACY_UNIT_KEY, _formed_by_route
from src.vorming.passage_register_v1 import apply_passage_register
from src.vorming.semantic_transform_generic_v1 import _fragment_ref


def has_legacy_unit_evidence(target):
    """Legacy tree units require the revision kernel's retirement check."""
    return bool((target.get("metadata") or {}).get(LEGACY_UNIT_KEY))


def _prepare_revision(console, target, patch, account, additional_source_fragments, source_repair_spec):
    correction_input = deepcopy(target)
    if (target.get('metadata') or {}).get('human_annotation'):
        raise ConsoleError('annotation_source_owned')
    correction_input['governance']['validation_status'] = 'revise'
    revised = create_revision(
        correction_input,
        patch,
        actor=account["username"],
        schema_path=console.schema_path,
        ledger=None,
        snapshot_id=None,
    )
    if additional_source_fragments:
        provenance = revised.setdefault("provenance", {})
        refs = list(provenance.get("source_fragments") or [])
        known = {str(ref.get("raw_object_id") or "") for ref in refs}
        for ref in additional_source_fragments:
            raw_id = str(ref.get("raw_object_id") or "")
            if raw_id and raw_id not in known:
                refs.append(deepcopy(ref))
                known.add(raw_id)
        provenance["source_fragments"] = refs
        stamp_canonical_hashes(revised)
        errors = schema_errors(revised, console.schema_path)
        if errors:
            raise ConsoleError("revision_schema_invalid", " | ".join(errors))
    # Repair provenance and cleanup are preparation, never later activations.
    if source_repair_spec is not None:
        revised["provenance"]["source_fragments"] = deepcopy(additional_source_fragments or [])
    revised.setdefault("metadata", {}).pop("review_passage", None)
    if revised.get("object_type") not in {"document", "heading"}:
        revised["object_type"] = "unclassified"
    revised.pop("confirmed_object_type", None)
    stamp_canonical_hashes(revised)
    return revised


def _admit_revision(console, envelope, target, current, revised, materialisation_decision):
    object_id = target["object_id"]
    fragments = None
    tree = review_path_for_klasse(envelope["class"]) == "boom"
    decision_tree_unit = tree and _formed_by_route(target)
    if has_legacy_unit_evidence(target):
        # Formation logic of the retired route is gone; a new selection needs a successor revision.
        raise ConsoleError("decision_unit_legacy_revision_retired")
    if not tree or decision_tree_unit:
        source_path, _ = console._verified_source_bytes(envelope)
        fragments = console._read_source_fragments(envelope, source_path)
        if materialisation_decision is not None:
            try:
                materialised = materialisation.materialise_knowledge_candidates(
                    [materialisation_decision], document_id=envelope["document_id"], fragments=fragments
                )[0]
            except materialisation.MaterialisationError as exc:
                raise ConsoleError("pre_review_llm_proposal_rejected", exc.code) from exc
            if revised["content"]["clean_text"] != materialised["clean_text"]:
                raise ConsoleError("materialisation_text_mismatch")
            revised["content"]["raw_text"] = materialised["clean_text"]
            semantic = revised.setdefault("metadata", {}).setdefault("semantic_passage", {})
            semantic.update(materialised["semantic_passage"])
            raw_by_id = {row["fragment_id"]: row for row in fragments}
            revised["provenance"]["source_fragments"] = [
                deepcopy(_fragment_ref(raw_by_id[fragment_id]))
                for fragment_id in materialised["source_fragment_ids"]
            ]
            stamp_canonical_hashes(revised)
        semantic = (revised.get("metadata") or {}).get("semantic_passage") or {}
        if semantic.get("selection_origin") == "proposal_selected":
            try:
                materialisation.validate_materialised_candidate(revised, fragments=fragments)
                if revised["content"].get("raw_text") != revised["content"]["clean_text"]:
                    raise ValueError("materialisation_raw_text_mismatch")
                source_bound_fields_v2.rebind_revision_evidence(target, revised, fragments=fragments)
            except (ValueError, KeyError, TypeError) as exc:
                raise ConsoleError(str(exc)) from exc
        peers = [
            revised if row.get("object_id") == object_id else row
            for row in current
        ]
        if decision_tree_unit:
            gated = apply_graph_admission(peers, source_hash=envelope["sha256"], graph=envelope.get("decision_graph"),
                               inventory=envelope.get("decision_graph_evidence"))
        else:
            gated = apply_admission_gate(
                peers,
                klasse=envelope["class"],
                fragments=fragments,
                document_version=envelope["version"],
                source_hash=envelope["sha256"],
            )
        revised = next(row for row in gated if row["object_id"] == object_id)
        if (semantic.get("selection_origin") == "proposal_selected" and not decision_tree_unit
                and not admission_of(revised)):
            raise ConsoleError("correction_admission_missing")
    else:
        peers = [revised if row.get("object_id") == object_id else row for row in current]
        apply_graph_admission(peers, source_hash=envelope["sha256"], graph=envelope.get("decision_graph"),
                   inventory=envelope.get("decision_graph_evidence"))
    return apply_passage_register([revised])[0], fragments


def prepare_correction(
    console, *, account, snapshot_id, target, current, patch, additional_source_fragments,
    materialisation_decision, source_repair_spec,
):
    revised = _prepare_revision(console, target, patch, account, additional_source_fragments, source_repair_spec)
    envelope = console._tree_envelope(snapshot_id)
    revised, fragments = _admit_revision(console, envelope, target, current, revised, materialisation_decision)
    if source_repair_spec is not None:
        # The construction kernel may reorder/expand raw references. Verify
        # its complete result, never new text against predecessor evidence.
        revised["provenance"]["source_fragments"] = console._verified_finalized_source_refs(
            snapshot_id, revised, revised["provenance"]["source_fragments"])
        revised["provenance"].update(console._source_repair_provenance_patch(source_repair_spec))
    revised = revise_object(target, revised, snapshot_id=snapshot_id,
                            reason=patch["reason"], actor=account["username"], force=True)
    stamp_canonical_hashes(revised)
    errors = schema_errors(revised, console.schema_path)
    if errors:
        raise ConsoleError("revision_schema_invalid", " | ".join(errors))
    return revised, envelope, fragments
