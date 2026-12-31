"""Read-only CSV projections of recorded evidence, never a pipeline replay."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.forensic_trace_v1 import (
    HUMAN_FORMATION_REF_FILE,
    human_source_basis, project_human_source_blocks,
    CSV_FIELDS, _escape_formula, classified_rejections, project_source_blocks,
    rows_for_export, select_producing_run,
)
from src.vorming.processing_diagnostics_v1 import passage_export_rows
from src.vorming.source_bound_fields_v2 import bound_values


VERSION = "processing-evidence-export-v16"
PROJECTOR_VERSION = "processing-evidence-export-v16"
COMMON = ("snapshot_id", "objects_revision")
SCHEMAS = {
    "validator_inputs": ("artifact_id", "reference", "validator_input"),
    "blockage_report": ("report",),
    "processing_trace": ("trace",),
    "source_usage": ("object_id", "object_version", "container", "kind", "reason", "target_ids", "accounted", "policy_version", "role", "closure", "human_action"),
    "formation_tasks": ("task_id", "section_path", "target_spans", "phase", "status", "policy_version"),
    "formation_progress": ("formation_state", "planned_task_count", "terminal_task_count", "pending_task_count",
                           "failed_task_count", "partial_task_count", "not_started_task_count",
                           "unknown_pending_count", "pending_source_range_count", "pending_source_char_count",
                           "policy_version"),
    "formation_findings": ("call_id", "kind", "index", "reason_code", "spans", "requires_review", "finding", "proposed_object_type", "source_assessment_role", "evidence_span", "state", "evidence_kind"),
    "attempt_diagnostics": ("attempt_id", "state", "diagnostic", "evidence_kind"),
    "processing_recovery": ("authorization_id", "reason", "authorized_at", "source_hash", "source_version", "revision", "consumed_by", "consumed_at"),
    "processing_attempts": ("attempt_id", "command_id", "source_hash", "state", "started_at", "expires_at", "finished_at", "phase", "error_code", "validation_code", "processing_reference", "source_version", "kind", "retry_of", "limits", "transport", "retry_not_before", "replayed_call_id", "formation_progress_made"),
    "source_views": ("run_id", "fragment_id", "fragment_hash", "section_path", "heading", "source_page", "bbox", "source_locator", "raw_text", "clean_text", "source_text_view", "source_layout_findings"),
    "runs": ("run_id", "source_hash", "started_at", "finished_at", "outcome", "reason", "extractor_versions", "execution", "semantic_identity", "attempt_id", "production_commit_status"),
    "run_candidates": ("run_id", "object_id", "object_version", "canonical_hash", "origin", "structural"),
    "semantic_proposals": ("proposal_hash", "identity", "validation", "semantic_execution", "origin_execution", "replay_from_proposal_hash", "proposal", "evidence_kind"),
    "source_stages": ("object_id", "object_version", "stage", "text", "section_path", "source_checksum", "text_status"),
    "coverage": ("object_id", "object_version", "block_id", "start", "end", "selection_origin", "register_status", "gate_result", "model_decision_status", "offset_text_status", "formation_mode"),
    "recommendation_coverage": ("object_id", "object_version", "contract_version", "detection_completeness", "block_id", "start", "end", "text", "status", "scope_cue"),
    "proposal_fields": ("object_id", "object_version", "field", "value", "value_status", "stage", "producer_status", "contract_version", "source_span", "missing_reason"),
    "validation_findings": ("object_id", "object_version", "gate_result", "reason_code", "evidence_kind", "admission", "rule_execution_trace_status"),
    "context_evidence": ("object_id", "object_version", "context_scan", "expand_merge", "necessary_context_disposition", "source_context_review", "context_realization", "source_bound_context", "evidence_kind"),
    "source_blocks": ("block_id", "reconstruction_version", "map_start", "map_end", "kind", "fragment_id", "raw_start", "raw_end", "text", "source_page", "left_fragment_id", "right_fragment_id", "provenance", "recorded_reconstruction_version", "recorded_source_blocks_hash", "derived_source_blocks_hash"),
    "lineage": ("object_id", "object_version", "relation", "target_id", "start", "end", "locator", "page", "bbox", "raw_content_hash",
                "text", "left_fragment_id", "right_fragment_id"),
    "model_calls": ("run_id", "call_id", "task_id", "target_spans", "error_code", "failure_reason", "formation_status", "request", "raw_response", "stop_reason", "input_tokens", "output_tokens",
                    "output_text", "response_status", "requested_at", "deployed_commit", "proposal_hash", "evidence_kind"),
    "object_events": ("run_id", "object_id", "event_id", "timestamp", "event", "reason"),
    "reference_review": ("object_id", "source_range", "expected_type", "expected_context", "reviewer", "judgment"),
    "forensic_trace": CSV_FIELDS,
    "publication_refusals": ("refusal_snapshot_id", "recorded_at", "object_version", "verdict", "reason_codes", "revision_sha256", "store_status", "schema"),
}
FIELDS = (
    "proposed_type", "type_evidence_spans", "actor_of_scope", "recommended_action",
    "action_object_or_goal", "recommendation_evidence_span",
    "proposed_recommendation_semantics", "recommendation_semantics_evidence",
)


def _csv(fields: tuple[str, ...], rows: list[dict[str, Any]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="raise")
    writer.writeheader()
    for row in rows:
        cells = {}
        for field in fields:
            value = row.get(field)
            if isinstance(value, (dict, list, bool)):
                cell = json.dumps(value, ensure_ascii=False)
            else:
                cell = "" if value is None else str(value)
            if cell.lstrip().startswith(("=", "+", "-", "@")) or cell.startswith(("'", "\t", "\r", "\n")):
                cell = _escape_formula(cell)
            cells[field] = cell
        writer.writerow(cells)
    return output.getvalue().encode("utf-8-sig")


def _field_producer_status(bound: dict, obj: dict) -> str:
    if not bound:
        return "not_recorded"
    try:
        bound_values(bound, text=str((obj.get("content") or {}).get("clean_text") or ""),
                     proposed_type=str(obj.get("proposed_object_type") or "unclassified"),
                     context=((obj.get("metadata") or {}).get("source_bound_context") or {}).get("entries") or [])
    except ValueError as exc:
        return "stale_source_bound_proposal" if str(exc) == "source_bound_fields_stale" else "invalid_source_bound_proposal"
    return "source_bound_proposal"


def recorded_processing_tables(*, snapshot_id: str, revision: str, envelope: dict) -> dict:
    """The shared recorded metadata projection; no objects/source reconstruction."""
    names = ('processing_trace', 'processing_attempts', 'attempt_diagnostics',
             'semantic_proposals', 'formation_tasks', 'formation_progress',
             'formation_findings', 'model_calls', 'processing_recovery')
    tables = {name: [] for name in names}
    common = {'snapshot_id': snapshot_id, 'objects_revision': revision}
    def add(name, **values):
        tables[name].append({**common, **values})
    runs = envelope.get('quality_processing_runs') or []
    from src.vorming.processing_trace_v1 import processing_trace
    if "processing_attempts" in envelope:
        add("processing_trace", trace=processing_trace(envelope))
    recovery = envelope.get("processing_recovery")
    if recovery:
        add("processing_recovery", **{key: recovery.get(key) for key in SCHEMAS["processing_recovery"]})
    for attempt in envelope.get("processing_attempts") or []:
        if attempt.get("diagnostic"):
            add("attempt_diagnostics", attempt_id=attempt["attempt_id"], state=attempt["state"],
                diagnostic=attempt["diagnostic"], evidence_kind="attempt_evidence_not_admission_authority")
        add("processing_attempts", **{key: attempt.get(key) for key in SCHEMAS["processing_attempts"]})
    replay = envelope.get("semantic_replay") or {}
    if replay:
        add("semantic_proposals", **{key: replay.get(key) for key in SCHEMAS["semantic_proposals"] if key != "evidence_kind"},
            evidence_kind="stored_validated_proposal_not_raw_response")
    provider = replay.get("provider_evidence") or {}
    producing_run, _producing_run_status = select_producing_run(
        runs, replay.get("identity") if isinstance(replay.get("identity"), dict) else None)
    for task in provider.get("tasks") or []:
        add("formation_tasks", **{key: task.get(key) for key in SCHEMAS["formation_tasks"] if key != "policy_version"},
            policy_version=provider.get("task_policy"))
    if provider.get("task_policy"):
        from src.vorming.bounded_formation_v1 import formation_progress
        progress = provider.get("formation_progress") or formation_progress(provider)
        add("formation_progress",
            formation_state=provider.get("formation_state") or ("pending" if provider.get("formation_incomplete") else "complete"),
            **{key: progress.get(key) for key in SCHEMAS["formation_progress"]
               if key not in {"formation_state", "policy_version"}},
            policy_version=provider.get("task_policy"))
    root_provider = provider
    proposal = replay.get("proposal") if isinstance(replay.get("proposal"), dict) else {}
    for call, rejection, state in classified_rejections(root_provider, proposal):
        add("formation_findings", call_id=(call.get("response") or {}).get("id"),
            **{k: rejection.get(k) for k in SCHEMAS["formation_findings"] if k not in {"call_id", "evidence_kind", "state"}},
            state=state,
            evidence_kind="rejected_producer_proposal_not_approved_knowledge")
    providers = [root_provider, *(root_provider.get("supplementary_calls") or [])]
    for provider in providers:
        response = provider.get("response") or {}
        failed = provider.get("error_code") not in (None, "")
        if provider.get("version") == "semantic-provider-evidence-v1" or failed:
            formation = provider.get("formation") if isinstance(provider.get("formation"), dict) else {}
            add("model_calls", run_id=(producing_run or {}).get("run_id"),
                call_id=response.get("id"), task_id=provider.get("task_id"),
                target_spans=provider.get("target_spans") or [],
                error_code=provider.get("error_code"), failure_reason=provider.get("failure_reason"),
                formation_status=formation.get("status"),
                request=provider.get("request"),
                output_text=response.get("output_text"), response_status=response.get("status"),
                input_tokens=response.get("input_tokens"), output_tokens=response.get("output_tokens"),
                requested_at=provider.get("requested_at"), deployed_commit=provider.get("deployed_commit"),
                proposal_hash=replay.get("proposal_hash"),
                evidence_kind="origin_call_of_latest_saved_proposal_not_all_attempts")

    return tables


def _refusal_status(refusals, issues):
    """Manifest entry for publication_refusals; corrupt/unreadable records MOETEN be visible."""
    issues = list(issues or [])
    base = ("Publication refusals from the separate append-only refusal store (PostgreSQL table "
            "workflow.publication_refusals, the only refusal store since D6b); "
            "deduplicated per document, reasons and actor (fixed 10-minute window in PostgreSQL). "
            "Observation only, not a gate verdict.")
    corrupt = sum(1 for code in issues if code.startswith('corrupt_record:'))
    if refusals is None and issues:
        return ("unreadable", base + " Store unreadable: " + ", ".join(issues) + "; this table is incomplete.")
    if refusals is None:
        return ("not_recorded", base)
    if corrupt:
        return ("recorded_with_skipped_records",
                base + f" {corrupt} corrupt record(s) skipped and reported: " + ", ".join(issues) + ".")
    return ("recorded", base)


def processing_evidence_inputs(state, snapshot_id: str, *, task_store):
    """Use the same stored history and snapshot-bound readers for MCP and ZIP."""
    envelope = state._processing_history_envelope(snapshot_id)
    tasks = task_store(state.workflow_document_store)
    return dict(
        envelope=envelope,
        input_resolver=lambda ref: tasks.resolve_input(ref, expected_snapshot_id=snapshot_id),
        diagnostic_reader=tasks.diagnostic,
        source_reader=state._prepared_review_source if envelope.get("human_formation_ref") else None,
    )


def processing_evidence_tables(
    *, snapshot_id: str, revision: str, envelope: dict[str, Any],
    objects: list[dict[str, Any]], bindings=None, fragments=None, refusals=None, refusal_issues=None,
    input_resolver=None, diagnostic_reader=None, source_reader=None,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Project stored values; absent data is not reconstructed from current code."""
    # Exports never reread/reextract native sources. Only accepted retained
    # evidence may complete validation; absent historical inputs stay partial.
    source_inputs = "provided" if fragments is not None else "not_recorded"
    if fragments is None:
        from src.vorming.docling_contract_v1 import stored_fragments, DoclingError
        try:
            fragments = stored_fragments(envelope)
            if fragments is not None:
                source_inputs = "recorded"
        except DoclingError:
            fragments = []  # Retained evidence is present but unusable: fail closed.
            source_inputs = "invalid"
    tables: dict[str, list[dict[str, Any]]] = {name: [] for name in SCHEMAS}
    common = {"snapshot_id": snapshot_id, "objects_revision": revision}
    if envelope.get("processing_attempts"):
        from src.vorming.attempt_diagnostics_v1 import resolve_validator_input
        attempts = envelope["processing_attempts"]
        if diagnostic_reader is not None:
            attempts = [{**attempt, "diagnostic": diagnostic_reader(attempt)} for attempt in attempts]
            envelope = {**envelope, "processing_attempts": attempts}
        seen_inputs = set()
        for attempt in attempts:
            diagnostic = attempt.get("diagnostic") or {}
            reference = diagnostic.get("validator_input_ref")
            if reference and reference["artifact_id"] not in seen_inputs:
                data = resolve_validator_input(diagnostic,input_resolver)
                tables["validator_inputs"].append({**common,"artifact_id":reference["artifact_id"],
                    "reference":reference,"validator_input":data})
                seen_inputs.add(reference["artifact_id"])

    def add(name: str, **values: Any) -> None:
        tables[name].append({**common, **values})

    for name, rows in recorded_processing_tables(snapshot_id=snapshot_id, revision=revision, envelope=envelope).items():
        tables[name].extend(rows)
    # Refusal store (PostgreSQL table, or file store off-live): only this document's records, NOOIT another's.
    for record in refusals or []:
        if isinstance(record, dict) and record.get("snapshot_id") == snapshot_id:
            add("publication_refusals", refusal_snapshot_id=record.get("snapshot_id"),
                **{k: record.get(k) for k in SCHEMAS["publication_refusals"][1:]})
    runs = envelope.get("quality_processing_runs") or []
    for run in runs:
        for fragment in run.get("source_fragments") or []:
            add("source_views", run_id=run.get("run_id"), **{key: fragment.get(key) for key in SCHEMAS["source_views"] if key != "run_id"})
        add("runs", **{key: run.get(key) for key in SCHEMAS["runs"] if key != "production_commit_status"},
            production_commit_status="not_recorded")
        for candidate in run.get("candidates") or []:
            add("run_candidates", run_id=run.get("run_id"),
                **{key: candidate.get(key) for key in SCHEMAS["run_candidates"] if key != "run_id"})

    replay = envelope.get("semantic_replay") or {}
    provider = replay.get("provider_evidence") or {}
    providers = [provider, *(provider.get("supplementary_calls") or [])]
    from src.vorming.source_containers_v1 import partition, VERSION as CONTAINER_VERSION
    from src.review.beslisboom_path_v1 import review_path_for_klasse
    for source in partition(objects, review_path=review_path_for_klasse(str(envelope["class"])) if envelope.get("class") else "richtlijn",
                            bindings=bindings, fragments=fragments)["source"]:
        obj = source["record"]
        add("source_usage", object_id=obj["object_id"], object_version=obj["object_version"], container="source",
            **source["usage"], policy_version=CONTAINER_VERSION)
    for obj, row in zip([o for o in objects if o.get("object_type") != "document"], passage_export_rows(objects)):
        keys = {"object_id": row["object_id"], "object_version": row["object_version"]}
        content = obj.get("content") or {}
        admission = row["admission"]
        coverage = (obj.get("metadata") or {}).get("recommendation_coverage") or {}
        for entry in coverage.get("entries") or []:
            add("recommendation_coverage", **keys,
                contract_version=coverage.get("version"), detection_completeness=coverage.get("detection_completeness"),
                **entry["span"], text=entry.get("text"), status=entry.get("status"), scope_cue=entry.get("scope_cue"))
        context_review = row.get("source_context_review") or {}
        if context_review.get("role") or context_review.get("links") or context_review.get("issues"):
            add("context_evidence", **keys, source_context_review=context_review,
                evidence_kind="reviewer_confirmed_literal_source_context")
        for stage, container, field in (
            ("current_object_raw_text", content, "raw_text"),
            ("current_object_clean_text", content, "clean_text"),
            ("stored_admission_source_text", admission, "source_text_exact"),
        ):
            add("source_stages", **keys, stage=stage, text=container.get(field),
                text_status="recorded" if field in container else "not_recorded",
                section_path=row["section_path"], source_checksum=row["source"].get("source_checksum"))
        semantic = row["semantic_passage"]
        for mapped in semantic.get("source_mapping") or []:
            if mapped.get("kind") == "join_separator":
                add("lineage", **keys, relation="inserted_join_separator", text=mapped["text"],
                    left_fragment_id=mapped["left_fragment_id"], right_fragment_id=mapped["right_fragment_id"])
                continue
            add("lineage", **keys, relation="selected_raw_fragment_range", target_id=mapped.get("fragment_id"),
                start=mapped.get("raw_start"), end=mapped.get("raw_end"), page=mapped.get("source_page"), bbox=mapped.get("bbox"))
        for span in semantic.get("spans") or [{}]:
            add("coverage", **keys, **{k: span.get(k) for k in ("block_id", "start", "end")},
                selection_origin=row["selection_origin"], register_status=row["passage_register"].get("status"),
                gate_result=admission.get("gate_result"), model_decision_status="not_recorded",
                offset_text_status="original_block_text_not_recorded",
                formation_mode=semantic.get("formation_mode") or None)
            if span.get("block_id"):
                add("lineage", **keys, relation="selected_block_range", target_id=span["block_id"],
                    start=span.get("start"), end=span.get("end"))
        for fragment in (obj.get("provenance") or {}).get("source_fragments") or []:
            add("lineage", **keys, relation="stored_source_fragment", target_id=fragment.get("raw_object_id"),
                locator=fragment.get("source_locator"), page=fragment.get("page"),
                bbox=fragment.get("bbox"), raw_content_hash=fragment.get("raw_content_hash"))
        from src.vorming.source_bound_fields_v2 import KEY, FIELDS as BOUND_FIELDS
        bound = (obj.get("metadata") or {}).get(KEY) or {}
        if bound.get("version") == "source-bound-fields-v3":
            from src.vorming.source_bound_fields_v3 import FIELDS as BOUND_FIELDS
        producer_status = _field_producer_status(bound, obj)
        for field in dict.fromkeys((*FIELDS, *(BOUND_FIELDS if bound else ()))):
            evidence = (bound.get("evidence") or {}).get(field) or {}
            add("proposal_fields", **keys, field=field, value=admission.get(field),
                value_status="recorded" if field in admission else "not_recorded",
                stage="stored_admission", producer_status=producer_status,
                contract_version=bound.get("version"), source_span=evidence.get("span"),
                missing_reason=evidence.get("missing_reason"))
        if admission:
            for reason in admission.get("reason_codes") or [None]:
                add("validation_findings", **keys, gate_result=admission.get("gate_result"),
                    reason_code=reason, evidence_kind="stored_admission_summary_not_rule_trace",
                    admission=admission, rule_execution_trace_status="not_recorded")
            if "context_scan" in admission:
                scan = admission["context_scan"] or {}
                add("context_evidence", **keys, context_scan=scan,
                    expand_merge=admission.get("expand_merge"),
                    necessary_context_disposition=scan.get("necessary_context_disposition"),
                    context_realization=admission.get("context_realization"),
                    source_bound_context=(obj.get("metadata") or {}).get("source_bound_context"),
                    evidence_kind="stored_scan_not_verified_dependency_resolution")

    replay_components = {}
    if isinstance(replay.get("identity"), dict) and isinstance(replay["identity"].get("components"), dict):
        replay_components = replay["identity"]["components"]
    producing, _producing_run_status = select_producing_run(
        runs, replay.get("identity") if isinstance(replay.get("identity"), dict) else None)
    block_rows = []
    block_provenance = {"status": "unavailable"}
    fragments = (producing or {}).get("source_fragments") or []
    if envelope.get("human_formation_ref"):
        human = human_source_basis(envelope)
        if human is not None and source_reader is not None:
            _, source_ref = human
            try:
                retained = source_reader({**envelope, "_review_source_ref": source_ref})
            except ConsoleError:
                block_provenance = {"status": "unavailable"}
            else:
                block_rows = project_human_source_blocks(retained, source_ref)
                if block_rows:
                    block_provenance = {"status": "recorded"}
    elif fragments:
        rows, status = project_source_blocks(
            fragments, replay_components.get("reconstruction_version"), replay_components.get("source_blocks_hash"))
        block_rows = rows
        block_provenance = status
    for row in block_rows:
        add("source_blocks", **row)
    usable_rows = [row for row in block_rows if row.get("provenance") in {"verified_derived", "recorded"}]

    trace_rows, trace_availability, trace_limitation = rows_for_export(
        snapshot_id=snapshot_id, revision=revision,
        envelope={**envelope, "source_block_map": usable_rows, "reconstruction_provenance": block_provenance},
        objects=objects)
    for row in trace_rows:
        add("forensic_trace", **row)

    from src.vorming.blockage_diagnostics_v1 import blockage_report, revision_context
    if any(tables[name] for name in ('processing_attempts', 'semantic_proposals', 'validation_findings')):
        add('blockage_report', report=blockage_report({'revision':[revision_context(snapshot_id, revision, envelope)], **tables}))
    statuses = {
        "validator_inputs": ("recorded" if tables["validator_inputs"] else "not_recorded",
            "Exact validator input resolved from immutable references; stored once per artifact for offline replay."),
        "blockage_report": ("derived" if tables["blockage_report"] else "not_recorded",
            "Bounded recorded-evidence explanation, not current action permission or a new gate. Missing checks remain explicit."),
        "processing_trace": ("recorded" if "processing_attempts" in envelope else "not_recorded", "Bounded stored command/attempt/checkpoint projection; no source reconstruction, historical backfill or resume/publication authority. Observed independently from objects."),
        "source_usage": (
            "invalid" if source_inputs == "invalid" else "partial" if source_inputs == "not_recorded" else "derived",
            "Shared source accountability projection; not a new approval or clinical completeness proof. "
            + ("Authoritative retained source fragments are absent; literal validation and target closure are incomplete. No extraction was rerun."
               if source_inputs == "not_recorded" else
               "Retained source evidence is invalid; source usage fails closed to repair."
               if source_inputs == "invalid" else "Current supplied or validated retained fragments were used.")),
        "formation_tasks": ("recorded" if tables["formation_tasks"] else "not_recorded", "Bounded task observations; historical statuses are retained and pending findings determine current recovery."),
        "formation_progress": ("recorded" if tables["formation_progress"] else "not_recorded",
            "Current bounded-formation progress projected against the original task plan; recovery subtasks may have different task ids."),
        "formation_findings": ("recorded" if any("formation" in p for p in providers) else "not_recorded",
            "Versioned producer rejections; historical errors remain evidence after recovery. Not clinical validation or approval."),
        "attempt_diagnostics": ("recorded" if tables["attempt_diagnostics"] else "not_recorded", "Attempt-owned checkpoints, request/output, validator input and finding. Missing historical evidence is not reconstructed. Never admission/replay authority."),
        "processing_recovery": ("recorded" if tables["processing_recovery"] else "not_recorded", "One document-scoped authorization and its atomic consumption."),
        "processing_attempts": ("recorded" if "processing_attempts" in envelope else "not_recorded", "Durable retry outcomes; historical missing attempts are not reconstructed."),
        "source_views": ("recorded" if any("source_fragments" in run for run in runs) else "not_recorded", "Recorded original extraction and derived source views; no inferred historical layout evidence."),
        "runs": ("recorded" if "quality_processing_runs" in envelope else "not_recorded", "Stored processing runs; objects_revision identifies this export, not a historical run."),
        "run_candidates": ("recorded" if "quality_processing_runs" in envelope else "not_recorded", "Historical candidate identity; compare object_version AND canonical_hash before linking to current state."),
        "semantic_proposals": ("recorded" if replay else "not_recorded", "Latest saved replay record only; not the raw provider response or every attempt."),
        "source_stages": ("partial", "Current object text only; original extraction and reconstruction stages were not retained here."),
        "coverage": ("partial", "Stored selections and register status; does not establish which blocks were sent or explicitly assessed."),
        "recommendation_coverage": ("partial" if tables["recommendation_coverage"] else "not_recorded",
            "Source-derived potential recommendations and selection disposition; detector completeness and clinical recall are not proven."),
        "proposal_fields": ("partial", "Stored admission fields; field producers and intermediate transformations are not recorded."),
        "validation_findings": ("partial", "Stored results and reasons; no individual execution trace. No reason does not prove all checks passed."),
        "context_evidence": ("partial", "Stored context scan; include does not by itself prove that context was attached."),
        "source_blocks": (
            block_provenance["status"] if usable_rows else "not_recorded",
            "Human builds use their pinned, retained source view. Model builds use a derived map only when its reconstruction version and hash match the recorded replay."),
        "lineage": ("partial", "Object-to-block and object-to-fragment relations are separate; block-to-fragment mapping is source_blocks, not inferred from object text."),
        "model_calls": ("partial" if tables["model_calls"] else "not_recorded",
                        "Origin call of latest saved validated proposal only, also on replay; not a new call. "
                        "Request payload excludes HTTP headers. Output text is stored; full raw response, failed attempts "
                        "and stop reasons are not retained. Empty provider fields were not supplied. "
                        "Deployment identifies the origin call, not the current export or replay."),
        "object_events": ("not_exported", "This package does not read the review ledger and does not claim that no historical events exist."),
        "reference_review": ("not_exported", "A human reference assessment must be supplied separately; system review state is not a gold standard."),
        "forensic_trace": (trace_availability, trace_limitation),
        "publication_refusals": _refusal_status(refusals, refusal_issues),
    }
    manifest = [{**common, "schema_version": PROJECTOR_VERSION, "dataset": name + ".csv",
                 "row_count": len(tables[name]), "availability": statuses[name][0],
                 "limitation": statuses[name][1]} for name in SCHEMAS]
    return tables, manifest


def processing_evidence_zip(**kwargs: Any) -> bytes:
    tables, manifest = processing_evidence_tables(**kwargs)
    # Compact only the CSV revision columns. The projector/MCP version
    # independently identifies its expanded lineage schema.
    revision = kwargs["revision"]
    revision_id = "sha256:" + hashlib.sha256(revision.encode("utf-8")).hexdigest()
    common = ("snapshot_id", "revision_id")

    def compact(rows):
        return [{**{k: v for k, v in row.items() if k != "objects_revision"},
                 **({"schema_version": VERSION} if "schema_version" in row else {}),
                 "revision_id": revision_id} for row in rows]

    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        from src.vorming.blockage_diagnostics_v1 import revision_context
        archive.writestr("revision.csv", _csv(COMMON + ("revision_id", "source_hash", "source_version_sha256", "configuration_sha256"), [
            {**revision_context(kwargs['snapshot_id'], revision, kwargs['envelope']), "revision_id": revision_id}]))
        revision_manifest = {"snapshot_id": kwargs["snapshot_id"], "revision_id": revision_id,
                             "schema_version": VERSION, "dataset": "revision.csv", "row_count": 1,
                             "availability": "recorded", "limitation": "Exact opaque revision token for this export only."}
        archive.writestr("manifest.csv", _csv(common + ("schema_version", "dataset", "row_count", "availability", "limitation"),
                                              [revision_manifest, *compact(manifest)]))
        for name, fields in SCHEMAS.items():
            archive.writestr(name + ".csv", _csv(common + fields, compact(tables[name])))
        reference = kwargs["envelope"].get("human_formation_ref")
        if reference:
            archive.writestr(HUMAN_FORMATION_REF_FILE,
                             json.dumps({key: reference[key] for key in ("layout", "proof_id")}, sort_keys=True))
        if tables['blockage_report']:
            from src.vorming.blockage_diagnostics_v1 import blockage_summary
            archive.writestr('blockage_summary.txt', blockage_summary(tables['blockage_report'][0]['report']))
        for index, run in enumerate(kwargs.get("envelope", {}).get("quality_processing_runs") or []):
            extraction = run.get("document_extraction")
            if extraction is not None:
                # Complete structured evidence, not a lossy Markdown/CSV view.
                # Index is internal, so source-supplied names cannot escape ZIP.
                archive.writestr(f"extractions/{index:06d}.json", json.dumps(extraction, ensure_ascii=False, sort_keys=True))
        archive.writestr("README.txt", (
            f"Metis {VERSION}\n"
            f"Exported at: {datetime.now(timezone.utc).isoformat()}\n"
            "Read manifest.csv first. This is a read-only projection of stored evidence.\n"
            "For human builds, human_formation_ref.json identifies the active archived proof when recorded.\n"
            "CSV v14 adds blockage_report.csv and blockage_summary.txt. Current action checks are not rerun by ZIP export.\n"
            "CSV v11 adds forensic_trace.csv, a derived join of recorded evidence. It is not a new authority.\n"
            "CSV v10 adds formation_progress.csv with current planned, terminal and pending bounded-task counts.\n"
            "CSV v6 adds bounded attempt limits, transport observations and retry linkage; context evidence is retained.\n"
            "CSV v4 adds text, left_fragment_id and right_fragment_id to lineage.csv for inserted joins.\n"
            "CSV v3/v4: join snapshot_id + revision_id to revision.csv for the exact objects_revision.\n"
            "CSV v2 readers expecting objects_revision on every row must resolve this join.\n"
            "Current object revision is not a run ID or a production commit.\n"
            "No extraction, model inference or validation was rerun. No missing history was invented.\n"
            "Envelope evidence and object revision are not claimed to be an atomic historical pipeline snapshot.\n"
            "recorded with zero rows means explicitly stored empty; not_recorded means unavailable.\n"
            "partial means the dataset lacks the full historical trace; not_exported does not mean absent.\n"
            "CSV: UTF-8 BOM, comma delimiter, JSON for nested values. Formula-like cells have a leading apostrophe.\n"
            "Offsets retain their stored start/end values; do not apply them to current object text.\n"
        ))
    return output.getvalue()


def collect_blockage(console, *, actor_id, snapshot_id, current_checks=False, selected_attempt=None):
    """Read stored evidence for one authorized document without rerunning processing."""
    from src.vorming.source_selection_authorization_v1 import authorize
    from src.vorming.source_selection_v1 import assert_resume_configuration
    from src.vorming.blockage_diagnostics_v1 import blockage_report, code, revision_context
    from src.vorming.processing_trace_v1 import digest, mapping, runtime_identity
    header = console._envelope(snapshot_id)
    authorize(console, actor_id, header)
    envelope = console._processing_history_envelope(snapshot_id)
    if envelope is None:
        raise ConsoleError('unknown_snapshot')
    revision = console.objects_revision(snapshot_id)
    current = console.workflow_document_store.get_envelope(snapshot_id)
    if current is None:
        raise ConsoleError('unknown_snapshot')
    authorize(console, actor_id, current)
    tables = recorded_processing_tables(snapshot_id=snapshot_id, revision=revision, envelope=envelope)
    tables['revision'] = [revision_context(snapshot_id, revision, envelope)]
    checks = None
    if current_checks:
        before = stable_hash(header)
        checks = {'snapshot_id':snapshot_id, 'revision_sha256':digest(revision), 'source_hash':envelope.get('sha256'),
                  'observed_at':datetime.now(timezone.utc).isoformat(), 'runtime':runtime_identity(), 'errors':{}}
        with console.document_read_operation(retained_only=True):
            for name, call in (('processing', lambda: console.processing_status(snapshot_id, actor_id=actor_id)),
                               ('readiness', lambda: console.publication_readiness(snapshot_id))):
                try:
                    if name == 'readiness':
                        from src.vorming.source_extraction_record_v1 import stored_extraction
                        from src.vorming.docling_contract_v1 import stored_fragments
                        if stored_extraction(envelope) is None and stored_fragments(envelope) is None:
                            checks['errors'][name] = 'retained_source_not_recorded'
                            continue
                    checks[name] = call()
                except Exception as error:
                    checks['errors'][name] = code(getattr(error, 'code', None)) or 'check_unavailable'
            if mapping(checks.get('processing')).get('resume_allowed'):
                try:
                    assert_resume_configuration(console, envelope)
                except ConsoleError as error:
                    checks['processing']['resume_allowed'] = False
                    checks['errors']['resume_configuration'] = code(error.code) or 'check_unavailable'
        try:
            after = console._envelope(snapshot_id)
        except (ConsoleError, OSError, ValueError, TypeError, KeyError):
            checks['consistent'] = False
        else:
            # Revoked access is an access denial, not a partial diagnostic result.
            authorize(console, actor_id, after)
            try:
                checks['consistent'] = (console.objects_revision(snapshot_id) == revision and
                                        stable_hash(after) == before)
            except (ConsoleError, OSError, ValueError, TypeError, KeyError):
                checks['consistent'] = False
    return blockage_report(tables, checks=checks, selected_attempt=selected_attempt)
