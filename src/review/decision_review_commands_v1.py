"""Graph commands use the existing snapshot transaction and audit log."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.vorming.decision_graph_v1 import graph_issues, review_target
from src.integrity_kernel import stable_hash, stamp_canonical_hashes
from src.review.review_ledger import append_event, read_events
from src.review.review_policy_v1 import project_policy
from src.review.revision_workflow import bump_patch

EVENT = "decision_review_command"


def execute(console: Any, **command: Any) -> dict[str, Any]:
    from src.console_error import ConsoleError
    if command.get("action") == "policy":
        raise ConsoleError("managed_participation_command_required")
    documents = getattr(console, "workflow_document_store", None)
    reviews = getattr(console, "workflow_review_store", None)
    if documents is None and reviews is None:
        return _execute(console, **command)
    from src.workflows.workflow_transaction_v1 import bind_workflow_stores, workflow_transaction_active
    if documents is None or reviews is None or workflow_transaction_active():
        raise ConsoleError("decision_review_independent_transaction_required")
    bind_workflow_stores(documents, reviews, getattr(console, "workflow_identity_store", None),
                         getattr(console, "workflow_remaining_store", None))
    prepared_header=console._envelope(command["snapshot_id"])
    console._require_role(command["actor_id"],'reviewer')
    if command["actor_id"] not in prepared_header.get('named_reviewers',[]):
        raise ConsoleError('reviewer_not_named_on_snapshot')
    duplicate=any(event.get('event_type')==EVENT and
        (event.get('details') or {}).get('snapshot_id')==command['snapshot_id'] and
        (event.get('details') or {}).get('command_id')==command['command_id']
        for event in read_events(console._ledger_path))
    if duplicate:
        with console._store_command(command['snapshot_id'],lock_row=True):
            return _execute(console,_receipt_only=True,**command)
    prepared_tree=console._tree_envelope(command["snapshot_id"],envelope=prepared_header)
    from src.vorming.decision_graph_v1 import verify_source_evidence
    try:
        verify_source_evidence(console,prepared_tree)
    except ValueError as error:
        raise ConsoleError(str(error)) from error
    with console._store_command(command["snapshot_id"], lock_row=True):
        return _execute(console, _prepared_header=prepared_header, _prepared_tree=prepared_tree, **command)


def _execute(console: Any, *, action: str, actor_id: str, snapshot_id: str,
             command_id: str, expected_revision: str, reason: str,
             policy: dict[str, Any] | None = None, graph: dict[str, Any] | None = None,
             _prepared_header=None, _prepared_tree=None, _receipt_only=False) -> dict[str, Any]:
    from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
    from src.utc_clock import utc_now
    if not command_id.strip() or len(command_id) > 128 or not expected_revision or not reason.strip():
        raise ConsoleError("decision_review_command_required")
    payload_hash = stable_hash({"action": action, "actor": actor_id, "snapshot": snapshot_id,
                               "reason": reason, "policy": policy, "graph": graph})
    prepared_header=_prepared_header or console._envelope(snapshot_id)
    prepared_tree=(_prepared_tree or console._tree_envelope(snapshot_id,envelope=prepared_header)) if not _receipt_only else None
    with console._store_write_lock():
        console._reload_store_locked()
        account = console._require_role(actor_id, "reviewer")
        envelope = deepcopy(console._envelope(snapshot_id))
        if actor_id not in envelope["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if console.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_working_revision_immutable")
        for event in read_events(console._ledger_path):
            d = event.get("details") or {}
            if event.get("event_type") == EVENT and d.get("snapshot_id") == snapshot_id and d.get("command_id") == command_id:
                if d.get("payload_hash") != payload_hash:
                    raise ConsoleError("decision_review_command_conflict")
                return {**deepcopy(d["result"]), "idempotent": True}
        if _receipt_only:
            raise ConsoleError('decision_review_command_conflict')
        if _prepared_tree is None:
            from src.vorming.decision_graph_v1 import verify_source_evidence
            try:
                verify_source_evidence(console,prepared_tree)
            except ValueError as error:
                raise ConsoleError(str(error)) from error
        current, revision = console.snapshot_objects_and_revision(snapshot_id)
        if revision != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
        old_policy = envelope.get("review_policy")
        prior_graph_hash = stable_hash(envelope.get("decision_graph"))
        if action not in {"graph", "confirm"} or not old_policy or "decision_graph" not in envelope:
            raise ConsoleError("decision_graph_not_available")
        bindings = deepcopy(console._bindings)
        history = console._load_objects(snapshot_id, remember=False)
        if '_document_inputs' in envelope:
            if envelope['_document_inputs'].get('tree')!=prepared_header['_document_inputs'].get('tree'):
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
            envelope['decision_graph_evidence']=prepared_tree['decision_graph_evidence']
        elif envelope.get('decision_graph_evidence')!=prepared_tree.get('decision_graph_evidence'):
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
        changed_routes = {}
        if action == "confirm":
            graph = envelope["decision_graph"]
            issues = graph_issues(graph, current, envelope["decision_graph_evidence"])
            if issues:
                raise ConsoleError("decision_graph_incomplete", ",".join(issues))
            # Confirming routes cannot substitute for this person's passage review.
            from src.review.review_duty_v1 import exact_current_approver_ids
            from src.review.source_context_review_v1 import role_of
            for obj in current:
                if obj.get("object_type") == "document" or role_of(obj):
                    continue
                from src.vorming.decision_graph_v1 import label_usage
                if label_usage(obj, graph):
                    continue
                if actor_id not in exact_current_approver_ids(obj, console.object_review_bindings(snapshot_id)):
                    raise ConsoleError("decision_graph_passage_review_required")
            target = review_target(graph, current, old_policy)
            rows = envelope.get("decision_graph_reviews", [])
            envelope["decision_graph_reviews"] = [r for r in rows if r["reviewer_id"] != actor_id] + [
                {"reviewer_id": actor_id, "target": target, "at": utc_now(), "reason": reason}]
        elif action == "graph":
            if (prepared_tree.get("decision_tree_formation") or {}).get("route") == "decision-tree-annotation-v1":
                expected = annotated_graph_for_review(prepared_tree, current)
                if graph != expected:
                    raise ConsoleError("decision_graph_annotation_correction_required")
            issues = graph_issues(graph, current, envelope["decision_graph_evidence"])
            # Incomplete structure may be saved for repair, malformed or
            # ungrounded claims may not become a draft graph.
            invalid = [i for i in issues if any(t in i for t in ("invalid", "mismatch", "stale", "evidence_missing", "not_literal"))]
            if invalid:
                raise ConsoleError("decision_graph_invalid", ",".join(invalid))
            from src.vorming.decision_graph_v1 import route_contexts
            contexts = route_contexts(graph, current)
            changed_routes = {o["object_id"]: contexts[o["object_id"]] for o in current
                              if o["object_id"] in contexts and (o.get("metadata") or {}).get("route_context_hash") != contexts[o["object_id"]]}
            envelope["decision_graph"] = deepcopy(graph)
            envelope["decision_graph_reviews"] = []
        # A hash-bound document revision serializes envelope-only changes with
        # concurrent object/review/publication commands on every storage backend.
        updated = []
        for original in current:
            if original.get("object_type") != "document" and original["object_id"] not in changed_routes:
                continue
            obj = deepcopy(original)
            obj["object_version"] = bump_patch(obj["object_version"])
            if obj["object_id"] in changed_routes:
                obj.setdefault("metadata", {})["route_context_hash"] = changed_routes[obj["object_id"]]
                for node in envelope["decision_graph"]["nodes"]:
                    if node["object_id"] == obj["object_id"]:
                        node["object_version"] = obj["object_version"]
            if obj["object_id"] in changed_routes:
                project_policy([obj], old_policy)
                obj["governance"]["validation_status"] = "needs_review"
                for b in bindings.get(snapshot_id, []):
                    if b["object_id"] == obj["object_id"]:
                        b["valid"] = False
            if obj.get("object_type") == "document":
                obj.setdefault("metadata", {})["decision_review_revision"] = command_id
            stamp_canonical_hashes(obj)
            updated.append(obj)
        from src.vorming.decision_graph_v1 import apply_graph_admission
        from src.vorming.passage_register_v1 import apply_passage_register
        projected = {o["object_id"]: deepcopy(o) for o in current}
        projected.update({o["object_id"]: o for o in updated})
        gated = apply_graph_admission(list(projected.values()), source_hash=envelope["sha256"],
                           graph=envelope["decision_graph"], inventory=envelope["decision_graph_evidence"])
        gated = apply_passage_register(gated)
        prior = {o["object_id"]: o for o in current}
        from src.review.revision_workflow import knowledge_revision, revise_object
        for obj in gated:
            previous = prior[obj["object_id"]]
            if obj != previous:
                if knowledge_revision(previous) and obj["object_version"] != previous["object_version"]:
                    obj = revise_object(previous, obj, snapshot_id=snapshot_id, actor=actor_id, reason=reason, force=True)
                history.append(obj)
        envelopes = deepcopy(console._envelopes)
        if '_document_inputs' in envelope:
            from src.workflows.processing_archives_v1 import TREE_FIELDS
            envelope={k:v for k,v in envelope.items() if k not in TREE_FIELDS}
        envelopes[snapshot_id] = envelope
        result = {"snapshot_id": snapshot_id, "action": action, "command_id": command_id, "idempotent": False}
        console._commit_prepared_store(objects=(snapshot_id, history), envelopes=envelopes,
            bindings=bindings, expected_revision=revision, snapshot_id=snapshot_id,
            ledger_fn=lambda: append_event(console._ledger_path, event_type=EVENT,
                object_id=snapshot_id, object_version="", actor=account["username"],
                details={"snapshot_id": snapshot_id, "command_id": command_id, "payload_hash": payload_hash,
                         "prior_graph_hash": prior_graph_hash, "graph_hash": stable_hash(envelope.get("decision_graph")),
                         "prior_policy": old_policy, "policy": envelope.get("review_policy"),
                         "reason": reason, "actor_account_id": actor_id, "result": result}))
        return result

def annotated_graph_for_review(envelope, objects):
    """Review may acknowledge a sealed graph and bind its current passage versions."""
    graph = deepcopy(envelope["decision_graph"])
    versions = {obj["object_id"]: obj["object_version"] for obj in objects}
    for node in graph["nodes"]:
        node["object_version"] = versions[node["object_id"]]
    graph["unresolved"] = [code for code in graph["unresolved"] if code != "human_route_confirmation_required"]
    return graph
