"""Explicit contracts for both live events and historical JSONL on read."""
from src.output_fields import fields, project
from src.request_diagnostics_v1 import COUNTERS, NO_PHASE, OVERFLOW, PHASES
from src.telemetry.hub import _clean


def _phase_values(values, shape):
    if not isinstance(values, dict):
        return None
    return {key: project(value, shape) for key, value in values.items()
            if key in {NO_PHASE, OVERFLOW} or all(name in PHASES for name in key.split('/'))}


_RUNTIME = fields("version instance pid runtime_id")
_BASE = fields("ts timestamp commit kind request_id trace_id attempt_id doc_ref", **_RUNTIME)
_REQUEST = fields("route method elapsed_ms")
_CAUSE = fields("type code sqlstate fingerprint", frames=[None])
_ERROR = fields("handled", causes=[_CAUSE], **_CAUSE)
_TIMING = fields("calls inclusive_ms exclusive_ms")
_ROLES = fields("population scope condition exception context evidence strength_label")
_PUBLICATION = fields("source_hash revision_sha256 authority omitted_item_count",
                      runtime=_RUNTIME, items=[fields("object_version content_hash")],
                      readiness=fields("publication_ready publish_allowed blockers_omitted", blockers=[None]))
_PROCESSING = fields("observed_request_id command_sha256 source_hash phase observation_kind")
_EVENTS = {
    "request_started": _REQUEST,
    "request_running": fields("phase phase_elapsed_ms", **_REQUEST),
    "request_finished": fields(
        "status outcome phase_tree_truncated db_json_bytes_by_phase_truncated unattributed_lower_bound_ms",
        **_REQUEST, error=_ERROR, counters=dict.fromkeys(COUNTERS),
        db=fields("db_connections db_queries db_json_bytes db_connect_ms db_query_ms badge_ms"),
        phases=dict.fromkeys(PHASES, _TIMING),
        phase_tree=lambda values: _phase_values(values, _TIMING),
        db_json_bytes_by_phase=lambda values: _phase_values(values, None)),
    "log_record": fields("level logger message", error=_ERROR),
    "unhandled_exception": fields("origin", error=_ERROR),
    "annotation_application_proposal_offered": fields("dropped", offered=_ROLES),
    "annotation_document_search": fields("role status offered"),
    "annotation_field_model_request": fields("task"),
    "annotation_field_search": fields("task status offered elapsed_ms"),
    "annotation_application_proposal_answered": fields(accepted=_ROLES, declined=_ROLES,
        tasks={f"K{index:02}": fields("accepted declined") for index in range(1, 14)}),
    "annotation_click_observed": fields("opening sample_id selectable_ms first_selection_ms"),
    "process_started": fields("python"),
    "telemetry_span_failed": fields("error_type"),
    "publication_refused": fields("verdict revision_sha256 omitted_reason_codes reason_codes_omitted authority",
                                  reason_codes=[None]),
    "publication_refusal_audit_failed": fields("stage error_class outcome authority"),
    "publication_refusal_audit_failed_suppressed": fields("cap"),
    **dict.fromkeys(("publication_checked", "publication_submitted", "publication_committed",
                     "publication_completed", "publication_boundary"), _PUBLICATION),
    **dict.fromkeys(("processing_reserved", "processing_command_reused", "processing_claimed",
                     "processing_checkpoint", "processing_finished", "processing_delivery_stopped"), _PROCESSING),
    **dict.fromkeys(("process_stopped", "telemetry_ready", "telemetry_unavailable",
                     "telemetry_not_configured", "telemetry_storage_unavailable",
                     "telemetry_crash_stacks_unavailable"), {}),
}


def export_event(event):
    # Reapply the same redaction and snapshot pseudonymization to older files.
    clean = _clean(event)
    name = clean.get("event")
    if not isinstance(name, str) or name not in _EVENTS:
        return {"event": "unknown", **project(clean, _BASE)}
    return {"event": name, **project(clean, _BASE), **project(clean, _EVENTS[name])}
