"""Read the exact Review queues and rows expected by the view check."""
from __future__ import annotations

from typing import Any
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.review_duty_v1 import review_duty_for, reviewer_route_for
from src.review.source_context_review_v1 import role_of
from src.review.review_disposition_v1 import definitive_review_disposition
from src.publication.publication_readiness_v1 import review_followup_queues


def _review_inventory_selection(objects, *, review_path, bindings, reviewer_id, task, fragments,
                                source_only=False, followup_tasks=None, pending_object_ids=frozenset()):
    """Classify the rows one Review list shows; the page and the view check share this selection."""
    from src.vorming.source_accountability_v1 import is_source_record, evidence_of
    from src.review.knowledge_object_state_v1 import derive_ko_state, is_definitively_approved, is_knowledge_object
    if followup_tasks is None:
        from src.vorming.source_containers_v1 import source_accountability
        projection = source_accountability(objects, review_path=review_path, bindings=bindings, fragments=fragments)
        followup_tasks = {str(obj["object_id"]): name for name, rows in
                          review_followup_queues(objects, review_path=review_path, projection=projection).items()
                          for obj in rows}
    personal_knowledge = task == "inventory" and not source_only
    selected = []
    disposition_ids = []
    # Source handling keeps already handled source rows visible (collapsed) as accountability;
    # they are no open work, so they stay out of the worklist, its count and its pages.
    handled_sources = []
    bindings_by_object = {}
    for binding in bindings or ():
        bindings_by_object.setdefault(binding.get("object_id"), []).append(binding)
    for obj in objects:
        if obj.get("object_type") == "document":
            continue
        if source_only and not is_source_record(obj):
            continue
        if bindings is None:
            duty = review_duty_for(obj, review_path=review_path, bindings=None, fragments=fragments)
            route_task = ""
            if duty:
                route_task = "second_review" if duty["stage"] == "second_review" else str(duty["lane"])
        else:
            route = reviewer_route_for(obj, review_path=review_path, bindings=bindings, reviewer_id=reviewer_id, fragments=fragments)
            route_task = ""
            if route:
                route_task = str(route["canonical_task"]) if route["actionable"] else "waiting"
        object_id = str(obj.get("object_id") or "")
        disposition = definitive_review_disposition(obj)
        category = ("repair" if followup_tasks.get(object_id) == "repair" else
                    route_task or followup_tasks.get(object_id) or "handled")
        if followup_tasks.get(object_id) == "disposition":
            disposition_ids.append(object_id)
            if task == "disposition":
                category = "disposition"
        if personal_knowledge and (
            object_id in pending_object_ids or route_task not in {"batch", "contextual", "second_review"}
            or category != route_task or is_source_record(obj) or not is_knowledge_object(obj, review_path)
        ):
            continue
        if (task == "disposition" and not source_only and category == "handled" and is_source_record(obj)
                and (evidence_of(obj).get("version") == "source-accountability-v2" or role_of(obj))):
            handled_sources.append((obj, category, disposition))
            continue
        if task != "inventory" and category != task:
            continue
        if category == "handled" and disposition["outcome"] == "approved":
            state = derive_ko_state(obj, review_path=review_path,
                                    bindings=bindings_by_object.get(object_id, ()), fragments=fragments)
            if is_definitively_approved(state):
                continue
        selected.append((obj, category, disposition))
    return selected, handled_sources, disposition_ids


def review_check_rows(console, snapshot_id: str, *, reviewer_id: str) -> dict[str, Any]:
    """Pages and rows the view check must see: the personal list and source handling."""
    from src.review.proportionate_review_v1 import review_queue_page
    from src.vorming.source_accountability_v1 import is_source_record
    envelope = console._envelope(snapshot_id)
    review_path = review_path_for_klasse(envelope["class"])
    from src.review.review_passage_read_v1 import read_review_document
    inputs = read_review_document(console, console._account(reviewer_id), snapshot_id)
    objects, bindings, fragments = inputs.objects, inputs.bindings, inputs.fragments
    pages, expected, sources = [], [], []
    for task in ("inventory", "disposition"):
        selected, handled, _ids = _review_inventory_selection(
            objects, review_path=review_path, bindings=bindings, reviewer_id=reviewer_id, task=task,
            fragments=fragments, pending_object_ids=inputs.pending_object_ids)
        first, navigation = review_queue_page(selected, snapshot_id, task, 1)
        count = -(-len(selected) // len(first)) if navigation else 1
        pages += [{"task": task, "queue_page": number} for number in range(1, count + 1)]
        for obj, _category, _disposition in [*selected, *handled]:
            object_id = str(obj["object_id"])
            if object_id not in expected:
                expected.append(object_id)
                if is_source_record(obj):
                    sources.append(object_id)
    return {"pages": pages, "expected_ids": expected, "source_ids": sources}
