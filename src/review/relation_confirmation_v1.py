"""Confirm structural and support relations within the caller's review transaction."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.integrity_kernel import stamp_canonical_hashes
from src.publication.publish_authorization_v1 import invalidate_for_object
from src.review import ko_transitions_v1
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.review_command_state_v1 import review_bindings_view
from src.review.revision_workflow import bump_patch, with_current_revision
from src.serving_relations_v1 import binding_relations, confirm_relation_set, is_closed_relation_type
from src.vorming.heading_parent_list_v1 import is_heading_object, parent_proposal_may_bind


def confirm_relations(
    console,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    relations: list[dict[str, Any]],
    expected_revision: str | None = None,
) -> dict[str, Any]:
    reviewer = console._require_role(actor_id, "reviewer")
    console._require_mutable_working_revision(snapshot_id)
    if actor_id not in console._envelope(snapshot_id)["named_reviewers"]:
        raise ConsoleError("reviewer_not_named_on_snapshot")
    current = console.snapshot_objects(snapshot_id, for_update=True)
    target, history, new_bindings = prepare_relation_confirmation(
        console, snapshot_id=snapshot_id, object_id=object_id,
        relations=relations, current=current, actor=reviewer["username"],
    )
    previous = next(row for row in current if row["object_id"] == object_id)
    ko_transitions_v1.apply_ko_event(
        current=previous, prepared=target, event="confirm_relations",
        review_path=review_path_for_klasse(console._envelope(snapshot_id)["class"]),
        after_bindings=new_bindings.get(snapshot_id, []),
    )
    console._commit_prepared_store(
        objects=(snapshot_id, history), bindings=new_bindings, expected_revision=expected_revision,
    )
    return deepcopy(target)


def _validated_relations(target, relations, current):
    for row in relations:
        if not is_closed_relation_type(row.get("relation_type")):
            raise ConsoleError("unknown_relation_type")
    try:
        confirmed = confirm_relation_set(relations)
    except ValueError as exc:
        raise ConsoleError("unknown_relation_type") from exc

    for row in confirmed:
        if row.get("relation_type") not in {"parent", "child"}:
            continue
        peer = next((item for item in current if item.get("object_id") == row.get("target_object_id")), None)
        if peer is None:
            continue
        if row["relation_type"] == "child":
            child, parent = target, peer
        else:
            child, parent = peer, target
        if is_heading_object(child) and is_heading_object(parent):
            if not parent_proposal_may_bind(child, parent, current):
                raise ConsoleError("invalid_parent_structure")
    return confirmed


def prepare_relation_confirmation(console, *, snapshot_id, object_id, relations, current, actor):
    """Prepare revisions and invalidations without committing the caller's review."""
    target = next((deepcopy(row) for row in current if row["object_id"] == object_id), None)
    if target is None:
        raise ConsoleError("unknown_object")
    confirmed = _validated_relations(target, relations, current)
    original_target = deepcopy(target)
    previous_relations = binding_relations(target)
    previous_child_relations = [
        row
        for row in previous_relations
        if row.get("relation_type") == "child"
    ]
    confirmed_parents = [
        row["target_object_id"]
        for row in confirmed
        if row.get("relation_type") == "child"
    ]
    if len(confirmed_parents) > 1:
        raise ConsoleError("multiple_parents_not_allowed")
    canonical_parent_changed = False
    if confirmed_parents:
        canonical_parent_changed = target.get("parent_object_id") != confirmed_parents[0]
        target["parent_object_id"] = confirmed_parents[0]
    elif previous_child_relations:
        canonical_parent_changed = target.get("parent_object_id") is not None
        target["parent_object_id"] = None
    if target.get("confirmed_relations") != confirmed or canonical_parent_changed:
        target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
    target["confirmed_relations"] = confirmed
    target = console._prepare_knowledge_revision(
        snapshot_id, original_target, target, reason="relation confirmation", actor=actor,
    )
    stamp_canonical_hashes(target)

    previous_children = {
        row["target_object_id"]
        for row in previous_relations
        if row.get("relation_type") == "parent"
    }
    confirmed_children = {
        row["target_object_id"]
        for row in confirmed
        if row.get("relation_type") == "parent"
    }
    peer_updates: list[dict[str, Any]] = []
    for child_id in previous_children | confirmed_children:
        peer = next((item for item in current if item.get("object_id") == child_id), None)
        if peer is None:
            continue
        if child_id in confirmed_children:
            desired_parent = object_id
        else:
            # Only undo the parent assignment that this relation created.
            # The child may have been re-parented independently since then.
            if peer.get("parent_object_id") != object_id:
                continue
            desired_parent = None
        if peer.get("parent_object_id") == desired_parent:
            continue
        updated_peer = deepcopy(peer)
        updated_peer["parent_object_id"] = desired_parent
        updated_peer["object_version"] = bump_patch(
            str(updated_peer.get("object_version") or "1.0")
        )
        updated_peer = console._prepare_knowledge_revision(
            snapshot_id, peer, updated_peer, reason="parent relation confirmation", actor=actor,
        )
        stamp_canonical_hashes(updated_peer)
        peer_updates.append(updated_peer)
    history = with_current_revision(console._load_objects(snapshot_id), target)
    history.extend(peer_updates)
    new_bindings = deepcopy(review_bindings_view(console))
    new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
    for peer in peer_updates:
        new_bindings[snapshot_id] = invalidate_for_object(
            new_bindings.get(snapshot_id, []), peer["object_id"]
        )
    return target, history, new_bindings
