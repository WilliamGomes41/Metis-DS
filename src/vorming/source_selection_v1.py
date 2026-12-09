"""Explicit processing command over existing durable source/attempt authority."""

from src.request_diagnostics_v1 import diagnostic_phase
from copy import deepcopy
from datetime import datetime
from statistics import median
from urllib.parse import urlencode

from src.operations_console_v1 import ConsoleError, PRE_REVIEW_BLOCKED, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.vorming.processing_retry_v1 import reserve, now, status
from src.vorming.processing_document_budget_v1 import projection as document_budget_projection


UNCHECKED = "volledigheid nog niet gecontroleerd"


def progress_attempt_key(attempt):
    # Older compact summaries record the start time but omit the attempt id.
    return attempt.get("attempt_id") or attempt.get("started_at") or ""


def authorize(console, actor_id, envelope):
    return authorize_account(console._account(actor_id, current=True), envelope)


def authorize_account(account, envelope):
    """The existing selection rule over explicitly supplied current identity/data."""
    actor_id = account["account_id"]
    if account.get("retirement"):
        raise ConsoleError("not_authenticated")
    if not {"researcher", "reviewer"}.intersection(account["roles"]):
        raise ConsoleError("researcher_role_required")
    if "researcher" not in account["roles"] and actor_id not in envelope.get("named_reviewers", []):
        raise ConsoleError("reviewer_not_named_on_snapshot")
    return account


def resume_contract_current(envelope):
    """A resume MAG NIET continue a checkpoint formed under another full contract identifier."""
    from src.vorming.semantic_proposal_contract_v1 import semantic_contract_version
    components = _resume_components(envelope)
    return components.get("semantic_contract_version") == semantic_contract_version(field_contract_v3=True)


def _resume_components(envelope):
    if envelope.get("processing_storage") == "task-v1":
        latest = next(reversed(envelope.get("processing_attempts") or []), {})
        diagnostic = latest.get("diagnostic") or {}
        if diagnostic.get("validator_input_ref"):
            return (diagnostic.get("semantic_identity") or {}).get("components") or {}
    return ((envelope.get("semantic_replay") or {}).get("identity") or {}).get("components") or {}


def assert_resume_configuration(console, envelope):
    """A resume continues a persisted V3 checkpoint, never a new strategy.

    Legacy checkpoints predate attempt configuration; their persisted replay
    model/contract remains the compatibility authority. Exact replay validates
    the remaining source/extractor/prompt/schema identity before model work.
    A new deployment may resume a compatible checkpoint; an already accepted
    attempt remains fenced by its full stored configuration.
    """
    from src.vorming.source_bound_fields_v3 import MODE
    current = configuration(console)
    components = _resume_components(envelope)
    if (current.get("mode") != MODE
            or str(current.get("model") or "").strip() != components.get("model_id")
            or "source-bound-fields-v3" not in components.get("semantic_contract_version", "")):
        raise ConsoleError("processing_resume_configuration_incompatible")
    if not resume_contract_current(envelope):
        raise ConsoleError("processing_resume_configuration_incompatible")
    previous = envelope.get("processing_configuration")
    if previous and any(previous.get(key) != current.get(key) for key in ("mode", "model", "docling")):
        raise ConsoleError("processing_resume_configuration_incompatible")
    return current


def require_model_selection_allowed(console, snapshot_id, envelope):
    from src.vorming.human_annotation_records_v1 import owns_source
    if owns_source(console, snapshot_id):
        raise ConsoleError('annotation_source_owned')
    from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
    require_annotation_command(envelope)


def reserve_selection(console, *, actor_id, snapshot_id, command_id, expected_revision):
    with console._reprocessing_transaction(snapshot_id):
        envelope = deepcopy(console._processing_command_envelope(snapshot_id,command_id=command_id))
        authorize(console, actor_id, envelope)
        require_model_selection_allowed(console, snapshot_id, envelope)
        if console.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_objects_must_not_be_rewritten")
        previous = next((a for a in envelope.get("processing_attempts", []) if a["command_id"] == command_id), None)
        if previous is not None:
            if (previous["actor_id"] != actor_id or previous["expected_revision"] != expected_revision
                    or previous["source_hash"] != envelope["sha256"]
                    or previous.get("source_version", envelope["version"]) != envelope["version"]):
                raise ConsoleError("processing_command_conflict")
            return deepcopy(previous), False
        objects, revision = console.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
        if revision != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
        if console._can_resume_formation(snapshot_id):
            kind = "resume"
        else:
            if (objects or console._bindings.get(snapshot_id)
                    or envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED):
                raise ConsoleError("pre_review_retry_existing_work")
            # A received-but-unformed document may legitimately produce only
            # retained source passages. Recovery has the same activation
            # contract as its first selection, not the legacy blocked retry's
            # additional requirement for an answer-bearing candidate.
            kind = "ingest" if envelope.get("received_source") else "retry"
        if envelope.get("successor_guard"):
            from src.review.decision_successor_v1 import assert_parent_current
            assert_parent_current(console, envelope)
        envelope["processing_configuration"] = (assert_resume_configuration(console, envelope)
                                                    if kind == "resume" else configuration(console))
        attempt, fresh = reserve(envelope, command_id=command_id, actor_id=actor_id,
                                 revision=revision, clock=now(), limits=console._processing_limits(), kind=kind)
        if fresh:
            attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
            from src.vorming.source_bound_fields_v3 import MODE
            supported_document_policy = (attempt["processing_configuration"].get("mode") == MODE
                and envelope["content_kind"] in {"html", "pdf"} and envelope["class"] != "beslisboom")
            durable_tasks = envelope.get("processing_storage") == "task-v1" and supported_document_policy
            attempt["dispatch"] = {"version": "source-dispatch-v2" if durable_tasks else "source-dispatch-v1", "state": "pending"}
            from src.vorming.processing_document_budget_v1 import enabled, authorize as authorize_document_budget
            if enabled() and supported_document_policy:
                if not durable_tasks:
                    raise ConsoleError("processing_document_budget_requires_task_storage")
                authorize_document_budget(attempt)
        console._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
        return deepcopy(attempt), fresh


def configuration(console):
    from src.vorming.docling_pdf_v1 import enabled
    from src.vorming.attempt_diagnostics_v1 import deployment_identity
    reader = getattr(console, "_processing_configuration_reader", None)
    return {**(reader() if reader else {"mode": "unbound", "model": None}),
            "docling": enabled(), "deployment": deployment_identity()}


def active_configuration(console):
    """RESV-1: the active configuration at a reservation point; fail-closed."""
    try:
        return configuration(console)
    except Exception as error:
        raise ConsoleError("processing_configuration_unavailable") from error


def _duration(start, end):
    try:
        return max(0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    except (ValueError, TypeError):
        return None


def comparable_observations(documents):
    """One pass over all documents: every complete first ingest attempt, grouped by route.

    Envelope-independent filters only (attempt state/kind, formation_incomplete,
    elapsed >= 1). Size ratio and configuration stay per envelope in ``estimate``.
    """
    groups = {}
    for prior in documents:
        prior_size = (prior.get("received_source") or {}).get("bytes")
        if not prior_size:
            continue
        if prior.get("semantic_replay", {}).get("provider_evidence", {}).get("formation_incomplete"):
            continue
        observations = prior.get('ingest_observations')
        if observations is None:
            observations = [attempt for attempt in prior.get("processing_attempts", [])
                            if attempt.get("state") == "succeeded" and attempt.get("kind") == "ingest"]
        for attempt in observations:
            elapsed = _duration(attempt.get("started_at"), attempt.get("finished_at"))
            if elapsed and elapsed >= 1:
                groups.setdefault((prior.get("content_kind"), prior.get("class")), []).append(
                    (prior_size, prior.get("processing_configuration"), elapsed / prior_size))
    return groups


def estimate(envelope, documents, *, observations=None):
    """Coarse range from recorded comparable full first attempts, never an SLA.

    Bytes are an imperfect size proxy. Reject dissimilar size/route/config and
    partial resumes; at least three observations are needed. No estimated
    duration is manufactured from a configured timeout. ``observations`` is the
    once-per-request result of ``comparable_observations(documents)``.
    """
    size = (envelope.get("received_source") or {}).get("bytes")
    groups = comparable_observations(documents) if observations is None else observations
    rates = []
    if size:
        for prior_size, prior_configuration, rate in groups.get((envelope.get("content_kind"), envelope.get("class")), ()):
            if .5 <= prior_size / size <= 2 and prior_configuration == envelope.get("processing_configuration"):
                rates.append(rate)
    if len(rates) < 3:
        return {"range_seconds": None, "sample_count": len(rates), "basis": "Onvoldoende vergelijkbare metingen."}
    central = median(rates) * size
    return {"range_seconds": [min(min(rates) * size, central * .5), max(max(rates) * size, central * 2)],
            "sample_count": len(rates), "basis": "Grove bandbreedte uit volledige eerdere pogingen en bestandsgrootte; broncomplexiteit kan afwijken."}


@diagnostic_phase("selection_projection")
def projection(console, *, actor_id, snapshot_id, documents, observations=None, processing=None):
    from pathlib import Path
    from src.vorming.source_accountability_v1 import is_source_record
    from src.vorming.admission_gate_v1 import is_admission_blocked
    envelope = console._processing_envelope(snapshot_id)
    authorize(console, actor_id, envelope)
    # The combined workspace may already own this exact document's problem read.
    # Reuse its disposable status instead of repeating the completeness checks.
    if processing is None:
        processing = console.processing_status(snapshot_id, actor_id=actor_id)
    attempt = next(reversed(envelope.get("processing_attempts") or []), {})
    budget_stopped = attempt.get("state") == "incomplete_budget"
    succeeded = bool(attempt.get("state") == "succeeded" or (not attempt and envelope.get("quality_processing_runs")))
    complete = succeeded and not processing["formation_incomplete"]
    # Zonder actuele controle MOET de status ongecontroleerd blijven, NOOIT voltooid.
    unchecked = succeeded and not processing.get("formation_checked", True)
    current = processing["state"]
    waiting = current == "running" and (attempt.get("dispatch") or {}).get("state") == "pending"
    state = ("wacht op uitvoering" if waiting else "bezig" if current == "running" else "onderbroken" if current in {"expired", "interrupted", "incomplete_budget"}
             else UNCHECKED if unchecked
             else "onderbroken" if (succeeded and not complete) else "mislukt" if current == "failed"
             else "voltooid" if complete else "nog niet gestart")
    if (attempt.get("dispatch") or {}).get("state") == "blocked":
        state = "vastgelopen"
    # Only an actual start form needs the legacy processing precondition.
    # Capture its rows and token together, retaining the original CAS contract.
    needs_revision = ((processing["retry_allowed"] or processing["resume_allowed"])
                      and state not in {"bezig", "wacht op uitvoering", "voltooid", UNCHECKED})
    if needs_revision:
        objects, revision = console.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
    else:
        objects, revision = console._read_current_objects(snapshot_id), ""
    elapsed = _duration(attempt.get("started_at"), attempt.get("finished_at") or now().isoformat())
    timing = estimate({**envelope, "processing_configuration": configuration(console)}, documents,
                      observations=observations)
    remaining = None
    if state == "bezig" and timing["range_seconds"] and elapsed is not None:
        lo, hi = timing["range_seconds"]
        # Once the observed upper bound is exceeded, do not show false zero ETA.
        if elapsed < hi:
            remaining = [max(0, lo - elapsed), hi - elapsed]
    candidates = [o for o in objects if o.get("object_type") not in {"document", "heading", "path"} and not is_source_record(o)]
    blocked = sum(is_admission_blocked(o) for o in candidates)
    evidence = (envelope.get("semantic_replay") or {}).get("provider_evidence") or {}
    formation_blockers = len(evidence.get("pending_rejections") or []) if processing["formation_incomplete"] else 0
    if state == "mislukt":
        formation_blockers += 1
    return {**document_budget_projection(attempt,now()), "snapshot_id": snapshot_id, "title": envelope["title"],
            "attempt_key": progress_attempt_key(attempt), "attempt_started_at": attempt.get("started_at"),
            "filename": (envelope.get("received_source") or {}).get("filename") or Path(envelope["binary_path"]).name,
            "version": envelope["version"], "bytes": (envelope.get("received_source") or {}).get("bytes"),
            "state": state, "blocked_reason": (attempt.get("dispatch") or {}).get("blocked_reason"),
            "required_action": (attempt.get("dispatch") or {}).get("required_action"), "attempt_succeeded": succeeded, "formation_complete": complete and not unchecked,
            "formation_checked": not unchecked,
            "phase": (attempt.get("diagnostic") or {}).get("phase") or attempt.get("phase") or "Nog niet gestart", "elapsed_seconds": elapsed,
            "deadline_seconds": _duration(now().isoformat(), attempt.get("expires_at")),
            "estimate": timing, "remaining_seconds": remaining, "candidates": len(candidates),
            "source_passages": sum(is_source_record(o) for o in objects), "blocked": blocked,
            "formation_blockers": formation_blockers,
            "review_available": len(candidates) > blocked,
            "can_start": processing["retry_allowed"] or processing["resume_allowed"],
            "budget_stopped": budget_stopped,
            "revision": revision,
            "progress": processing.get("formation_progress", {})}


def uses_annotation_card(envelope):
    return (envelope['class'] != 'beslisboom' or envelope.get('annotation_source_prepared')
            or (envelope.get('received_source') and not envelope.get('annotation_has_formed_work')
                and not envelope.get('processing_attempts')))


def assigned_annotation_recoveries(console, account, documents):
    from src.vorming import human_annotation_recovery_v1 as recovery
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction

    actor_id = account['account_id']
    annotation_documents = [doc['snapshot_id'] for doc in documents if doc.get('annotation_source_prepared')]
    recoveries = {}
    if annotation_documents:
        with workflow_read_transaction(console.workflow_document_store) as con:
            for row in recovery.pending(con, annotation_documents):
                if row['assignee_id'] == actor_id and not row['operator_role']:
                    recoveries.setdefault(row['snapshot_id'], []).append(recovery.action(row))
    for sid in console.published_snapshot_ids(list(recoveries)) if recoveries else ():
        del recoveries[sid]
    return recoveries


def attempt_state(attempt):
    state = attempt.get('state')
    if state == 'running' and attempt.get('expires_at') and datetime.fromisoformat(attempt['expires_at']) <= now():
        return 'expired'
    return state


def annotation_follow_up(envelope, recoveries, state):
    """Choose the action for this source version from the authorized overview."""
    from src.vorming.processing_retry_v1 import admission_closed

    started = envelope.get('annotation_source_started')
    if not uses_annotation_card(envelope) and (not started or state == 'running'):
        # The existing tree progress card follows the active preparation attempt.
        return 'legacy', []
    query = urlencode({'document': envelope['snapshot_id']})
    href = '/annotations?' + query
    running = state == 'running'
    if recoveries and not running:
        return 'recovery', recoveries
    if envelope.get('annotation_source_prepared'):
        kind = 'prepared'
        if envelope.get('annotation_has_formed_work'):
            if envelope.get('annotation_unsealed'):
                return 'correction', [{'label': 'Aanpassing afronden', 'href': href + '&overview=true'}]
            kind = 'read'
        return kind, [{'label': 'Annoteren', 'href': href}]
    if started:
        return 'preparing', [{'label': 'Annoteren', 'href': href}]
    if envelope.get('annotation_has_formed_work') or not envelope.get('received_source'):
        return 'new_version', []
    if running:
        return 'waiting', []
    if admission_closed():
        return 'closed', []
    return 'fresh', [{'label': 'Bron openen voor annotatie', 'href': href}]


def dashboard_formation_actions(console, account):
    """Personal, executable work for the current account and source version."""
    from src.vorming.human_annotation_source_v1 import progress

    actor_id = account['account_id']
    actions = []
    documents = console.source_selection_documents(actor_id=actor_id)
    recoveries = assigned_annotation_recoveries(console, account, documents)
    for envelope in documents:
        sid = envelope['snapshot_id']
        state = attempt_state(next(reversed(envelope.get('processing_attempts') or []), {}))
        if state == 'running':
            continue
        kind, links = annotation_follow_up(envelope, recoveries.get(sid, []), state)
        if kind != 'legacy':
            if kind == 'read':
                continue
            if kind == 'preparing':
                try:
                    current = progress(console, actor_id=actor_id, snapshot_id=sid)
                except ConsoleError as exc:
                    if exc.code in {'reviewer_not_named_on_snapshot', 'researcher_role_required', 'unknown_snapshot'}:
                        continue
                    raise
                if not current or not current.get('retry_allowed'):
                    continue
                links = [{**links[0], 'label': 'Bronvoorbereiding opnieuw proberen'}]
            actions.extend({'title': envelope['title'], 'version': envelope['version'], **link} for link in links)
        elif state in {'failed', 'expired', 'interrupted', 'incomplete_budget', 'succeeded'}:
            current = console.processing_status(sid, actor_id=actor_id)
            if (not (current['retry_allowed'] or current['resume_allowed'])
                    or state == 'succeeded' and not current.get('formation_checked')):
                continue
            actions.append({'title': envelope['title'], 'version': envelope['version'],
                            'label': 'Vorming hervatten', 'href': '/source-selection?' + urlencode({'document': sid})})
    return actions


def summary_projection(console, *, envelope, observations):
    """Stored progress only. Counts, review availability and start rights need detail."""
    from pathlib import Path
    attempt = next(reversed(envelope.get("processing_attempts") or []), {})
    current = attempt_state(attempt) or "not_recorded"
    succeeded = current == "succeeded" or (not attempt and envelope.get("source_fragment_count") is not None)
    waiting = current == "running" and (attempt.get("dispatch") or {}).get("state") == "pending"
    state = ("wacht op uitvoering" if waiting else "bezig" if current == "running"
             else "onderbroken" if current in {"expired", "interrupted", "incomplete_budget"}
             else "mislukt" if current == "failed" else UNCHECKED if succeeded else "nog niet gestart")
    if (attempt.get("dispatch") or {}).get("state") == "blocked":
        state = "vastgelopen"
    elapsed = _duration(attempt.get("started_at"), attempt.get("finished_at") or now().isoformat())
    timing = estimate({**envelope, "processing_configuration": configuration(console)}, [], observations=observations)
    remaining = None
    if state == "bezig" and timing["range_seconds"] and elapsed is not None and elapsed < timing["range_seconds"][1]:
        lo, hi = timing["range_seconds"]
        remaining = [max(0, lo-elapsed), hi-elapsed]
    evidence = (envelope.get("semantic_replay") or {}).get("provider_evidence") or {}
    return {**document_budget_projection(attempt,now()), "snapshot_id": envelope["snapshot_id"], "title": envelope["title"], "version": envelope["version"],
            "attempt_key": progress_attempt_key(attempt),
            "filename": (envelope.get("received_source") or {}).get("filename") or Path(envelope["binary_path"]).name,
            "bytes": (envelope.get("received_source") or {}).get("bytes"), "state": state, "blocked_reason": (attempt.get("dispatch") or {}).get("blocked_reason"),
            "required_action": (attempt.get("dispatch") or {}).get("required_action"),
            "attempt_succeeded": bool(succeeded), "formation_complete": False, "formation_checked": False,
            "phase": (attempt.get("diagnostic") or {}).get("phase") or attempt.get("phase") or "Nog niet gestart",
            "elapsed_seconds": elapsed, "deadline_seconds": _duration(now().isoformat(),attempt.get("expires_at")),
            "estimate": timing, "remaining_seconds": remaining, "candidates": None, "source_passages": None,
            "blocked": None, "formation_blockers": (envelope.get("pending_rejection_count") or 0) + int(state == "mislukt"),
            "review_available": False, "can_start": False, "revision": None,
            "budget_stopped": current == "incomplete_budget", "progress": envelope.get("formation_progress") or evidence.get("formation_progress") or {}}
