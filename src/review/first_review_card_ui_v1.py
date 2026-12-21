"""First review card, its form controls and client-side validation."""
from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlencode

from src.review.review_task_copy_v1 import APPLICABILITY_QUESTION
from src.console_presentation_v1 import (
    ERROR_COPY,
    RELATION_LABELS,
    _esc,
    _object_type_label,
    _review_location,
    _source_bound_fields_html,
)
from src.knowledge_relations_v1 import confirmed_knowledge_relations_of, proposed_knowledge_relations_of
from src.object_taxonomy_v1 import recommendation_strength_sentence, recommendation_strength_ui_applies
from src.operations_console_v1 import ConsoleError, OperationsConsole, review_card_sentence
from src.review import review_interaction_v1
from src.review.four_eyes_v1 import content_requires_four_eyes, requires_four_eyes
from src.review.knowledge_object_state_v1 import derive_ko_state
from src.review.knowledge_path_v1 import content_reviewable, is_structural_projection
from src.review.knowledge_relation_review_v1 import has_semantic_relation_review, relation_choice_value
from src.review.ko_document_context_ui_v1 import read_document_context, render_document_context
from src.review.ko_receipt_ui_v1 import knowledge_connections_html
from src.review.review_card_context_ui_v1 import (
    _context_resolution_copy,
    _decision_paths_html,
    _knowledge_review_html,
    _ko_state_reasons_html,
    _review_context_block,
)
from src.review.review_cockpit_v1 import confirmable_proposed_type, found_under_path, proposed_type_of
from src.review.review_context_v1 import (
    DIRECTION_OUTGOING,
    RESOLUTION_CURRENT,
    RESOLUTION_MISSING,
    review_context,
)
from src.review.review_disposition_choices_ui_v1 import (
    closed_steps_note,
    decision_choices_html,
    follow_up_steps,
    suitability_choices_html,
)
from src.review.review_duty_v1 import authoritative_review_type, review_duty_for
from src.review.review_inventory_ui_v1 import _snapshot_revision_input
from src.review.review_task_v1 import REVIEW_TASKS
from src.review.source_discrepancy_v1 import CATEGORIES
from src.vorming.admission_gate_v1 import admission_of, is_admission_blocked
from src.vorming.heading_parent_list_v1 import heading_visible_text
from src.vorming.recommendation_semantics_v1 import (
    confirmed_recommendation_semantics_of,
    proposed_recommendation_semantics_of,
)


def _checked(selected: str, value: str) -> str:
    return " checked" if selected == value else ""


def _review_validation_script() -> str:
    """Task-local validation; no changes to the home page's shared script."""
    return """<script>
    document.addEventListener('DOMContentLoaded', () => {
      document.querySelectorAll('[data-review-form]').forEach((form) => {
        const button = form.querySelector('[data-submit-review]');
        if (!button) return;
        form.noValidate = true;
        const selected = (name) => form.querySelector('[name="' + name + '"]:checked');
        const errors = () => {
          const missing = [];
          const add = (name, message) => missing.push({name, message});
          const decision = selected('eindoordeel');
          if (!decision) add('eindoordeel', 'Kies een besluit.');
          if (!selected('suitability')) add('suitability', 'Kies of de passage zelfstandig bruikbaar is.');
          if (decision && decision.value === 'goedkeuren') {
            const position = selected('documentpositie_action');
            const type = selected('type_action');
            if (!position) add('documentpositie_action', 'Bevestig de actuele kop.');
            if (!type) add('type_action', 'Bevestig het actuele type.');
            const typeField = form.querySelector('[name="confirmed_object_type"]');
            const proposal = form.querySelector('[name="proposed_object_type"]');
            const kind = type && type.value === 'dit_klopt' ? proposal.value : typeField.value;
            if (kind === 'recommendation' && form.querySelector('[data-recommendation-semantics-block]')) {
              if (!selected('recommendation_direction')) add('recommendation_direction', 'Kies de richting van de aanbeveling.');
              if (!selected('recommendation_strength_level')) add('recommendation_strength_level', 'Kies de sterkte die de bron vermeldt.');
            }
            const relation = form.querySelector('[name="relation_review_ack"]');
            if (relation && !relation.checked) add('relation_review_ack', 'Bevestig de relaties.');
          }
          Array.from(form.elements).filter((field) => field.willValidate && !field.validity.valid)
            .forEach((field) => { if (!missing.some((item) => item.name === field.name))
              add(field.name, field.name === 'comment' ? 'Vul een toelichting in.' : 'Controleer dit veld.'); });
          return missing;
        };
        const showErrors = (missing) => {
          let summary = form.querySelector('[data-review-error-summary]');
          if (!summary) {
            summary = document.createElement('div');
            summary.className = 'banner err'; summary.dataset.reviewErrorSummary = '';
            summary.setAttribute('role', 'alert'); summary.tabIndex = -1;
            form.prepend(summary);
          }
          form.querySelectorAll('[aria-invalid="true"]').forEach((field) => field.removeAttribute('aria-invalid'));
          form.querySelectorAll('[data-review-field-error]').forEach((note) => note.remove());
          form.querySelectorAll('[data-review-error-describedby]').forEach((field) => {
            field.removeAttribute('aria-describedby'); delete field.dataset.reviewErrorDescribedby;
          });
          summary.replaceChildren(); summary.hidden = !missing.length;
          if (!missing.length) return;
          const title = document.createElement('p'); title.textContent = 'Er ontbreekt nog iets'; summary.append(title);
          const list = document.createElement('ul'); summary.append(list);
          missing.forEach((item, index) => {
            const field = form.querySelector('[name="' + item.name + '"]');
            const row = document.createElement('li'); const link = document.createElement('a');
            link.textContent = item.message;
            if (field) {
              if (!field.id) field.id = 'review-required-' + form.querySelector('[name="object_id"]').value + '-' + index;
              field.setAttribute('aria-invalid', 'true'); link.href = '#' + field.id;
              const note = document.createElement('p'); note.className = 'field-error';
              note.dataset.reviewFieldError = ''; note.id = field.id + '-error'; note.textContent = item.message;
              field.closest('section, fieldset, label').append(note);
              if (!field.hasAttribute('aria-describedby')) {
                field.setAttribute('aria-describedby', note.id); field.dataset.reviewErrorDescribedby = '';
              }
              link.addEventListener('click', () => field.focus());
            }
            row.append(link); list.append(row);
          });
          summary.focus();
        };
        const enable = () => { button.disabled = false; };
        form.addEventListener('input', enable); form.addEventListener('change', enable);
        form.addEventListener('submit', (event) => {
          if (event.submitter && event.submitter.hasAttribute('formaction')) return;
          const missing = errors();
          if (missing.length) { event.preventDefault(); showErrors(missing); }
        });
        enable();
      });
    });
    </script>"""


def _knowledge_relation_review_block(
    obj: dict[str, Any],
    objects: list[dict[str, Any]],
    *,
    review_path: str,
    bindings=(),
    fragments=None,
    draft: dict[str, Any] | None = None,
) -> str:
    if not has_semantic_relation_review(obj):
        return ""

    context = review_context(
        obj,
        objects=objects,
        review_path=review_path,
        stage="first_review", bindings=bindings, fragments=fragments
    )
    outgoing_by_key = {}
    for link in context.get("links") or []:
        if link.get("direction") != DIRECTION_OUTGOING:
            continue
        target = link.get("target") if isinstance(link.get("target"), dict) else {}
        key = (
            str(link.get("relation_type") or ""),
            str(target.get("object_id") or ""),
            str(target.get("expected_version") or ""),
        )
        outgoing_by_key[key] = link

    proposed = proposed_knowledge_relations_of(obj)
    confirmed = confirmed_knowledge_relations_of(obj)
    basis = proposed if proposed else confirmed
    confirmed_keys = {
        (
            str(row.get("relation_type") or ""),
            str(row.get("target_object_id") or ""),
            str(row.get("target_object_version") or ""),
        )
        for row in confirmed
    }

    submitted_choices = (draft or {}).get("relation_choice")
    selected_choices = set(submitted_choices) if isinstance(submitted_choices, list) else None
    rows: list[str] = []
    for relation in basis:
        relation_type = str(relation.get("relation_type") or "")
        target_id = str(relation.get("target_object_id") or "")
        target_version = str(relation.get("target_object_version") or "")
        key = (relation_type, target_id, target_version)
        link = outgoing_by_key.get(key) or {}
        target = link.get("target") if isinstance(link.get("target"), dict) else {}
        target_text = str(target.get("text") or target_id)
        resolution = str(target.get("resolution") or RESOLUTION_MISSING)
        resolution_copy = _context_resolution_copy(
            target
            if target
            else {
                "resolution": RESOLUTION_MISSING,
                "expected_version": target_version,
                "current_version": "",
            }
        )
        selected = (
            relation_choice_value(relation) in selected_choices
            if selected_choices is not None else key in confirmed_keys
        )
        checked = " checked" if selected else ""
        label = RELATION_LABELS.get(relation_type, relation_type)
        stale_note = (
            f' <span class="relation-review-stale">({_esc(resolution_copy)})</span>'
            if resolution != RESOLUTION_CURRENT
            else f' <span class="muted">(versie {_esc(target_version)})</span>'
        )
        rows.append(
            '<label class="check relation-review-choice" '
            f'data-relation-resolution="{_esc(resolution)}">'
            f'<input type="checkbox" name="relation_choice" '
            f'value="{_esc(relation_choice_value(relation))}"{checked}>'
            f'<span><b>{_esc(label)}</b> → {_esc(target_text)}{stale_note}</span>'
            "</label>"
        )

    return f"""
      <section class="review-step review-knowledge-relations" data-review-step="relations">
        <h4>Welke relaties kloppen?</h4>
        <div class="relation-review-list">{"".join(rows)}</div>
        <label class="check relation-review-ack">
          <input type="checkbox" name="relation_review_ack" value="1"{_checked((draft or {}).get("relation_review_ack", ""), "1")}>
          <span>Ik heb de voorgestelde relaties gecontroleerd.</span>
        </label>
      </section>
    """


def _stamp_block(obj: dict[str, Any], *, hidden: bool = False) -> str:
    proposed = obj.get("proposed_recommendation_strength") or ""
    confirmed = obj.get("confirmed_recommendation_strength") or ""
    shown = confirmed or proposed
    sentence = recommendation_strength_sentence(shown) if shown else (
        "Sterkte van de aanbeveling: kies DOEN, OVERWEEG of NIET DOEN."
    )
    hidden_attr = " hidden" if hidden else ""
    disabled_attr = " disabled" if hidden else ""
    return f"""
                    <section class="review-step review-stamp" data-stamp-block{hidden_attr}>
                      <h4>Sterkte van de aanbeveling</h4>
                      <p class="stamp-sentence">{_esc(sentence)}</p>
                      <input type="hidden" name="recommendation_strength" value="{_esc(shown)}"{disabled_attr}>
                    </section>
    """


def _recommendation_semantics_block(
    obj: dict[str, Any],
    draft: dict[str, Any],
    *,
    hidden: bool = False,
) -> str:
    proposed = proposed_recommendation_semantics_of(obj)
    confirmed = confirmed_recommendation_semantics_of(obj)
    direction = str(draft.get("recommendation_direction") or confirmed.get("direction") or "")
    strength_level = str(draft.get("recommendation_strength_level") or "")
    if not strength_level and confirmed:
        strength_level = (
            "not_stated"
            if confirmed.get("strength_status") == "not_stated"
            else str(confirmed.get("strength") or "")
        )

    proposed_direction = str(proposed.get("direction") or "")
    if proposed.get("strength_status") == "not_stated":
        proposed_strength = "niet vermeld in de bron"
    elif proposed.get("strength_status") == "unmapped":
        proposed_strength = "expliciete bronterm nog niet gemapt"
    else:
        proposed_strength = {
            "strong": "sterk",
            "weak": "zwak",
        }.get(str(proposed.get("strength") or ""), "niet voorgesteld")
    direction_label = {"for": "aanraden", "against": "afraden"}.get(
        proposed_direction,
        "niet voorgesteld",
    )
    direction_evidence = str(proposed.get("direction_evidence_span") or "")
    strength_evidence = str(proposed.get("strength_evidence_span") or "")
    evidence_html = (
        '<div class="recommendation-semantics-evidence">'
        f'<p><b>Metis stelt voor:</b> richting {_esc(direction_label)}; sterkte {_esc(proposed_strength)}.</p>'
        + (
            f'<p><b>Richting uit de bron:</b> {_esc(direction_evidence)}</p>'
            if direction_evidence
            else ""
        )
        + (
            f'<p><b>Sterkte uit de bron:</b> {_esc(strength_evidence)}</p>'
            if strength_evidence
            else ""
        )
        + "</div>"
    )
    hidden_attr = " hidden" if hidden else ""
    disabled_attr = " disabled" if hidden else ""
    return f"""
                    <section class="review-step review-recommendation-semantics" data-recommendation-semantics-block data-stamp-block{hidden_attr}>
                      <h4>Sterkte van de aanbeveling</h4>
                      {evidence_html}
                      <fieldset>
                        <legend>Richting</legend>
                        <label class="check"><input type="radio" name="recommendation_direction" value="for"{disabled_attr}{_checked(direction, "for")}> Aanraden</label>
                        <label class="check"><input type="radio" name="recommendation_direction" value="against"{disabled_attr}{_checked(direction, "against")}> Afraden</label>
                      </fieldset>
                      <fieldset>
                        <legend>Welke sterkte vermeldt de bron?</legend>
                        {('<div class="banner err" role="alert">' + _esc(ERROR_COPY.get(draft.get("validation_error", ""), "")) + '<p>Je beoordeling is niet opgeslagen. Je invoer staat hieronder nog klaar.</p></div>') if draft.get("validation_error") else ""}
                        <label class="check"><input type="radio" name="recommendation_strength_level" value="strong"{disabled_attr}{_checked(strength_level, "strong")}> Sterk</label>
                        <label class="check"><input type="radio" name="recommendation_strength_level" value="weak"{disabled_attr}{_checked(strength_level, "weak")}> Zwak</label>
                        <label class="check"><input type="radio" name="recommendation_strength_level" value="not_stated"{disabled_attr}{_checked(strength_level, "not_stated")}> Niet vermeld in de bron</label>
                      </fieldset>
                      <select name="recommendation_strength" hidden disabled data-legacy-recommendation-strength-compat aria-hidden="true"></select>
                    </section>
    """


def _source_discrepancy_block(obj: dict[str, Any], draft: dict[str, Any], *, review_path: str) -> str:
    """Optional reviewer report that the knowledge object departs from its source."""
    if review_path != "boom" and not content_reviewable(obj):
        return ""
    chosen = set(draft.get("source_discrepancy") or ())
    boxes = "".join(
        f'<label class="check"><input type="checkbox" name="source_discrepancy" value="{_esc(code)}"'
        f'{" checked" if code in chosen else ""}> {_esc(label)}</label>'
        for code, label in CATEGORIES.items()
    )
    return (
        '<section class="review-step source-discrepancy" data-review-step="discrepancy">'
        "<h4>Als iets ontbreekt of afwijkt</h4>"
        '<p class="field-help">Wijkt het kennisobject af van de originele tekst? Kies wat afwijkt. '
        "Met een gemelde discrepantie kies je daarna correctie of afwijzen; ongewijzigd goedkeuren "
        "kan dan niet.</p>"
        + (('<div class="banner err" role="alert">' + _esc(ERROR_COPY.get(draft["discrepancy_error"], ""))
            + "<p>Je beoordeling is niet opgeslagen. Je invoer staat hieronder nog klaar.</p></div>")
           if draft.get("discrepancy_error") else "")
        + f'<fieldset id="discrepancy-{_esc(obj["object_id"])}">{boxes}</fieldset>'
        "</section>"
    )


def _render_review_card(
    console: OperationsConsole,
    snapshot_id: str,
    obj: dict[str, Any],
    snapshot_objects: list[dict[str, Any]],
    review_path: str,
    draft: dict[str, Any],
    conflict_html: str,
    snapshot_revision: str = "",
    task: str = "",
    context_html: str = "",
    read_inputs=None,
) -> str:
    heading = review_card_sentence(obj)
    proposed = proposed_type_of(obj)
    confirmable = str(obj.get("confirmed_object_type") or confirmable_proposed_type(obj))
    confirmed = obj.get("confirmed_object_type") or ""
    if read_inputs is not None:
        passage_ok = read_inputs.source_available
    else:
        try:
            console.open_source_passage(snapshot_id=snapshot_id, object_id=obj["object_id"])
            passage_ok = True
        except ConsoleError:
            passage_ok = False
    bindings = (read_inputs.bindings if read_inputs is not None else
                console.object_review_bindings(snapshot_id, objects=snapshot_objects))
    fragments = (read_inputs.fragments if read_inputs is not None else console.review_source_fragments(snapshot_id))
    disabled = "" if passage_ok else " disabled"
    gate = str(admission_of(obj).get("gate_result") or "")
    admission_notice = ""
    if is_admission_blocked(obj, review_path=review_path) or (review_path != "boom" and gate != "allowed" and authoritative_review_type(obj) != "heading"):
        admission_notice = (
            "Deze passage kan nog niet worden goedgekeurd. Een correctie of gemotiveerde afhandeling is nodig."
            if gate == "blocked" else
            "Deze passage is nog niet beschikbaar voor goedkeuring."
        )
    current_duty = review_duty_for(
        obj, review_path=review_path,
        bindings=bindings, fragments=fragments,
    )
    approval_disabled = disabled or (" disabled" if current_duty is None else "")
    structural_heading = review_path != "boom" and is_structural_projection(obj)
    heading_owner = ('<p data-heading-owner>De koppen van een richtlijn worden in de inhoudsopgave bevestigd.</p>'
                     if structural_heading else '')
    repair_guidance = ''
    if review_path == 'boom' and 'decision_unit_graph_unresolved' in admission_of(obj).get('reason_codes', []):
        repair_guidance += '<p><a href="/source-selection?' + _esc(urlencode(dict(document=snapshot_id, task='graph'))) + '">Beslisstructuur herstellen in Vorming</a></p>'
    four_eyes_html = ""
    if requires_four_eyes(obj, confirmed_type=confirmed or None):
        four_eyes_html = (
            '<div class="banner warn">Voor deze passage is een '
            "<b>onafhankelijke tweede beoordeling nodig</b>.</div>"
        )
    if content_requires_four_eyes(obj):
        four_eyes_html += '<p data-four-eyes-advice>Metis adviseert een tweede beoordeling voor deze passage.</p>'
    path_text = found_under_path(obj)
    parent_id = str(obj.get('parent_object_id') or '')
    parent = next((row for row in snapshot_objects if row['object_id'] == parent_id), None)
    placement = (
        '<p data-current-parent="' + _esc(parent_id) + '">Actuele kop: <b>' +
        _esc(heading_visible_text(parent)) + '</b>. De vindplaats hierboven hoort bij de oorspronkelijke bron.</p>'
        if parent is not None else ''
    )
    requested_parent_id = str(draft.get('parent_choice') or '')
    requested_parent = next((row for row in snapshot_objects if row['object_id'] == requested_parent_id), None)
    if requested_parent is not None and requested_parent_id != parent_id:
        placement += ('<p data-requested-parent="' + _esc(requested_parent_id) +
            '">Nog niet opgeslagen kopkeuze: <b>' + _esc(heading_visible_text(requested_parent)) + '</b>.</p>')
    proposed_label = _object_type_label(proposed or confirmable)
    classification_note = (
        f'Eerder bevestigd type: <b>{_esc(_object_type_label(str(confirmed)))}</b>. '
        f'Oorspronkelijk voorstel van Metis: {_esc(proposed_label)}.'
        if confirmed else
        f'Metis stelt voor: <b>{_esc(proposed_label)}</b>. Dit type is nog niet door jou bevestigd.'
    )
    if review_path == "boom":
        classification_note = (
            f'Eerder bevestigd type: <b>{_esc(_object_type_label(str(confirmed)))}</b>.'
            if confirmed else
            f'Huidige indeling: <b>{_esc(proposed_label)}</b>. Dit type is nog niet door jou bevestigd.'
        )
    # Legacy POST drafts survive conflicts without restoring an editable correction entrance.
    correction_draft = (
        '<label>Niet opgeslagen correctie (alleen lezen)'
        '<textarea name="proposed_correction" readonly data-unsaved-review-draft>' +
        _esc(draft['proposed_correction']) + '</textarea></label>'
        if draft.get('proposed_correction') else ''
    )
    derived = derive_ko_state(obj, review_path=review_path, bindings=bindings, fragments=fragments)
    return f"""
                <p><a class="btn-secondary" href="{_esc(_review_location(console, snapshot_id, task=task or "contextual"))}">← Terug naar kennisvoorstellen</a></p>
                <article class="object review-card-two-column" data-object-id="{_esc(obj["object_id"])}" data-object-type="{_esc(proposed or confirmable)}" data-confirmed-type="{_esc(str(confirmed or ""))}">
                    <div class="review-decision-layout">
                    <div class="review-source-column">
                    {render_document_context(snapshot_id, obj, snapshot_objects, task=task,
                        source=read_document_context(console, read_inputs, obj))}
                    <details class="ko-source-proof"><summary>Bronbewijs bij het voorstel</summary>{_source_bound_fields_html(obj)}</details>
                    </div>
                    <div class="review-choices-column">
                    {_knowledge_review_html(obj, snapshot_objects, state_label=derived['state'], include_context=False,
                        reason_html=_ko_state_reasons_html(derived))}
                    {knowledge_connections_html(obj, snapshot_objects, include_proposals=True)}
                    {_decision_paths_html(console, snapshot_id, obj, snapshot_objects)}
                    <details><summary>Verbonden passages en hun bron</summary>{_review_context_block(
                        obj,
                        snapshot_objects,
                        snapshot_id=snapshot_id,
                        review_path=review_path,
                        task=task, bindings=bindings, fragments=fragments
                    )}{context_html}</details>
                  <form id="review-form-{_esc(obj["object_id"])}" class="review-decision-form" method="post" action="/review" data-review-form>
                    <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
                    <input type="hidden" name="object_id" value="{_esc(obj["object_id"])}">
                    <input type="hidden" name="return_task" value="{_esc(task if task in REVIEW_TASKS else '')}">
                    <input type="hidden" name="interaction_id" value="{_esc(review_interaction_v1.new_review_interaction_id())}">
                    {_snapshot_revision_input(snapshot_revision)}
                    <input type="hidden" name="proposed_object_type" value="{_esc(confirmable)}">
                    <input type="hidden" name="found_under" value="{_esc(path_text)}">
                    <input type="hidden" name="decision" value="">
                    {four_eyes_html}{heading_owner}
                    {conflict_html}

                    {f'<p>{_esc(admission_notice)}</p>' if admission_notice else ''}{repair_guidance}
                    <section class="review-step" data-review-step="c">
                      {suitability_choices_html(str(draft.get("suitability", "")), question=APPLICABILITY_QUESTION)}
                      {closed_steps_note()}
                    </section>
                    <section class="review-step" data-review-question="completeness">
                      <h4>Is dit compleet?</h4>
                      <p>Vergelijk de claim, voorwaarden, uitzonderingen en onderbouwing met de broncontext links. Open zo nodig de hele sectie.</p>
                      {follow_up_steps("correction")}{_source_discrepancy_block(obj, draft, review_path=review_path)}</div>
                    </section>
                    {follow_up_steps("approval")}
                    <section class="review-step" data-review-step="d">
                      <h4>Staat dit op de juiste plek?</h4>
                      <p>Gevonden onder: <b>{_esc(path_text or "het document")}</b></p>
                      {placement}
                      <label class="check"><input type="radio" name="documentpositie_action" value="dit_klopt"{_checked(draft.get("documentpositie_action", ""), "dit_klopt")}> Dit klopt</label>
                      <input type="hidden" name="parent_choice" value="{_esc(draft.get('parent_choice') or obj.get('parent_object_id') or '')}">
                    </section>
                    <details class="ko-required-confirmations" open><summary>Type, richting, sterkte en relaties bevestigen</summary>
                    <section class="review-step" data-review-step="e" id="classification-{_esc(obj["object_id"])}">
                      <h4>Wat voor informatie is dit?</h4>
                      <p>{classification_note}</p>
                      <label class="check"><input type="radio" name="type_action" value="dit_klopt"{_checked(draft.get("type_action", ""), "dit_klopt")}> Dit klopt</label>
                      <input type="hidden" name="confirmed_object_type" value="{_esc(confirmable)}"{disabled}>
                    </section>
                    {(
                        _stamp_block(obj, hidden=not recommendation_strength_ui_applies(obj))
                        if review_path == "boom"
                        else _recommendation_semantics_block(
                            obj,
                            draft,
                            hidden=not (
                                draft.get("validation_error")
                                or (obj.get("confirmed_object_type") or obj.get("object_type"))
                                == "recommendation"
                            ),
                        )
                    )}
                    {_knowledge_relation_review_block(
                        obj,
                        snapshot_objects,
                        review_path=review_path,
                        draft=draft, bindings=bindings, fragments=fragments
                    )}
                    </details></div>
                    <section class="review-step" data-review-step="f">
                      {decision_choices_html(str(obj["object_id"]), str(draft.get("eindoordeel", "")),
                                             approval=None if structural_heading else approval_disabled)}
                      <p class="field-help" data-decision-hint aria-live="polite">Kies een eindoordeel.</p>
                      <div class="decision-comment" data-comment-field hidden>
                        <label for="comment-{_esc(obj["object_id"])}">Toelichting (verplicht)</label>
                        <textarea id="comment-{_esc(obj["object_id"])}" name="comment">{html.escape(draft.get("comment", ""), quote=True)}</textarea>
                      </div>
                      {correction_draft}<button class="btn-primary" type="submit" data-submit-review>Beoordeling opslaan en volgende</button>
                    </section>
                  </form>
                    </div></div>
                </article>
                {_review_validation_script()}
                """
