"""Show source passages and their role in the current review."""
from __future__ import annotations

from typing import Any

from src.console_error import ConsoleError
from src.console_presentation_v1 import _esc, _semantic_selection_markup, _source_bound_fields_html
from src.operations_console_v1 import OperationsConsole
from src.review.review_cockpit_v1 import broncontext_parts
from src.review.review_task_v1 import REVIEW_TASKS
from src.review.source_context_review_v1 import projections as source_context_projections, role_of
from src.vorming.source_accountability_v1 import is_source_record
from src.vorming.source_label_hint_v1 import source_label_hint


def _broncontext_html(
    obj: dict[str, Any],
    snapshot_id: str,
    object_id: str,
    passage_ok: bool,
    *,
    task: str = "",
) -> str:
    parts = broncontext_parts(obj)
    lines = []
    hint = source_label_hint(obj)
    if hint:
        lines.append(f'<p data-source-label-hint><strong>{_esc(hint["label"])}</strong></p>')
    for ancestor in parts["ancestor_headings"]:
        lines.append(f'<p class="broncontext-heading">{_esc(ancestor)}</p>')
    if parts["current_heading"]:
        lines.append(f'<p class="broncontext-heading">{_esc(parts["current_heading"])}</p>')
    if parts["previous_paragraph"]:
        lines.append(f'<p class="broncontext-prev">{_esc(parts["previous_paragraph"])}</p>')

    source_exact = str(parts["source_text_exact"] or "")
    origin = str(parts.get("semantic_selection_origin") or "")
    selection_text = str(parts.get("semantic_selection_text") or "")
    spans = parts.get("semantic_spans") or []
    selection_warning = ""
    if source_exact and origin:
        selection_label = (
            "Door Metis voorgestelde bronselectie"
            if origin == "proposal_selected"
            else "Nog niet beoordeelde brontekst"
        )
        lines.append(f'<p class="eyebrow">{_esc(selection_label)}</p>')
        source_markup, found = _semantic_selection_markup(source_exact, selection_text)
        lines.append(
            f'<p class="broncontext-source" data-semantic-origin="{_esc(origin)}" '
            f'data-semantic-span-count="{len(spans)}">{source_markup}</p>'
        )
        if not found:
            selection_warning = (
                '<p class="muted" data-semantic-selection-unresolved>'
                "De opgeslagen bronselectie kon niet eenduidig in deze context worden gemarkeerd. "
                "Controleer daarom de volledige bron."
                "</p>"
            )
    elif source_exact:
        lines.append(
            f'<p class="broncontext-marked"><mark class="broncontext-marked">{_esc(source_exact)}</mark></p>'
        )
    if parts["next_paragraph"]:
        lines.append(f'<p class="broncontext-next">{_esc(parts["next_paragraph"])}</p>')
    missing = ""
    if not passage_ok:
        missing = (
            '<p class="muted">De exacte plaats in het origineel kan niet worden geopend; '
            "goedkeuren blijft uitgeschakeld.</p>"
        )
    return f"""
                  <section class="review-card-bronpassage review-broncontext" data-review-step="b" aria-label="Broncontext">
                    <h4>Bronpassage en context</h4>
                    <div class="broncontext-freeze">{"".join(lines)}</div>
                    {selection_warning}
                    {missing}
                    {_source_bound_fields_html(obj)}
                    <p><a class="btn-secondary" href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(object_id)}{f'&amp;task={_esc(task)}' if task in REVIEW_TASKS else ''}">Open oorspronkelijke bron</a></p>
                  </section>
    """


def _source_context_panel(obj, objects, snapshot_id, *, projection):
    """Show the stored source role, evidence and issues alongside the review."""
    if obj.get("object_type") in {"document", "heading", "path"}:
        return ""
    state = projection.get(str(obj.get("object_id") or ""), {})
    if state.get("role") == "invalid_evidence":
        return ('<section data-source-repair><h3>Bronbewijs herstellen</h3>'
                '<p>De opgeslagen bronverwijzing of contextkoppeling is ongeldig. '
                'Laat de verwerking of koppeling herstellen voordat je een bronbesluit neemt.</p>'
                f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}">Bekijk oorspronkelijke bron</a></section>')
    evidence = source_context_projections(objects)
    oid = str(obj["object_id"])
    current = evidence[oid]
    by_id = {str(row["object_id"]): row for row in objects}
    def source_link(row: dict[str, Any]) -> str:
        return (f'<a href="/review/bronpassage?document={_esc(snapshot_id)}&amp;object={_esc(row["object_id"])}" '
                'target="_blank" rel="noopener">Open oorspronkelijke bron (nieuw tabblad)</a>')

    role = current["role"]
    parts = ['<section class="review-step passage-context" id="passage-context" data-passage-context>',
             '<h3>Controleer de passage en de bijbehorende context</h3>',
             '<p>Staat in de bron een doelgroep, voorwaarde, uitzondering of label die nodig is om deze passage '
             'juist te begrijpen? Controleer de bijbehorende brontekst voordat je de passage goedkeurt.</p>']
    if current["issues"]:
        parts.append('<p class="banner warn">Een koppeling verwijst naar gewijzigde of ontbrekende tekst. '
                     'Controleer de koppeling opnieuw; deze telt nu niet als geldig contextbewijs.</p>')
    if current["links"]:
        parts.append('<section data-confirmed-source-context><h4>Context die bij deze passage is vastgelegd</h4>')
        for link in current["links"]:
            source = by_id.get(str(link.get("source_object_id")))
            label = "Bronlabel" if link.get("role") == "label" else "Contextfragment"
            parts.append(f'<div class="context-choice"><p><strong>{label}</strong></p>'
                         f'<p class="context-literal">{_esc(link.get("text"))}</p><p>{_esc(link.get("reason"))}</p>')
            if source:
                parts.append(source_link(source))
            else:
                parts.append('<p>De contextbron ontbreekt. Laat de beheerder de bronverwijzing controleren.</p>')
            parts.append('</div>')
        parts.append('</section>')
    if role:
        role_label = {'label': 'bronlabel', 'context': 'contextfragment', 'excluded': 'niet opnemen'}.get(role.get('role'), 'bronfragment')
        parts.append(f'<p data-confirmed-source-role>Vastgelegd als {_esc(role_label)}: {_esc(role.get("reason"))}</p>')
    return ''.join(parts) + '</section>'


def _source_context_card(console: OperationsConsole, snapshot_id: str, obj: dict[str, Any],
                         panel: str, *, context_target: str, context_mode: str, task: str,
                         read_inputs=None) -> str:
    """Keep fragment handling separate from approval of independent knowledge."""
    if "data-source-repair" in panel:
        return panel
    if not (is_source_record(obj) or role_of(obj) or (panel and (context_target or context_mode == "source" or
            (source_label_hint(obj) and context_mode != "review")))):
        return ""
    if read_inputs is not None:
        passage_ok = read_inputs.source_available
    else:
        try:
            console.open_source_passage(snapshot_id=snapshot_id, object_id=obj["object_id"])
            passage_ok = True
        except ConsoleError:
            passage_ok = False
    parts = ['<section data-source-role-card><h3>Brontekst koppelen of afhandelen</h3>',
             _broncontext_html(obj, snapshot_id, obj["object_id"], passage_ok, task=task)]
    if source_label_hint(obj) and not role_of(obj) and not is_source_record(obj):
        parts.append('<p>Metis herkent een mogelijk los label. Dit is nog geen bevestigd besluit.</p>'
                     f'<p><a href="/review?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}&amp;context_mode=review">Dit is zelfstandig te beoordelen tekst</a></p>')
    return ''.join(parts) + panel + '</section>'
