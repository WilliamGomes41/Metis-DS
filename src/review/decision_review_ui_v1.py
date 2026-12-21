"""Thin forms over the kernel's source-bound route commands."""
from __future__ import annotations

import asyncio
import html
import uuid
from urllib.parse import quote, urlencode
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.review.beslisboom_path_v1 import CLOSED_BOOM_TYPES
from src.vorming.admission_gate_v1 import is_admission_blocked
from src.vorming.decision_graph_v1 import CONTRACT
from src.vorming.decision_tree_route_v1 import has_recorded_route
from src.operations_console_v1 import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def options(values, selected=""):
    return "".join(f'<option value="{esc(k)}" {"selected" if k == selected else ""}>{esc(v)}</option>' for k, v in values)


def _is_structural(obj):
    """Headings keep their structural classification; they never become a route type."""
    return "heading" in {obj.get("object_type"), obj.get("proposed_object_type"), obj.get("confirmed_object_type")}


def _context_ids(graph):
    """Context-only fragments support the routes; they never get a route type themselves."""
    return {node["object_id"] for node in (graph or {}).get("nodes") or [] if node.get("mode") == "context"}


def has_route_type(obj, graph):
    """Whether the decision-graph review offers a route type for this passage."""
    return not _is_structural(obj) and obj["object_id"] not in _context_ids(graph)


def _passage_types(rows, common, immutable, context_ids=frozenset()):
    from src.console_presentation_v1 import _object_type_label
    items = []
    for obj in rows:
        if _is_structural(obj) or obj["object_id"] in context_ids:
            continue
        current = obj.get("confirmed_object_type")
        proposed = obj.get("proposed_object_type") or obj["object_type"]
        label = _object_type_label(current or proposed)
        status = ("Bevestigd type" if current else "Voorgesteld type") + " · " + label
        form = ""
        if not immutable and not is_admission_blocked(obj, review_path="boom"):
            choices = [(value, _object_type_label(value)) for value in CLOSED_BOOM_TYPES if value != current]
            form = (
                '<details><summary>Passagetype aanpassen</summary><form method="post" action="/review/decision-graph">'
                + common + f'<input type="hidden" name="object_id" value="{esc(obj["object_id"])}">'
                + '<label>Passagetype<select required name="confirmed_object_type">'
                + '<option value="" selected disabled>Kies een type</option>' + options(choices)
                + '</select></label><label>Reden van de wijziging<input name="reason" required></label>'
                + '<button class="btn-secondary" name="action" value="classification">Type opslaan voor herbeoordeling</button></form></details>'
            )
        items.append(
            f'<li id="passage-{esc(obj["object_id"])}"><p>{esc(obj["content"]["clean_text"])}</p>'
            + esc(status) + form + '</li>'
        )
    return '<section id="passagetypen"><h2>Passagetypen</h2><ul>' + ''.join(items) + '</ul></section>' if items else ''


def _change_passage_type(console, actor_id, document, object_id, selected, revision, reason):
    from src.review.deterministic_review_repair_v1 import REPAIR_CLASSIFICATION
    if not revision or selected not in CLOSED_BOOM_TYPES:
        raise ConsoleError("decision_review_action_invalid")
    rows, current_revision = console.snapshot_objects_and_revision(document)
    if revision != current_revision:
        raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=current_revision)
    target = next((row for row in rows if row["object_id"] == object_id), None)
    if target is None or target["object_type"] == "document":
        raise ConsoleError("unknown_object")
    graph = console._tree_envelope(document, envelope=console._envelope(document)).get("decision_graph")
    if _is_structural(target) or object_id in _context_ids(graph):
        raise ConsoleError("decision_review_action_invalid")
    if is_admission_blocked(target, review_path="boom"):
        raise ConsoleError("blocked_candidate_not_reviewable")
    if selected == target.get("confirmed_object_type"):
        raise ConsoleError("classification_repair_requires_change")
    console.submit_review_resolution(
        actor_id=actor_id, snapshot_id=document, object_id=object_id, expected_revision=revision,
        suitability="ja", comment=reason, repair_kind=REPAIR_CLASSIFICATION,
        confirmed_object_type=selected, type_action="type_wijzigen", documentpositie_action="dit_klopt",
    )


def render_graph(console, actor, document, *, editing=False, saved=False):
    """Separate the existing graph editor from interpretation confirmation."""
    env = console._envelope(document)
    if 'reviewer' not in actor.get('roles', []) or actor['account_id'] not in env.get('named_reviewers', []):
        raise ConsoleError('reviewer_not_named_on_snapshot')
    if 'decision_graph' not in env:
        raise ConsoleError('decision_graph_not_available')
    env=console._tree_envelope(document,envelope=env)
    objects, revision = console.snapshot_objects_and_revision(document)
    rows = [o for o in objects if o["object_type"] != "document"]
    graph = env["decision_graph"]
    nodes = {n["object_id"]: n for n in graph["nodes"]}
    names = [(o["object_id"], o["content"]["clean_text"][:150]) for o in rows]
    text_evidence = [("", "Geen antwoordlabel")]
    graphic_evidence = []
    for k, v in env["decision_graph_evidence"]["items"].items():
        if v["kind"] == "text":
            text_evidence.append((k, v["text"]))
        elif v["kind"] == "export_edge":
            graphic_evidence.append((k, f'Bronverbinding: {v["record"]}'))
            if v.get("text"):
                text_evidence.append((k, v["text"]))
        elif v["kind"] == "graphic":
            graphic_evidence.append((k, f'Pagina {v["page"]}, lijngebied {v["bbox"]}'))
    modes = [("unresolved", "Nog bepalen"), ("single", "Eén antwoord"), ("multiple", "Meerdere antwoorden"),
             ("continue", "Vervolgstap"), ("terminal", "Eindpunt"), ("context", "Broncontext / label")]
    fields = []
    for o in rows:
        oid = o["object_id"]
        from src.vorming.decision_unit_construction_v1 import KEY
        construction = (o.get("metadata") or {}).get(KEY, {})
        construction_note = ('<small>Antwoordlabel: verbind dit met een tak; beoordeel het niet als vraag.</small>'
                             if construction.get("role") == "branch_label" else
                             '<small>Controleer de samenhang van deze bronfragmenten vóór inhoudelijke beoordeling.</small>'
                             if construction.get("reason_codes") else '')
        bundle = (o.get("metadata") or {}).get("result_bundle")
        bundle_note = ('<small>Onderdeel van een resultaatbundel: kies broncontext; de route hoort bij de bundel.</small>'
                       if bundle and bundle["role"] == "member" else '')
        fields.append(f'<p>{esc(o["content"]["clean_text"])}<input type="hidden" name="node_id" value="{esc(oid)}">'
                      f'{bundle_note}{construction_note}'
                      f'<select name="node_mode">{options(modes, nodes.get(oid, {}).get("mode", "unresolved"))}</select>'
                      f'<label><input type="checkbox" name="entrypoint" value="{esc(oid)}" {"checked" if oid in graph["entrypoints"] else ""}>Beginpunt</label></p>')
    edges = []
    for i, edge in enumerate([*graph["edges"], {}, {}, {}]):
        evidence = edge.get("evidence_ids", [])
        label_id = next((k for k, text in text_evidence if k in evidence and text == edge.get("label")), "")
        edges.append(f'<fieldset><legend>Verbinding {i + 1}</legend>'
                     f'<label>Van<select name="from">{options([("", "Geen verbinding"), *names], edge.get("from"))}</select></label>'
                     f'<label>Naar<select name="to">{options(names, edge.get("to"))}</select></label>'
                     f'<label>Soort verbinding<select name="kind">{options([("continue", "Onvoorwaardelijk vervolg"), ("answer", "Antwoord")], edge.get("kind"))}</select></label>'
                     f'<label>Letterlijk antwoord<select name="label">{options(text_evidence, label_id)}</select></label>'
                     f'<label>Lijnbewijs<select name="evidence-{i}" multiple>{"".join(options([(k, v)], k if k in evidence else "") for k,v in graphic_evidence)}</select></label></fieldset>')
    common = f'<input type="hidden" name="document" value="{esc(document)}"><input type="hidden" name="expected_revision" value="{esc(revision)}">'
    co_review = ""
    if not editing and actor["account_id"] != env["review_policy"]["primary"]:
        co_review = '<h2>Passages mede-beoordelen</h2>' + ''.join(
            '<p><a href="/review?' + urlencode({'document': document, 'object': o['object_id']})
            + '">' + esc(o['content']['clean_text']) + '</a></p>' for o in rows
            if not (o.get('metadata') or {}).get('decision_unit_construction', {}).get('role') == 'branch_label')

    unresolved = [u for u in graph.get("unresolved", []) if u != "human_route_confirmation_required"]
    proposal_note = (f'<p>{len(unresolved)} verbindingen of rollen zijn niet uit de bron te binden en blijven open. '
                     'Voorgestelde verbindingen zijn nog niet bevestigd; controleer ook verbindingen die ontbreken.</p>'
                     if has_recorded_route(env) else '')
    original = '/review/brondocument?' + urlencode(dict(document=document, object=rows[0]['object_id'])) if rows else ""
    from src.console_presentation_v1 import _task_links, _nav, _page
    owner = '/source-selection?' + urlencode(dict(document=document, task='graph'))
    review = '/review/decision-graph?' + urlencode(dict(document=document))
    immutable = console.snapshot_is_published(document)
    if immutable:
        co_review = ""
    classifications = "" if editing else _passage_types(rows, common, immutable, _context_ids(graph))
    graph_form = (f'<form method="post" action="/review/decision-graph">{common}<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
        + ''.join(fields + edges) + '<label>Toelichting<input name="reason" required></label>'
        '<button class="btn-primary" name="action" value="graph">Verbindingen opslaan</button></form>') if editing and not immutable else ''
    confirm = (f'<form method="post" action="/review/decision-graph">{common}<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
        '<label>Verklaring broncontrole<input name="reason" required></label><button class="btn-primary" name="action" value="confirm">Actuele volledige graaf bevestigen</button></form>') if not editing and not immutable else ''
    by_id = dict(names)
    evidence_view = '<h2>Actuele beslisroutes</h2><ul>' + ''.join(
        '<li>' + esc(by_id.get(n['object_id'], n['object_id'])) + ': ' + esc(dict(modes).get(n['mode'], n['mode'])) + '</li>' for n in graph['nodes']) + '</ul><ol>'
    evidence_view += ''.join('<li>' + esc(by_id.get(e['from'], e['from'])) + ' → ' + esc(by_id.get(e['to'], e['to']))
        + ' · ' + esc(e.get('label') or {'continue': 'Onvoorwaardelijk vervolg', 'answer': 'Antwoord'}.get(e['kind'], e['kind'])) + ' · bronbewijs: ' + esc('; '.join(dict(text_evidence + graphic_evidence).get(k, k) for k in e.get('evidence_ids', []))) + '</li>' for e in graph['edges']) + '</ol>'
    heading = '<h1>Vorming</h1><h2>Beslisstructuur vastleggen</h2>' if editing else '<h1>Beslisroutes beoordelen</h1>'
    if editing and saved:
        heading += '<p class="banner ok" role="status">De beslisstructuur is opgeslagen. Beoordeel de huidige graaf in Review.</p>'
    links = '<p><a href="' + esc(original) + '">Open origineel</a> · <a href="' + esc(review if editing else owner) + '">' + ('Deze beslisroutes beoordelen in Review' if editing else 'Beslisstructuur herstellen in Vorming') + '</a></p>'
    if (env.get('decision_tree_formation') or {}).get('route') == 'decision-tree-annotation-v1' and not immutable:
        links = '<p><a href="/annotations?' + esc(urlencode({'document': document})) + '">Annotatie bekijken of aanpassen</a></p>'
        graph_form = (f'<form method="post" action="/review/decision-graph">{common}'
                      f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                      '<label>Toelichting bij broncontrole<input name="reason" required></label>'
                      '<button name="action" value="bind_annotation">Geannoteerde routes vastleggen</button></form>')
    return _page(_nav(actor, 'selection' if editing else 'review') + '<section class="room" data-graph-workplace="' + ('formation' if editing else 'review') + '">'
        + heading + _task_links('review') + links + proposal_note
        + ('<p>Deze gepubliceerde werkversie is alleen te lezen.</p>' if immutable else '')
        + evidence_view + classifications + graph_form + confirm + co_review + '</section>')


def install_decision_review_routes(app, console, require, page):
    def authorized(request, sid, *, graph_required=True):
        actor = require(request)
        env = console._envelope(sid)
        if "reviewer" not in actor["roles"] or actor["account_id"] not in env["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if graph_required and "decision_graph" not in env:
            raise ConsoleError("decision_graph_not_available")
        return actor, env

    @app.get("/review/policy", response_class=HTMLResponse)
    def policy_get(request: Request, document: str):
        actor = require(request)
        env = console._envelope(document)
        if ((env.get("review_policy") or {}).get("contract") == "managed-review-v2" and not console.snapshot_is_published(document)) or ("publisher" in actor["roles"] and actor["account_id"] not in env["named_reviewers"]):
            return RedirectResponse(f"/review/participants?document={document}", status_code=303)
        actor, env = authorized(request, document, graph_required=False)
        policy = env.get("review_policy") or {"primary": env["uploader_account_id"], "revision": 0, "assignments": []}
        assignments = {r["reviewer_id"]: r["participation"] for r in policy["assignments"]}
        people = [(r["account_id"], r["display_name"]) for r in console.list_reviewer_accounts()]
        fields = "".join(f'<label>{esc(name)}<input type="hidden" name="reviewer" value="{esc(oid)}">'
                         f'<select name="participation">{options([("none", "Niet toegewezen"), ("optional", "Optioneel"), ("required", "Verplicht")], assignments.get(oid, "none"))}</select></label>'
                         for oid, name in people)
        from src.operations_console_v1 import ALLOWED_CLASSES
        successor = (f'<label>Klasse van opvolgende werkrevisie<select name="new_class">'
                     f'{options([(c, c) for c in sorted(ALLOWED_CLASSES)], env["class"])}</select></label>'
                     '<button formaction="/review/successor">Nieuwe werkrevisie maken</button>'
                     if "researcher" in actor["roles"] else '')
        return page(f'<a href="/review/participants?document={esc(document)}">Deelnemers van dit traject beheren</a><h1>Nieuwe werkrevisie</h1><p>Dit formulier maakt een nieuwe werkrevisie met eigen reviewbewijs. Gepubliceerde historie blijft gesloten.</p>'
                    f'<form method="post"><input type="hidden" name="document" value="{esc(document)}">'
                    f'<input type="hidden" name="expected_revision" value="{esc(console.objects_revision(document))}">'
                    f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                    f'<input type="hidden" name="policy_revision" value="{policy["revision"] + 1}">'
                    f'<label>Primaire reviewer<select name="primary">{options(people, policy["primary"])}</select></label>'
                    f'{fields}<label>Reden<input name="reason" required></label>{successor}</form>')

    @app.post("/review/policy")
    @app.post("/review/successor")
    async def policy_post(request: Request):
        return await asyncio.to_thread(policy_command, request, await request.form())

    def policy_command(request, form):
        from src.review.review_policy_v1 import CONTRACT as POLICY_CONTRACT
        sid = str(form.get("document") or "")
        actor, _ = authorized(request, sid, graph_required=False)
        ids, participation = form.getlist("reviewer"), form.getlist("participation")
        if len(ids) != len(participation):
            raise ConsoleError("invalid_review_assignment")
        try:
            revision = int(form.get("policy_revision") or "")
        except ValueError as exc:
            raise ConsoleError("invalid_review_policy") from exc
        primary = str(form.get("primary") or "")
        policy = {"contract": POLICY_CONTRACT, "revision": revision, "primary": primary,
                  "assignments": [{"reviewer_id": oid, "participation": role} for oid, role in zip(ids, participation)
                                  if role != "none" and oid != primary]}
        command = dict(actor_id=actor["account_id"], snapshot_id=sid, policy=policy,
            command_id=str(form.get("command_id") or ""), expected_revision=str(form.get("expected_revision") or ""),
            reason=str(form.get("reason") or ""))
        if request.url.path == "/review/successor":
            receipt = console.create_review_successor(**command,
                class_=str(form.get("new_class") or ""), receive_only=True)
            sid = receipt["snapshot_id"]
            return RedirectResponse(f"/source-selection?document={sid}", status_code=303)
        else:
            console.change_review_policy(**command)
        return RedirectResponse(f"/review/policy?document={sid}", status_code=303)

    @app.get("/review/decision-graph", response_class=HTMLResponse)
    def graph_get(request: Request, document: str):
        return render_graph(console, require(request), document)

    @app.post("/review/decision-passage")
    async def passage_post(request: Request):
        return await asyncio.to_thread(passage_command, request, await request.form())

    def passage_command(request, form):
        sid = str(form.get("document") or "")
        actor, _ = authorized(request, sid)
        revision = str(form.get("expected_revision") or "")
        if not revision:
            raise ConsoleError("decision_review_command_required")
        console.approve_second_review(actor_id=actor["account_id"], snapshot_id=sid,
            object_id=str(form.get("object_id") or ""), expected_revision=revision,
            assessment={'version': 'review-assessment-v1', **{key: str(form.get(key) or '') or None
                for key in ('applicable', 'complete', 'placed_correctly')}}
                if any(key in form for key in ('applicable', 'complete', 'placed_correctly')) else None,
            evidence_not_applicable=form.get('evidence_not_applicable') == 'yes')
        return RedirectResponse(f"/review/decision-graph?document={sid}", status_code=303)

    @app.post("/review/decision-graph")
    async def graph_post(request: Request):
        return await asyncio.to_thread(graph_command, request, await request.form())

    def graph_command(request, form):
        sid = str(form.get("document") or "")
        actor, env = authorized(request, sid)
        command = dict(actor_id=actor["account_id"], snapshot_id=sid,
                       command_id=str(form.get("command_id") or ""), reason=str(form.get("reason") or ""),
                       expected_revision=str(form.get("expected_revision") or ""))
        if form.get("action") == "confirm":
            console.confirm_decision_graph(**command)
        elif form.get("action") == "bind_annotation":
            from src.review.decision_review_commands_v1 import annotated_graph_for_review
            tree = console._tree_envelope(sid, envelope=env)
            if (tree.get("decision_tree_formation") or {}).get("route") != "decision-tree-annotation-v1":
                raise ConsoleError("decision_graph_not_available")
            graph = annotated_graph_for_review(tree, console.snapshot_objects(sid))
            console.update_decision_graph(**command, graph=graph)
        elif form.get("action") == "classification":
            object_id = str(form.get("object_id") or "")
            _change_passage_type(console, actor["account_id"], sid,
                object_id, str(form.get("confirmed_object_type") or ""), command["expected_revision"], command["reason"])
            location = "/review/decision-graph?" + urlencode({"document": sid}) + "#passage-" + quote(object_id, safe="")
            return RedirectResponse(location, status_code=303)
        elif form.get("action") == "graph":
            env=console._tree_envelope(sid,envelope=env)
            current = {o["object_id"]: o for o in console.snapshot_objects(sid)}
            ids, modes = form.getlist("node_id"), form.getlist("node_mode")
            if len(ids) != len(modes) or any(i not in current for i in ids):
                raise ConsoleError("decision_graph_node_invalid")
            nodes = [{"object_id": oid, "object_version": current[oid]["object_version"], "mode": mode,
                      "evidence_ids": [r["raw_object_id"] for r in current[oid]["provenance"]["source_fragments"]]}
                     for oid, mode in zip(ids, modes)]
            arrays = [form.getlist(k) for k in ("from", "to", "kind", "label")]
            if len({len(a) for a in arrays}) != 1:
                raise ConsoleError("decision_graph_edge_invalid")
            edges = []
            inventory = env["decision_graph_evidence"]["items"]
            for i, (src, dest, kind, label_id) in enumerate(zip(*arrays)):
                if not src:
                    continue
                label = inventory.get(label_id, {}).get("text", "") if kind == "answer" else ""
                evidence = form.getlist(f"evidence-{i}") + ([label_id] if label_id else [])
                edges.append({"id": f"route-{i}", "from": src, "to": dest, "kind": kind, "label": label, "evidence_ids": evidence})
            graph = {"contract": CONTRACT, "source_sha256": env["sha256"], "nodes": nodes,
                     "edges": edges, "entrypoints": form.getlist("entrypoint"), "unresolved": []}
            console.update_decision_graph(**command, graph=graph)
            return RedirectResponse('/source-selection?' + urlencode(dict(document=sid, task='graph', graph_saved='yes')), status_code=303)
        else:
            raise ConsoleError("decision_review_action_invalid")
        return RedirectResponse(f"/review/decision-graph?document={sid}", status_code=303)
