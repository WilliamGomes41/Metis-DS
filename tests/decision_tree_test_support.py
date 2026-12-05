"""Test double for the decision-tree model proposer.

It proposes one unit per source fragment with open roles and no connections,
so tests exercise the real contract, materialiser, constructor and review
graph without a provider. For a structured export it answers like a faithful
model, from the same request input a model receives. Production has no such
default: an unbound proposer fails closed.
"""
from __future__ import annotations

from src.vorming.decision_tree_construction_v1 import proposal_inputs
from src.vorming.decision_tree_proposal_v1 import CONTRACT


def historical_proposal_input(frozen):
    evidence_items = {key: {k: v for k, v in item.items() if k in {"kind", "text", "page", "bbox", "record"}}
                      for key, item in frozen["inventory"]["items"].items()}
    if frozen.get("kind") == "boom":
        # Request-only view: which exported item each text item is, so export_edge
        # records can be read. The recorded inventory itself is unchanged.
        for fragment in frozen["fragments"]:
            item = evidence_items.get(fragment["fragment_id"])
            if item is not None and item["kind"] == "text":
                item["record"] = {"export_id": fragment.get("boom_id"), "export_kind": fragment.get("boom_kind"),
                                  "bundle_id": fragment.get("bundle_id"), "bundle_role": fragment.get("bundle_role")}
    return {"source_blocks": proposal_inputs(frozen["fragments"]), "evidence_items": evidence_items}


def fragment_proposal(frozen):
    if frozen.get("kind") == "boom":
        from tests.semantic_fixture_support import export_tree_proposal
        return export_tree_proposal(historical_proposal_input(frozen)), "test-proposer"
    blocks = proposal_inputs(frozen["fragments"])
    units = []
    for fragment in frozen["fragments"]:
        text = " ".join(str(fragment.get("clean_text") or "").split())
        block = next((b for b in blocks if fragment["fragment_id"] in b["source_fragment_ids"]), None)
        if not text or block is None or block["text"].count(text) != 1:
            continue
        start = block["text"].index(text)
        units.append({"ref": f"u{len(units) + 1}", "role": "action", "selection": None, "entry": False,
                      "quoted_text": text,
                      "spans": [{"block_id": block["block_id"], "start": start, "end": start + len(text)}]})
    proposal = {"contract": CONTRACT, "units": units, "connections": [], "context_bindings": [],
                "result_bundles": [],
                "unresolved": [{"ref": f"r{i + 1}", "subject": u["ref"], "code": "role_ambiguous"}
                               for i, u in enumerate(units)]}
    return proposal, "test-proposer"


def annotation_entries(fragments, tree):
    """The graph a reviewer would draw on the frozen test source.

    Exports keep their stated items and branches; the first item is the entry
    question. PDF units follow the source fragments: the first is the entry
    action, the others are outcomes, and each drawn graphic connects the entry
    to the next fragment.
    """
    from src.vorming.human_annotation_decision_tree_v1 import empty_entries, export_entries
    inventory = tree["inventory"]
    if "branches" in tree:
        entries = export_entries(fragments, inventory)
        incoming = {edge["to"] for edge in entries["connections"]}
        first = next(unit for unit in entries["units"] if unit["ref"] not in incoming)
        first["entry"] = True
        # An item whose branches carry answers is the question those answers belong to.
        asking = {edge["from"] for edge in entries["connections"] if edge["kind"] == "answer"}
        for unit in entries["units"]:
            if unit["ref"] in asking and unit["role"] == "action":
                unit.update(role="question", selection="single")
        return entries
    entries = empty_entries()
    blocks = proposal_inputs(fragments)
    for fragment in fragments:
        text = " ".join(str(fragment.get("clean_text") or "").split())
        block = next((b for b in blocks if fragment["fragment_id"] in b["source_fragment_ids"]), None)
        if not text or block is None or block["text"].count(text) != 1:
            continue
        start = block["text"].index(text)
        first = not entries["units"]
        entries["units"].append({"ref": f"u{len(entries['units']) + 1}", "role": "action" if first else "outcome",
                                 "entry": first, "selection": None,
                                 "spans": [{"block_id": block["block_id"], "start": start, "end": start + len(text)}]})
    graphics = [key for key, item in inventory["items"].items() if item["kind"] == "graphic"]
    for index, (unit, graphic) in enumerate(zip(entries["units"][1:], graphics)):
        entries["connections"].append({"ref": f"c{index + 1}", "kind": "continue", "from": "u1",
                                       "to": unit["ref"], "label_span": None, "evidence_ids": [graphic]})
    return entries


def bind_annotated_routes(console, snapshot_id, actor_id=None, *, command_id="bind-annotated-routes"):
    """The primary reviewer records the annotated routes, as Review's bind form does."""
    from src.review.decision_review_commands_v1 import annotated_graph_for_review
    envelope = console._envelope(snapshot_id)
    actor_id = actor_id or envelope["review_policy"]["primary"]
    graph = annotated_graph_for_review(console._tree_envelope(snapshot_id, envelope=envelope),
                                       console.snapshot_objects(snapshot_id))
    return console.update_decision_graph(actor_id=actor_id, snapshot_id=snapshot_id, graph=graph,
                                         expected_revision=console.objects_revision(snapshot_id),
                                         command_id=command_id, reason="Geannoteerde routes vastgelegd")


def correct_by_annotation(console, actor_id, snapshot_id, change):
    """Save a correction of the current annotation and rebuild the tree from it.

    ``change`` receives the stored entries and edits them in place. This is the
    only way a formed tree's routes change after phase two.
    """
    from copy import deepcopy
    from uuid import uuid4
    from src.vorming import human_annotation_v1 as annotation, human_annotation_build_v1 as build
    from src.vorming.worker_handover_v1 import native_attempt
    scope = {"actor_id": actor_id, "snapshot_id": snapshot_id}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(snapshot_id))
    current, = view["entries"]
    entries = deepcopy(current["graph"])
    change(entries)
    annotation.save(console, **scope, annotation_id=current["annotation_id"], command_id=str(uuid4()),
                    expected_revision=current["revision"], expected_generation=view["generation"],
                    expected_objects_revision=console.objects_revision(snapshot_id),
                    extraction_hash=view["extraction_hash"], normalization=view["normalization"], selection=entries)
    overview = build.overview(console, **scope)
    receipt = build.finalize(console, actor_id=actor_id, snapshot_id=snapshot_id, command_id=str(uuid4()),
                             overview_hash=overview["overview_hash"], expected_generation=overview["generation"],
                             expected_revision=overview["objects_revision"])
    console.execute_source_selection(**scope, attempt=native_attempt(console, snapshot_id, receipt["attempt_id"]))
    return receipt


def save_tree_annotation(console, actor_id, snapshot_id):
    """Save the reviewer's graph on a prepared tree source, without building it."""
    from uuid import uuid4
    from src.vorming import human_annotation_v1 as annotation
    scope = {"actor_id": actor_id, "snapshot_id": snapshot_id}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(snapshot_id))
    row, fragments = annotation._read_set(console, snapshot_id)
    entries = (getattr(console, "_test_annotation_entries", None) or annotation_entries)(
        fragments, row["extraction"]["tree_source"])
    return annotation.save(console, **scope, annotation_id=str(uuid4()), command_id=str(uuid4()), expected_revision=0,
                           expected_generation=view["generation"],
                           expected_objects_revision=console.objects_revision(snapshot_id),
                           extraction_hash=view["extraction_hash"], normalization=view["normalization"],
                           selection=entries)


def form_by_annotation(console, actor_id, snapshot_id):
    """Form a received decision tree through the production annotation route (#1191).

    The graph is saved as one annotation, sealed and built by the production
    annotation worker, so every formed tree in the tests comes from the only
    remaining route. A test may set ``console._test_annotation_entries`` to
    draw another graph on the same source.
    """
    from uuid import uuid4
    from src.vorming import human_annotation_v1 as annotation, human_annotation_build_v1 as build
    from src.vorming.worker_handover_v1 import native_attempt
    scope = {"actor_id": actor_id, "snapshot_id": snapshot_id}
    if "decision_graph" in console._tree_envelope(snapshot_id, envelope=console._envelope(snapshot_id)):
        return
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(snapshot_id))
    # A retry after a failed build finalizes the annotation already saved.
    if not view["entries"]:
        save_tree_annotation(console, actor_id, snapshot_id)
    overview = build.overview(console, **scope)
    receipt = build.finalize(console, actor_id=actor_id, snapshot_id=snapshot_id, command_id=str(uuid4()),
                             overview_hash=overview["overview_hash"], expected_generation=overview["generation"],
                             expected_revision=overview["objects_revision"])
    console.execute_source_selection(**scope, attempt=native_attempt(console, snapshot_id, receipt["attempt_id"]))


def annotate_trees_at_ingest(console):
    """Form every directly ingested decision tree through the annotation route.

    ``receive_source`` keeps registering without formation, as in production;
    a test that ingests a tree gets it formed by annotation, once.
    """
    if getattr(console, "_annotates_trees_at_ingest", False):
        return console
    ingest = console.ingest

    def ingest_and_annotate(**command):
        if (command.get("class_") == "beslisboom" and not command.get("review_policy")
                and not command.get("review_choice")):
            # An upload always records a review policy; the named reviewer stays the reviewer.
            from src.review.review_policy_v1 import CONTRACT
            named = list(command.get("named_reviewers") or [])
            command.update(named_reviewers=[], review_policy={"contract": CONTRACT, "revision": 1,
                           "primary": named[0] if named else command["actor_id"],
                           "assignments": [{"reviewer_id": reviewer, "participation": "optional"}
                                           for reviewer in named[1:]]})
        receipt = ingest(**command)
        if command.get("class_") == "beslisboom" and not command.get("_receive_only"):
            sid = receipt["snapshot_id"]
            if "decision_graph" not in console._tree_envelope(sid, envelope=console._envelope(sid)):
                from src.operations_console_v1 import ConsoleError
                try:
                    form_by_annotation(console, command["actor_id"], sid)
                except ConsoleError as error:
                    # An identical concurrent upload annotates the same snapshot first,
                    # or has already reserved the build for it.
                    if error.code not in {"annotation_write_conflict", "processing_attempt_in_progress"}:
                        raise
        return receipt

    console.ingest = ingest_and_annotate
    console._annotates_trees_at_ingest = True
    return console


def install_fragment_proposer(console):
    """Fixture selections for prose; decision trees formed by annotation at ingest."""
    from tests.semantic_fixture_support import bind_fixture_selections
    bind_fixture_selections(console)
    return annotate_trees_at_ingest(console)


def pdf_data(question_lines=None, *, columns=False, ambiguous=False):
    """A small boxed decision page: question, Ja/Nee labels, two actions, one line."""
    import fitz
    with fitz.open() as doc:
        page = doc.new_page()
        page.draw_rect(fitz.Rect(60, 45, 235, 150))
        lines = question_lines or ["Is er sprake van een", "mantelzorger?"]
        for i, text in enumerate(lines):
            page.insert_text((75, 70 + i * 18), text, fontsize=11)
        if columns:
            page.draw_rect(fitz.Rect(280, 45, 470, 150))
            page.insert_text((295, 70), "Is er sprake van een", fontsize=11)
            page.insert_text((295, 88), "probleem?", fontsize=11)
        if ambiguous:
            page.insert_text((77, 88), "probleem?", fontsize=11)
        page.insert_text((75, 185), "Ja", fontsize=11)
        page.insert_text((180, 185), "Nee", fontsize=11)
        page.insert_text((75, 260), "Bespreek de situatie.", fontsize=11)
        page.insert_text((280, 260), "Maak een afspraak.", fontsize=11)
        page.draw_line((100, 150), (100, 240))
        return doc.tobytes()


def confirmed_type(obj):
    """Review confirms the type the annotation stated; an outcome also carries its strength."""
    kind = obj.get("proposed_object_type") or "node"
    return {"confirmed_object_type": kind, "recommendation_strength": "doen" if kind == "outcome" else None}
