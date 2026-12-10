"""Render the existing Review inventory and source accountability rows."""
from __future__ import annotations

import html
import uuid
from typing import Any
from urllib.parse import urlencode
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.source_label_hint_v1 import source_label_hint
from src.review.source_context_review_v1 import role_of
from src.operations_console_v1 import ConsoleError, OperationsConsole, review_card_sentence
from src.publication.publication_readiness_v1 import review_followup_queues
from src.review.proportionate_review_v1 import review_queue_page as _review_queue_page
from src.review.review_inventory_read_v1 import _review_inventory_selection
from src.console_presentation_v1 import _esc, _task_links


def _snapshot_revision_input(revision: str) -> str:
    return f'<input type="hidden" name="snapshot_revision" value="{_esc(revision)}">'


def _review_task_header(snapshot_id: str, title: str, description: str) -> str:
    return f'''
      <header class="review-task-workspace">
        <a class="btn-secondary review-task-back" href="/review?document={_esc(snapshot_id)}">← Terug naar werkvoorraad</a>
        <h2>{_esc(title)}</h2>
        {_task_links("review")}
      </header>
    '''


def _review_bindings(console: OperationsConsole, snapshot_id: str, *, objects=None) -> list[dict[str, Any]] | None:
    """Actor routes when bindings exist; governance fallback for projection consoles."""
    try:
        return console.object_review_bindings(snapshot_id, objects=objects)
    except AttributeError:
        return None
    except ConsoleError as exc:
        if exc.code == "unknown_snapshot":
            return None
        raise


_SOURCE_KIND_LABELS = {
    "unresolved": "Brongebruik nog te bepalen", "invalid_evidence": "Bronbewijs herstellen",
    "linked_context": "Gekoppelde context", "document_information": "Documentinformatie",
    "reviewed": "Handmatig afgehandeld",
}


def _source_category_tiles(source_usage: dict[str, dict[str, Any]]) -> str:
    """Counts per existing source-usage kind of the central projection; read-only."""
    counts = {kind: 0 for kind in _SOURCE_KIND_LABELS}
    for usage in source_usage.values():
        if usage.get("kind") in counts:
            counts[usage["kind"]] += 1
    return ('<ul class="source-category-tiles" data-source-categories>'
            + "".join(f'<li data-source-category="{kind}"><b>{count}</b> {_esc(_SOURCE_KIND_LABELS[kind])}</li>'
                      for kind, count in counts.items())
            + '</ul>')


def _review_inventory(
    snapshot_id: str,
    objects: list[dict[str, Any]],
    *,
    review_path: str,
    bindings: list[dict[str, Any]] | None,
    reviewer_id: str,
    task: str,
    snapshot_revision: str = "",
    fragments=None,
    source_only: bool = False,
    edit_exclusions: bool = False,
    page: int = 1,
    expected_source_list: str = "",
    pending_object_ids: frozenset[str] = frozenset(),
) -> str:
    """Render Review work and source audit rows from the current revision."""
    from src.vorming.source_containers_v1 import source_accountability, partition
    from src.review.knowledge_object_state_v1 import derive_ko_state, is_definitively_approved, is_knowledge_object
    projection = source_accountability(objects, review_path=review_path, bindings=bindings, fragments=fragments)
    followups = review_followup_queues(objects, review_path=review_path, projection=projection)
    followup_tasks = {
        str(obj["object_id"]): name
        for name, rows in followups.items() for obj in rows
    }
    labels = {
        "structure": "Documentindeling controleren", "contextual": "Passage afzonderlijk beoordelen",
        "batch": "Passages selecteren en bevestigen", "second_review": "Tweede beoordeling",
        "waiting": "Wacht op andere reviewer", "repair": "Passages corrigeren",
        "disposition": "Gebruik van bronpassage bepalen", "handled": "Afgehandeld",
    }
    outcomes = {
        "not_yet_assessed": "Nog niet afgehandeld", "candidate_review_open": "Kandidaat nog te beoordelen",
        "review_open": "Afhandeling nog niet definitief", "approved": "Reviewbesluit controleren",
        "rejected": "Afgewezen", "superseded": "Vervangen door opvolger",
        "used_as_context": "Als context gebruikt", "linked_as_support": "Als onderbouwing gebruikt",
        "excluded_with_reason": "Gemotiveerd uitgesloten",
        "invalid_register_status": "Afhandelingsstatus ontbreekt of is ongeldig",
        "invalid_disposition_state": "Afhandeling moet worden uitgezocht",
    }
    items = []
    source_items = []
    metadata_items = []
    source_groups = {}
    selectable_groups = set()
    group_resets = {}
    containers = partition(objects, projection=projection)
    source_usage = {row["record"]["object_id"]: row["usage"] for row in containers["source"]}
    from src.vorming.source_accountability_v1 import is_source_record, evidence_of
    personal_knowledge = task == "inventory" and not source_only
    selected, handled_sources, disposition_ids = _review_inventory_selection(
        objects, review_path=review_path, bindings=bindings, reviewer_id=reviewer_id, task=task,
        fragments=fragments, source_only=source_only, followup_tasks=followup_tasks,
        pending_object_ids=pending_object_ids)
    # Source-selection owns its existing complete exclusion form. Review pages
    # render only visible rows after exact source/actor classification.
    source_list = ''
    source_count = ''
    if task == 'disposition' and not source_only:
        from src.integrity_kernel import stable_hash
        source_list = stable_hash([snapshot_id, reviewer_id, snapshot_revision, disposition_ids])
        source_count = f' ({len(disposition_ids)})'
        if expected_source_list and expected_source_list != source_list:
            href = _esc(urlencode({'document':snapshot_id,'worklist':source_list,'task':'disposition'}))
            return ('<section><h2>Bronpassages afhandelen</h2><p>De werklijst is sinds de getoonde telling gewijzigd.</p>'
                    f'<a href="/review?{href}">Open de actuele werklijst{source_count}</a></section>')
    visible, navigation = ((selected, '') if source_only else
                           _review_queue_page(selected, snapshot_id, task, page,
                                              label='kennisobjecten' if personal_knowledge else 'passages',
                                              worklist=source_list if task == 'disposition' else ''))
    handled_ids = {str(obj.get('object_id') or '') for obj, _category, _disposition in handled_sources}
    for obj, category, disposition in [*visible, *handled_sources]:
        object_id = str(obj.get('object_id') or '')
        if is_source_record(obj) and (evidence_of(obj).get("version") == "source-accountability-v2" or role_of(obj) or projection[object_id]["human_action"] == "technical_repair"):
            usage = source_usage[object_id]
            kind = usage["kind"]
            label = _SOURCE_KIND_LABELS[kind]
            # The collapsed history shows only rows whose source handling is done;
            # linked context still waiting on knowledge review is neither open nor handled here.
            if object_id in handled_ids and not (usage["accounted"] or kind in {"reviewed", "document_information"}):
                continue
            # Group by the raw path, so "A / B" and ["A", "B"] stay separate forms.
            path = tuple(str(p) for p in ((obj.get("structure") or {}).get("section_path") or
                                         (obj.get("metadata") or {}).get("section_path") or []))
            group = source_groups.setdefault((label, path), [])
            status = ("Technisch herstel nodig" if usage["human_action"] == "technical_repair" else
                      "Handmatig afgehandeld" if kind == "reviewed" else
                      "Automatisch als documentinformatie aangemerkt" if kind == "document_information" else
                      "Context bij goedgekeurde kennis" if usage["accounted"] else
                      "Wacht op kennisbeoordeling" if kind == "linked_context" else "Open")
            # Presentation only: handled rows are muted so they are not mistaken for open work.
            state = ("repair" if usage["human_action"] == "technical_repair" else
                     "handled" if usage["accounted"] or kind in {"reviewed", "document_information"} else
                     "waiting" if kind == "linked_context" else "open")
            usage_reason = {"document_metadata": "Documentversie of datum", "page_furniture": "Documentlabel met editie en paginanummer",
                            "navigation": "Inhoudsopgave of navigatieregel", "uncertain_source_role": "Brongebruik nog niet vastgesteld",
                            "unformed_meaning": "Niet geselecteerde broninhoud"}.get(usage["reason"], "Bronbesluit controleren")
            targets = "".join(f'<a href="/review?document={_esc(snapshot_id)}&amp;object={_esc(oid)}">Kennisvoorstel</a> '
                              for oid in usage["target_ids"])
            # V3 records use the same exact exclusion command as the v1 form below:
            # only open, unrouted model proposals for metadata or structure.
            selectable = (source_only and edit_exclusions and usage["human_action"] == "source_disposition"
                          and evidence_of(obj).get("proposed_role") in {"metadata", "structure"} and not role_of(obj))
            # Other open passages (unformed or uncertain) go to the section-bound
            # group command: the reviewer confirms exactly the shown members (B6 2b).
            groupable = (source_only and edit_exclusions and not selectable and usage["human_action"] == "source_disposition"
                         and evidence_of(obj).get("proposed_role") == "unresolved" and not role_of(obj))
            selection = ('<label><input type="checkbox" name="source_object_ids" '
                         f'value="{_esc(object_id)}" checked> Opnemen in mijn bronbesluit</label>'
                         if selectable or groupable else '')
            if selectable:
                selectable_groups.add((label, path))
            group_role = role_of(obj)
            if source_only and edit_exclusions and group_role.get("group") and group_role.get("role") == "excluded":
                group_resets.setdefault((label, path), set()).add(str(group_role.get("command_id") or ""))
            group.append(("meta" if selectable else "open" if groupable else "other", obj,
                f'<li data-source-record="{_esc(object_id)}" data-source-state="{state}">{selection}'
                + ('<span class="source-state-badge">Afgehandeld</span>' if state == "handled" else '') +
                f'<p>{_esc((obj.get("content") or {}).get("clean_text"))}</p>'
                f'<p>{_esc(status)} · {_esc(usage_reason)}</p>{targets}'
                + f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}&amp;task=disposition">Bekijk bronpassage</a>'
                + ('</li>' if source_only or review_path != 'boom' else f' · <a href="/source-selection?document={_esc(snapshot_id)}&amp;task=disposition">Brongebruik verantwoorden</a></li>')))
            continue
        if is_source_record(obj):
            evidence = evidence_of(obj)
            text = str((obj.get("content") or {}).get("clean_text") or "")
            reason = {
                "document_metadata": "Voorgestelde documentmetadata",
                "page_furniture": "Voorgestelde kop- of voettekst",
                "navigation": "Voorgestelde navigatie of inhoudsopgave",
                "document_structure": "Voorgestelde documentstructuur",
                "unformed_meaning": "Niet geselecteerde broninhoud; bepaal het gebruik",
                "uncertain_source_role": "Bronrol onzeker; bepaal kennis, context of onderbouwing",
            }.get(evidence.get("reason"), "Bronverantwoording ongeldig; herstel de verwerking")
            link = f'/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}&amp;task=disposition'
            content = (f'<p>{_esc(text)}</p><p>{_esc(reason)}</p>'
                       f'<a href="{link}">Bekijk bronpassage</a>')
            if evidence.get("proposed_role") in {"metadata", "structure"} and not role_of(obj):
                selection = (f'<label>'
                    f'<input type="checkbox" name="source_object_ids" value="{_esc(object_id)}" checked>'
                    ' Opnemen in mijn bronbesluit</label>' if source_only and edit_exclusions else '')
                metadata_items.append(f'<li data-source-record="{_esc(object_id)}">{selection}{content}</li>')
            else:
                source_items.append(f'<li data-source-record="{_esc(object_id)}">{content}</li>')
            continue
        gate = str(admission_of(obj).get("gate_result") or "")
        outcome = outcomes.get(str(disposition.get("outcome") or ""), "Afhandeling controleren")
        register = (obj.get("metadata") or {}).get("passage_register") or {}
        origin = "Vastgelegd door een beoordelaar" if register.get("source") == "review" else "Voorstel uit de bron"
        target_task = "second_review" if category == "waiting" else category
        next_action = "Open de passage en controleer het voorstel met de bron."
        if category == "waiting":
            next_action = "Een andere bevoegde reviewer moet deze versie onafhankelijk beoordelen."
        elif category == "repair":
            next_action = "Controleer de bron en herstel het verwerkingsprobleem voordat je goedkeurt."
        elif category == "handled":
            target_task = "inventory"
            next_action = "Bekijk de bronpassage bij de huidige afhandeling."
        elif category == "disposition":
            if not disposition.get("valid"):
                next_action = "De opgeslagen afhandeling is ongeldig. Open de passage om het conflict te onderzoeken; keur niet automatisch goed."
            elif gate != "allowed":
                next_action = "Metis heeft nog niet vastgesteld of deze passage inhoudelijk beoordeelbaar is. Open de bron en bepaal het gebruik of herstel de verwerking."
            else:
                next_action = "Er ontbreekt een definitieve afhandeling. Open de passage en bepaal of zij kennis, context, onderbouwing of niet op te nemen tekst is."
        hint = source_label_hint(obj)
        hint_html = f'<p data-source-label-hint>{_esc(hint["label"])}</p>' if hint else ''
        source_role = role_of(obj)
        if source_role:
            role_label = {"label": "Bevestigd bronlabel", "context": "Bevestigd contextfragment", "excluded": "Niet opgenomen met reden"}.get(source_role.get("role"), "Bronrol controleren")
            hint_html += f'<p data-confirmed-source-role>{_esc(role_label)} · {_esc(source_role.get("reason"))}</p>'
        if task == "inventory" and category == "waiting" and is_knowledge_object(obj, review_path):
            target_task = "inventory"
        if target_task == "repair" or (target_task == "structure" and review_path != "boom"):
            target_task = "inventory"
        workplace = ("/review/bronpassage" if category == "handled" and not is_knowledge_object(obj, review_path) else
                     "/review")
        row_status = f"{labels[category]} · {outcome}"
        if personal_knowledge:
            row_status = "Tweede beoordeling" if category == "second_review" else "Eerste beoordeling"
        items.append(
            f'<li data-passage-id="{_esc(object_id)}" data-passage-category="{_esc(category)}">'
            f'<a class="review-row-title" href="{workplace}?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}&amp;task={_esc(target_task)}">{_esc(review_card_sentence(obj))}</a>'
            f'{hint_html}'
            f'<p>{_esc(row_status)}</p>'
            f'<p class="review-next-action">{_esc(next_action)}</p>'
            f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}&amp;task={_esc(target_task)}">Bekijk bronpassage</a>'
            f'<p class="muted">{_esc(origin)}</p></li>'
        )
    source_html = ""
    if metadata_items or source_items or source_groups:
        source_html = ('<section data-source-accountability><h3>Bronverantwoording</h3>'
            '<p>Deze bronregels zijn geen gevormde kennisobjecten. De bron blijft behouden. '
            'Open inhoudelijke bronafhandeling blokkeert publicatie.</p>'
            + _source_category_tiles(source_usage))
        from src.review.source_context_commands_v1 import GROUP_MAX, group_members_hash
        for (label, path), group in source_groups.items():
            section = " / ".join(path) or "Document"
            meta = [html for kind, _obj, html in group if kind == "meta"]
            open_rows = [(row, html) for kind, row, html in group if kind == "open"]
            other = [html for kind, _obj, html in group if kind == "other"]
            body = ''
            if meta:
                body += ('<form method="post" action="/review/source-exclusions" data-source-group-exclusion>'
                    f'<input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">'
                    + _snapshot_revision_input(snapshot_revision)
                    + f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                    + '<p>Aangevinkte regels zijn door het model voorgesteld als metadata of structuur. '
                    'Dit voorstel is nog geen uitsluiting; vink kennis uit.</p><ol>' + "".join(meta) + '</ol>'
                    + '<label>Reden voor mijn bronbesluit<input name="reason" required maxlength="4000" '
                    f'value="{_esc("Geen kennis: " + section)}"></label>'
                    + '<label><input type="checkbox" name="source_checked" value="1" required>'
                    + ' Ik heb de aangevinkte bronregels gecontroleerd; zij bevatten geen op te nemen kennis.</label>'
                    + '<button type="submit">Aangevinkte bronregels gemotiveerd uitsluiten</button></form>')
            by_reason = {}
            for row, html in open_rows:
                by_reason.setdefault(str(evidence_of(row).get("reason") or ""), []).append((row, html))
            chunks = [(group_reason, rows[start:start + GROUP_MAX])
                      for group_reason, rows in by_reason.items() for start in range(0, len(rows), GROUP_MAX)]
            for group_reason, chunk in chunks:
                body += ('<form method="post" action="/review/source-group" data-source-group-confirm>'
                    f'<input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">'
                    + _snapshot_revision_input(snapshot_revision)
                    + f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                    + "".join(f'<input type="hidden" name="section_path" value="{_esc(part)}">' for part in path)
                    + f'<input type="hidden" name="group_reason" value="{_esc(group_reason)}">'
                    + "".join(f'<input type="hidden" name="shown_object_ids" value="{_esc(row["object_id"])}">'
                              for row, _html in chunk)
                    + f'<input type="hidden" name="members_hash" value="{_esc(group_members_hash(row for row, _html in chunk))}">'
                    + '<p>Deze bronregels zijn niet als kennis gevormd en het model kon hun rol niet vaststellen. '
                    'Lees elke regel; vink uit wat wél kennis is. Uitgevinkte regels blijven open.</p><ol>'
                    + "".join(html for _row, html in chunk) + '</ol>'
                    + '<label>Reden voor mijn bronbesluit<input name="reason" required maxlength="4000" '
                    f'value="{_esc("Geen op te nemen kennis: " + section)}"></label>'
                    + '<label><input type="checkbox" name="source_checked" value="1" required>'
                    + ' Ik heb elke aangevinkte bronregel gelezen; zij bevatten geen op te nemen kennis.</label>'
                    + '<button type="submit">Groep bevestigen: geen kennis</button></form>')
            if other:
                body += '<ol>' + "".join(other) + '</ol>'
            for group_command in sorted(group_resets.get((label, path), ())):
                body += ('<form method="post" action="/review/source-group/reset" data-source-group-reset>'
                    f'<input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">'
                    + _snapshot_revision_input(snapshot_revision)
                    + f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                    + f'<input type="hidden" name="group_command_id" value="{_esc(group_command)}">'
                    + '<label>Reden om dit groepsbesluit te heropenen<input name="reason" required maxlength="4000"></label>'
                    + '<button type="submit">Groepsbesluit terugdraaien</button></form>')
            handled = all('data-source-state="handled"' in html for _kind, _obj, html in group)
            open_work = any(str(row.get('object_id') or '') in disposition_ids for _kind, row, _html in group)
            expanded = ' open' if task == 'disposition' and open_work else ''
            source_html += (f'<details data-source-group data-source-state="{"handled" if handled else "open"}"{expanded}>'
                            f'<summary>{_esc(label)} · {_esc(section)} ({len(group)} bronregels)'
                            + ('<span class="source-handled-mark"> · afgehandeld</span>' if handled else '')
                            + '</summary>' + body + '</details>')
        if metadata_items and source_only and edit_exclusions:
            source_html += ('<form method="post" action="/review/source-exclusions">'
                f'<input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">'
                + _snapshot_revision_input(snapshot_revision)
                + f'<input type="hidden" name="command_id" value="{uuid.uuid4().hex}">'
                + f'<h4>Voorgestelde metadata en structuur ({len(metadata_items)})</h4>'
                + '<p>Controleer de bron en de selectie. Dit modelvoorstel is nog geen uitsluiting.</p><ol>'
                + "".join(metadata_items) + '</ol>'
                + '<label>Reden voor mijn bronbesluit<input name="reason" required maxlength="4000"></label>'
                + '<label><input type="checkbox" name="source_checked" value="1" required>'
                + ' Ik heb de geselecteerde bronregels gecontroleerd; zij bevatten geen op te nemen kennis.</label>'
                + '<button type="submit">Geselecteerde bronregels gemotiveerd uitsluiten</button></form>')
        elif metadata_items:
            source_html += (f'<h4>Voorgestelde metadata en structuur ({len(metadata_items)})</h4><ol>'
                            + ''.join(metadata_items) + '</ol>')
            if not source_only and review_path == 'boom':
                source_html += (f'<p><a class="btn-secondary" href="/source-selection?document={_esc(snapshot_id)}&amp;task=disposition">'
                                'Bronregels gemotiveerd uitsluiten in Vorming</a></p>')
        if source_items:
            source_html += (f'<h4>Brongebruik nog te bepalen ({len(source_items)})</h4><ol>'
                            + "".join(source_items) + '</ol>')
        source_html += '</section>'
    if source_only:
        return source_html or '<p class="review-task-empty">Er zijn geen bronregels om af te handelen.</p>'
    if personal_knowledge:
        title = "Jouw open kennisobjecten"
        empty = "Er zijn geen kennisobjecten die jij nu kunt beoordelen."
    else:
        title = labels[task]
        empty = "Er staat geen werk open in deze lijst."
    worklist = f' data-source-worklist="{_esc(source_list)}"' if source_list else ''
    return (
        f'<section class="review-passage-inventory"{worklist}>'
        + _review_task_header(snapshot_id, title, "")
        + navigation
        + ('<ol data-knowledge-proposals class="object-index review-passage-inventory">' + "".join(items) + '</ol>' if items else '')
        + source_html
        + (f'<p class="review-task-empty">{empty}</p>' if not selected else '')
        + '</section>'
    )
