"""FastAPI HTML surface for the internal operations console.

Task-oriented researcher door over the knowledge kernel (Protocol v2.9).
Not the Product API, not a care-app frontend, and not a public website.
Chat is not a room.
"""
from __future__ import annotations

from src.request_diagnostics_v1 import diagnostic_phase, note_handled_error

import asyncio
import hashlib
import html
import json
import os
import re
import uuid
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.documents.document_status_v1 import DOCUMENT_STATUS_LABELS
from src.review.heading_batch_v1 import confirm_heading_batch
from src.review.four_eyes_v1 import requires_four_eyes, content_requires_four_eyes
from src.settings.api_access_v1 import ApiAccessConflict, ApiAccessError, ApiAccessStoreError, PostgresApiAccessStore, DEFAULT_SCOPES, VALID_SCOPES
from src.review.beslisboom_path_v1 import CLOSED_BOOM_TYPES, review_path_for_klasse
from src.vorming.heading_parent_list_v1 import heading_visible_text
from src.object_taxonomy_v1 import (
    CLOSED_OBJECT_TYPES,
    recommendation_strength_sentence,
    recommendation_strength_ui_applies,
    review_priority_rank,
)
from src.vorming.admission_gate_v1 import admission_of, is_admission_blocked
from src.vorming.recommendation_semantics_v1 import (
    confirmed_recommendation_semantics_of,
    proposed_recommendation_semantics_of,
)
from src.knowledge_relations_v1 import (
    confirmed_knowledge_relations_of,
    proposed_knowledge_relations_of,
)
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.review.knowledge_relation_review_v1 import (
    has_semantic_relation_review,
    relation_choice_value,
)
from src.review.review_duty_v1 import authoritative_review_type, review_duty_for, review_duty_lane, reviewer_route_for
from src.review import review_interaction_v1
from src.review.review_interaction_v1 import build_review_interaction_evidence
from src.review.review_context_v1 import (
    AUTHORITY_CONFIRMED,
    DIRECTION_INCOMING,
    DIRECTION_OUTGOING,
    RESOLUTION_CURRENT,
    RESOLUTION_MISSING,
    RESOLUTION_VERSION_MISMATCH,
    review_context,
)
from src.review.domain_dimensions_v1 import processing_issue_objects
from src.vorming.processing_diagnostics_v1 import (
    passage_export_rows,
    passage_export_csv,
    processing_diagnostic_rows,
    processing_diagnostics,
)
from src.vorming.processing_evidence_export_v1 import processing_evidence_zip
from src.vorming.source_label_hint_v1 import source_label_hint
from src.review.source_context_review_v1 import projections as source_context_projections, role_of, links_of
from src.review.review_disposition_choices_ui_v1 import (
    conflict_message as disposition_conflict_message,
    decision_choices_html,
    closed_steps_note,
    follow_up_steps,
    suitability_choices_html,
)
from src.review.review_cockpit_v1 import (
    SUITABILITY_VALUES,
    broncontext_parts,
    confirmable_proposed_type,
    found_under_path,
    map_eindoordeel,
    proposed_type_of,
    why_selected,
)
from src.ingest.ingest_limits_v1 import (
    INGEST_PAYLOAD_TOO_LARGE,
    URL_DESTINATION_NOT_ALLOWED,
    install_ingest_limits,
    read_upload_limited,
)
from src.vorming.llm_provider_v1 import load_llm_provider_config
from src.vorming.passage_formation_policy_v1 import SEMANTIC_MODE, SEMANTIC_V2_MODE, SEMANTIC_V3_MODE
from src.operations_console_v1 import (
    ALLOWED_CLASSES,
    ALLOWED_DELETE_NEXT,
    CONSOLE_VERSION,
    PRE_REVIEW_BLOCKED,
    PROCESSING_NOT_STARTED,
    ConsoleError,
    OperationsConsole,
    REPO_ROOT,
    SNAPSHOT_OBJECT_WRITE_CONFLICT,
    review_card_sentence,
    review_lane,
    review_row_status,
    review_row_title,
    review_stacks,
    slow_review_duty,
)
from src.review.open_original_v1 import OpenOriginalError, full_document_segments, parse_page_bbox, researcher_visible_prose
from src.review.review_disposition_v1 import definitive_review_disposition
from src.publication.publication_readiness_v1 import review_followup_queues
from src.product_security_v1 import SlidingWindowRateLimiter
from src.review.proportionate_review_v1 import (
    ProportionateReviewConsole,
    regular_individual_review_queue,
    render_normal_risk_batch_panel,
    review_queue_page as _review_queue_page,
)
from src.serving_relations_v1 import CLOSED_RELATION_TYPES, proposed_relations
from src.settings.metis_dictionary_ui import render as render_metis_dictionary
from src.review.review_inventory_read_v1 import (
    _review_inventory_selection, review_check_rows,
)
from src.review.review_inventory_ui_v1 import (
    _SOURCE_KIND_LABELS, _review_bindings, _review_inventory, _review_task_header,
    _snapshot_revision_input, _source_category_tiles,
)
from src.console_presentation_v1 import (
    BLOCKER_LABELS, BRAND_DIR, COOKIE, ERROR_COPY,
    OBJECT_TYPE_LABELS, PAGE_FINDING_COPY, RELATION_LABELS, REVIEW_TASKS,
    STATUS_LABELS, _CONSOLE_NAV_END, _RECOMMENDATION_DIRECTION_VALUES, _RECOMMENDATION_STRENGTH_LEVEL_VALUES,
    _REVIEW_DRAFT_DEFAULTS, _REVIEW_DRAFT_SETS, _brand_stylesheet_url, _care_companion,
    _document_card_heading, _document_list_page, _document_status, _document_summary,
    _esc, _formation_incomplete_banner, _lane_total, _metis_mark,
    _nav, _object_type_label, _page, _review_conflict_html,
    _review_formation_notice, _review_is_final, _review_location, _review_progress_summary,
    _review_was_revised, _sanitize_review_draft, _semantic_selection_markup, _session_warning,
    _source_bound_fields_html, _status_label, _task_links, count_scope_label,
    knowledge_progress, requested_review_task,
)

SERVICE_VERSION = CONSOLE_VERSION
FILENAME_HINT = (
    "Bestandsnaam: letters, cijfers, punt, streepje of underscore. "
    "Spaties en accenten worden automatisch aangepast. "
    "De titel hieronder mag wél spaties bevatten."
)
def normalize_review_task(value: str) -> str:
    task = str(value or "").strip()
    return task if task in REVIEW_TASKS else ""


def _passage_formation_status_html(state: OperationsConsole) -> str:
    reader = getattr(state, "_passage_formation_mode_reader", None)
    mode = reader() if callable(reader) else ""
    if mode in {SEMANTIC_MODE, SEMANTIC_V2_MODE, SEMANTIC_V3_MODE}:
        label = "Semantisch met bronbewijs" if mode in {SEMANTIC_V2_MODE, SEMANTIC_V3_MODE} else "Semantisch"
        detail = (
            "Deze modus geldt voor de modelverwerking van bronpassages. "
            "Richtlijnen worden handmatig geannoteerd. Review blijft verplicht."
        )
    else:
        label = "Configuratiefout"
        detail = (
            "De passage-formation configuratie is ongeldig. Nieuwe verwerking wordt "
            "fail-closed geblokkeerd."
        )
    return (
        '<div class="banner formation-mode-status" role="status">' 
        f'<strong>Actieve verwerkingsmodus: {_esc(label)}</strong>'
        f'<p class="field-help">{_esc(detail)}</p>'
        "</div>"
    )
STATUS_LABELS.update(DOCUMENT_STATUS_LABELS)
# Per page finding: what went wrong and the repair action, in that order.
def _checked(selected: str, value: str) -> str:
    return " checked" if selected == value else ""


def _beeldmerk() -> str:
    return (
        '<img class="beeldmerk" src="/brand/venvn-beeldmerk.png" '
        'width="94" height="32" alt="v&amp;vn">'
    )


def _metis_wordmark() -> str:
    return (
        '<img class="metis-wordmark" src="/brand/metis-wordmark.jpg" '
        'width="1000" height="363" alt="Metis — V&amp;VN Data Services">'
    )


def _login_brand() -> str:
    return f"""
    <div class="login-brand">
      <a class="login-wordmark" href="/login" aria-label="Metis — V&amp;VN Data Services">
        {_metis_wordmark()}
      </a>
      <div class="venvn-endorsement">
        <span>Een dienst van</span>
        {_beeldmerk()}
      </div>
    </div>
    """


_MY_WORK_UNAVAILABLE = "Tijdelijk niet beschikbaar"


def _home_metric(label, href, key, value, *, hidden=False):
    visibility = ' hidden' if hidden else ''
    return f"""
    <a class="my-work-document-card" href="{href}" data-my-work-metric="{key}"{visibility}>
      <span>{label}</span>
      <span data-my-work-count role="status">{_MY_WORK_UNAVAILABLE if value is None else value}</span>
    </a>
    """


def _home_actions(formation, review, publication, *, unavailable):
    groups = []
    hidden_count = 0
    for key, workplace, actions in (
        ("formation", "Vorming", formation), ("review", "Review", review), ("publication", "Publicatie", publication)
    ):
        failed = key in unavailable
        if not actions and not failed:
            continue
        rows = []
        for index, action in enumerate(actions):
            overflow = ' data-my-work-overflow' if index else ''
            rows.append(
                f'<li class="my-work-action"{overflow}>'
                f'<span><strong>{_esc(action["title"])}</strong> <span class="muted">·&nbsp;{_esc(action["version"])}</span></span>'
                f'<a class="btn-primary" href="{_esc(action["href"])}">{_esc(action["label"])}'
                f'<span class="sr-only"> — {_esc(action["title"])}</span></a></li>'
            )
        count = "" if failed else f' <span class="muted">({len(rows)})</span>'
        notice = (
            '<div class="my-work-action"><span class="muted">Niet geladen</span>'
            f'<form action="/" method="get" data-my-work-retry="{key}">'
            '<button class="btn-secondary" type="submit">Opnieuw proberen</button></form></div>'
            if failed else ""
        )
        tasks = f'<ul class="my-work-action-list" role="list">{"".join(rows)}</ul>' if rows else ""
        groups.append(f'<div class="my-work-workplace"><h3>{workplace}{count}</h3>{notice}{tasks}</div>')
        hidden_count += max(0, len(rows) - 1)
    if not groups:
        return ""
    toggle = (
        '<button class="my-work-toggle" type="button" aria-controls="my-work-groups" aria-expanded="false" '
        f'data-my-work-toggle="{hidden_count}" hidden>Zie meer (nog {hidden_count})</button>'
        if hidden_count else ""
    )
    return '<div id="my-work-groups">' + "".join(groups) + '</div>' + toggle


_MY_WORK_REFRESH = """
<script>
(() => {
  const panel = document.querySelector('.my-work');
  const documents = panel.querySelector('[data-my-work-metric="documents"] [data-my-work-count]');
  const published = panel.querySelector('[data-my-work-metric="published"] [data-my-work-count]');
  const review = panel.querySelector('[data-my-work-metric="review"]');
  const reviewCount = review.querySelector('[data-my-work-count]');
  const actions = panel.querySelector('[data-my-work-actions]');
  const signedOut = panel.querySelector('[data-my-work-signed-out]');
  const freshness = panel.querySelector('[data-my-work-freshness]');
  const updatedTime = freshness.querySelector('time');
  const timeFormat = new Intl.DateTimeFormat('nl-NL', {dateStyle: 'short', timeStyle: 'short'});
  const heading = panel.querySelector('#my-work-title');
  let lastUpdated = new Date();
  let inFlight = false;
  let expired = false;
  let expanded = false;
  let renderedActions = actions.innerHTML;

  const renderDisclosure = () => {
    actions.toggleAttribute('data-my-work-collapsed', !expanded);
    const toggle = actions.querySelector('[data-my-work-toggle]');
    if (!toggle) return;
    toggle.hidden = false;
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.textContent = expanded ? 'Toon minder' : `Zie meer (nog ${toggle.dataset.myWorkToggle})`;
  };
  actions.addEventListener('click', event => {
    if (!event.target.closest('[data-my-work-toggle]')) return;
    expanded = !expanded;
    renderDisclosure();
  });
  renderDisclosure();

  const show = (node, value) => {
    if (node.textContent !== value) node.textContent = value;
  };
  const showCount = (node, value) => {
    if (Number.isSafeInteger(value)) show(node, String(value));
  };
  const updateActions = (html) => {
    if (renderedActions === html) return;
    const focused = actions.contains(document.activeElement) ? document.activeElement : null;
    const href = focused?.getAttribute('href');
    const retry = focused?.closest('[data-my-work-retry]')?.dataset.myWorkRetry;
    renderedActions = html;
    actions.innerHTML = html;
    renderDisclosure();
    if (focused) {
      let replacement;
      if (href) {
        replacement = Array.from(actions.querySelectorAll('a')).find(node =>
          node.getAttribute('href') === href && (expanded || !node.closest('[data-my-work-overflow]')));
      } else if (retry) {
        replacement = actions.querySelector(`[data-my-work-retry="${CSS.escape(retry)}"] button`);
      } else {
        replacement = actions.querySelector('[data-my-work-toggle]');
      }
      (replacement || heading).focus();
    }
  };
  const clear = () => {
    show(documents, '');
    show(published, '');
    show(reviewCount, '');
    updateActions('');
  };
  const markStale = () => {
    if (!freshness.hidden) return;
    updatedTime.dateTime = lastUpdated.toISOString();
    updatedTime.textContent = timeFormat.format(lastUpdated);
    freshness.hidden = false;
  };
  const hideFreshness = () => {
    if (freshness.contains(document.activeElement)) heading.focus();
    freshness.hidden = true;
  };

  const refresh = async () => {
    if (expired || inFlight || document.visibilityState !== 'visible') return;
    inFlight = true;
    try {
      const response = await fetch('/mijn-werk/status', {
        cache: 'no-store',
        credentials: 'same-origin',
        signal: AbortSignal.timeout(10000),
      });
      if (response.status === 401 || response.status === 403) {
        expired = true;
        clear();
        review.hidden = true;
        signedOut.hidden = false;
        hideFreshness();
        return;
      }
      if (!response.ok) {
        markStale();
        return;
      }
      const payload = await response.json();
      if (typeof payload.actions_html !== 'string' || typeof payload.review_visible !== 'boolean'
          || ![payload.documents, payload.published, payload.review].every(value =>
            value === null || Number.isSafeInteger(value))) {
        markStale();
        return;
      }
      showCount(documents, payload.documents);
      showCount(published, payload.published);
      if (payload.review_visible) showCount(reviewCount, payload.review);
      else show(reviewCount, '');
      review.hidden = !payload.review_visible;
      updateActions(payload.actions_html);
      lastUpdated = new Date();
      hideFreshness();
    } catch (_) {
      markStale();
    } finally {
      inFlight = false;
    }
  };

  panel.addEventListener('submit', event => {
    if (!event.target.matches('[data-my-work-retry]')) return;
    event.preventDefault();
    refresh();
  });
  window.setInterval(refresh, 15000);
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) refresh();
  });
})();
</script>
"""


def _document_evidence_link(account: dict[str, Any], envelope: dict[str, Any] | None) -> str:
    if not envelope:
        return ""
    roles = set(account["roles"])
    query = _esc(urlencode({"document": envelope["snapshot_id"]}))
    if "researcher" in roles or (
        "reviewer" in roles and account["account_id"] in envelope.get("named_reviewers", [])
    ):
        return f'<p><a href="/tree?{query}#bewijs">Bekijk bewijs en downloads</a></p>'
    if "publisher" in roles:
        return f'<p><a href="/publish?{query}#bewijs">Bekijk publicatiebewijs</a></p>'
    return ""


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


def _class_options(selected: str = "richtlijn") -> str:
    return "".join(
        f'<option value="{_esc(name)}"{" selected" if name == selected else ""}>{_esc(name)}</option>'
        for name in ALLOWED_CLASSES
    )


def _document_options(rows: list[dict[str, Any]], selected: str = "") -> str:
    options = ['<option value="">Kies een document</option>']
    for row in rows:
        label = f'{row["title"]} · {row["version"]} · {row["family"]}'
        snap = row["snapshot_id"]
        options.append(
            f'<option value="{_esc(snap)}"{" selected" if snap == selected else ""}>{_esc(label)}</option>'
        )
    return "".join(options)


def _context_resolution_copy(endpoint: dict[str, Any]) -> str:
    resolution = str(endpoint.get("resolution") or "")
    expected = str(endpoint.get("expected_version") or "")
    current = str(endpoint.get("current_version") or "")
    if resolution == RESOLUTION_CURRENT:
        return f"versie {expected}"
    if resolution == RESOLUTION_VERSION_MISMATCH:
        return (
            f"verwacht versie {expected}; actuele versie {current}. "
            "Deze relatie is niet automatisch aangepast."
        )
    if resolution == RESOLUTION_MISSING:
        return f"verwacht versie {expected}; passage ontbreekt in deze werkversie"
    return f"versie {expected}"


def _review_context_block(
    obj: dict[str, Any],
    objects: list[dict[str, Any]],
    *,
    snapshot_id: str,
    review_path: str,
    bindings=(),
    fragments=None,
    task: str = "",
) -> str:
    context = review_context(
        obj,
        objects=objects,
        review_path=review_path, bindings=bindings, fragments=fragments
    )
    links = context.get("links") or []
    if not links:
        return ""

    snap = quote(str(snapshot_id), safe="")
    normalized_task = normalize_review_task(task)
    task_query = f"&task={quote(normalized_task, safe='')}" if normalized_task else ""
    rows: list[str] = []
    for link in links:
        outgoing = link.get("direction") == DIRECTION_OUTGOING
        related = link.get("target") if outgoing else link.get("source")
        related = related if isinstance(related, dict) else {}
        relation_type = str(link.get("relation_type") or "")
        label = RELATION_LABELS.get(relation_type, relation_type)
        authority = str(link.get("authority") or "")
        authority_label = (
            "Bevestigde relatie"
            if authority == AUTHORITY_CONFIRMED
            else "Voorstel van Metis"
        )
        direction_label = "uitgaand" if outgoing else "inkomend"
        text = str(related.get("text") or related.get("object_id") or "")
        object_id = str(related.get("object_id") or "")
        object_type = _object_type_label(str(related.get("object_type") or ""))
        resolution = str(link.get("resolution") or RESOLUTION_CURRENT)
        stale_endpoint = (
            link.get("stale_endpoint")
            if isinstance(link.get("stale_endpoint"), dict)
            else None
        )
        resolution_copy = _context_resolution_copy(
            stale_endpoint if stale_endpoint is not None else related
        )
        stale_class = " relation-context-stale" if resolution != RESOLUTION_CURRENT else ""
        warning = ""
        if resolution != RESOLUTION_CURRENT:
            warning = (
                '<p class="banner warn relation-context-warning">'
                f'{_esc(resolution_copy)}</p>'
            )
        duty = related.get("review_duty")
        duty_copy = ""
        if isinstance(duty, dict):
            stage = str(duty.get("stage") or "")
            duty_copy = (
                "Tweede beoordeling open"
                if stage == "second_review"
                else "Nog te beoordelen"
            )
        else:
            duty_copy = "Geen open reviewplicht"

        open_link = ""
        if object_id and resolution != RESOLUTION_MISSING:
            location = f'/review?document={snap}&object={quote(object_id, safe="")}{task_query}'
            open_link = (
                f'<a class="btn-secondary relation-context-open" '
                f'href="{_esc(location)}">'
                "Open passage</a>"
            )

        rows.append(
            f'<article class="relation-context-item{stale_class}" '
            f'data-relation-authority="{_esc(authority)}" '
            f'data-relation-direction="{_esc(direction_label)}" '
            f'data-relation-resolution="{_esc(resolution)}">'
            f'<p class="eyebrow">{_esc(authority_label)}</p>'
            f'<p><b>{_esc(label)}</b> · {_esc(direction_label)}</p>'
            f'<p>{_esc(text)}</p>'
            f'<p class="meta"><span>type <b>{_esc(object_type)}</b></span> '
            f'<span>{_esc(resolution_copy)}</span> '
            f'<span>{_esc(duty_copy)}</span></p>'
            f'{warning}{open_link}'
            "</article>"
        )

    return f"""
      <section class="review-card-context review-step" data-review-step="context" aria-label="Samenhang met andere kennisobjecten">
        <h4>Samenhang met andere kennisobjecten</h4>
        <div class="relation-context-list">{"".join(rows)}</div>
      </section>
    """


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


def _document_row_summary(row: dict[str, Any], *, blocked: bool, not_started: bool = False) -> str:
    """Documenten row: title and version on the left, the status as a label on the right."""
    tone = "warn" if blocked and not not_started else "neutral"
    label = "nog niet gestart" if not_started else _status_label(_document_status(row))
    return (f'<span class="document-row-text"><span class="doc-title">{_esc(row["title"])}</span>'
            f'<span class="meta">Versie {_esc(row["version"])} · {_esc(row.get("class"))}</span></span>'
            f'<span class="document-status" data-tone="{tone}">'
            f'<span class="visually-hidden">Status: </span>{_esc(label)}</span>')


def _document_action_row(label: str, body: str) -> str:
    """One Documenten action: a fixed label column and its content."""
    return (f'<section class="document-action"><h3 class="document-action-label">{_esc(label)}</h3>'
            f'<div class="document-action-body">{body}</div></section>')


def _can_delete_unpublished(account: dict[str, Any] | None, row: dict[str, Any]) -> bool:
    from src.operations_console_v1 import unpublished_delete_permitted
    return unpublished_delete_permitted(account, row)


def _unpublished_delete_control(
    row: dict[str, Any],
    *,
    account: dict[str, Any] | None,
    console: OperationsConsole,
    next_path: str,
    mutable: bool | None = None,
) -> str:
    """Researcher Dutch delete control. Documenten room (/tree) only. Type-to-confirm title."""
    if next_path != "/tree":
        return ""
    snap = str(row.get("snapshot_id") or "")
    if not snap:
        return ""
    from src.documents.test_document_deletion_ui_v1 import control as test_delete_control
    test_control = test_delete_control(account, snap, _esc)
    if test_control:
        return test_control
    if "uploader_account_id" not in row:
        try:
            row = {**row, "uploader_account_id": console._envelope(snap).get("uploader_account_id")}
        except ConsoleError:
            return ""
    if not _can_delete_unpublished(account, row):
        return ""
    if mutable is False:
        return ""
    if mutable is None:
        try:
            if console.snapshot_is_published(snap):
                return ""
        except ConsoleError:
            return ""
    title = str(row.get("title") or "")
    target = next_path if next_path in ALLOWED_DELETE_NEXT else "/tree"
    return f"""
      <details class="document-danger">
      <summary>Document verwijderen</summary>
      <form class="delete-unpublished" method="post" action="/documents/delete">
        <input type="hidden" name="snapshot_id" value="{_esc(snap)}">
        <input type="hidden" name="next" value="{_esc(target)}">
        <p class="delete-title-confirm">
          <span>Documenttitel</span>
          <strong class="delete-title-shown">{_esc(title)}</strong>
        </p>
        <label>Typ de exacte documenttitel
          <input name="confirm_title" autocomplete="off" required>
        </label>
        <label class="check">
          <input type="checkbox" name="confirm" value="1">
          <span>Ik bevestig dat ik dit unpublished document wil verwijderen</span>
        </label>
        <button class="btn-secondary" type="submit">Verwijder unpublished document</button>
      </form>
      </details>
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


def _source_discrepancy_block(obj: dict[str, Any], draft: dict[str, Any], *, review_path: str) -> str:
    """Optional reviewer report that the knowledge object departs from its source."""
    from src.review.knowledge_path_v1 import content_reviewable
    from src.review.source_discrepancy_v1 import CATEGORIES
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


def _review_index_item(
    obj: dict[str, Any],
    snapshot_id: str,
    *,
    checkbox: bool = False,
    reason: str = "",
    task: str = "",
    ko_state: str = "",
) -> str:
    title = review_row_title(obj)
    status = ko_state or review_row_status(obj)
    task_query = f"&amp;task={_esc(task)}" if task in REVIEW_TASKS else ""
    link = (
        f'<a class="review-row-title" href="/review?document={_esc(snapshot_id)}&amp;object={_esc(obj["object_id"])}{task_query}">'
        f"{_esc(title)}</a>"
    )
    status_html = f'<span class="review-row-status">{_esc(status)}</span>'
    if checkbox:
        return (
            '<li class="review-row">'
            f'<label class="review-select-target"><input type="checkbox" name="object_ids" '
            f'value="{_esc(obj["object_id"])}"><span class="visually-hidden">Selecteer {_esc(title)}</span></label>'
            f'{link}{status_html}'
            "</li>"
        )
    return f'<li class="review-row">{link}{status_html}</li>'


def _review_section_groups(
    objects: list[dict[str, Any]],
    snapshot_id: str,
    *,
    priority_ids: set[str] | None = None,
    task: str = "contextual",
    context_objects: list[dict[str, Any]] | None = None,
    review_path: str = "richtlijn",
    bindings=(),
    fragments=None,
) -> str:
    """Presentation only: preserve exact source paths and existing object links."""
    priority_ids = priority_ids or set()
    from src.vorming.confirmed_document_structure_v1 import confirmed_section
    groups: dict[tuple[bool, tuple[str, ...]], tuple[tuple[str, ...], list[dict[str, Any]]]] = {}
    for obj in objects:
        section = confirmed_section(obj)
        if section is not None:
            key, titles = (True, tuple(section['anchors'])), tuple(section['titles'])
        else:
            raw_path = admission_of(obj).get("section_path") or (obj.get("structure") or {}).get("section_path") or []
            titles = tuple(str(part).strip() for part in raw_path if str(part).strip())
            key = (False, titles)
        groups.setdefault(key, (titles, []))[1].append(obj)
    context_objects = objects if context_objects is None else context_objects

    def passage_row(obj: dict[str, Any]) -> str:
        from src.review.knowledge_object_state_v1 import derive_ko_state
        derived = derive_ko_state(obj, review_path=review_path, bindings=bindings or (), fragments=fragments)
        item = _review_index_item(
            obj, snapshot_id,
            reason=_individual_review_reason(obj, priority=str(obj.get("object_id")) in priority_ids),
            task=task, ko_state=derived['state'] or "",
        )
        context = _review_context_block(
            obj, context_objects, snapshot_id=snapshot_id, review_path=review_path, task=task, bindings=bindings, fragments=fragments
        )
        if context:
            item = item.removesuffix("</li>") + (
                '<details class="review-queue-context"><summary>Bekijk verbonden passages</summary>'
                + context + "</details></li>"
            )
        return item

    panels = []
    for index, (key, rows) in enumerate(groups.values()):
        path = " › ".join(key)
        title = key[-1] if key else "Brononderdeel nog te controleren"
        count_label = "kennisobject" if len(rows) == 1 else "kennisobjecten"
        panels.append(
            f'<details class="review-section"{" open" if index == 0 else ""}>'
            f'<summary>{_esc(title)} <span class="review-section-count">{len(rows)} {count_label}</span></summary>'
            f'<p class="review-source-path">{_esc(path or "Geen bronpad beschikbaar")}</p>'
            '<ol class="object-index">'
            + "".join(
                passage_row(obj)
                for obj in rows
            )
            + '</ol></details>'
        )
    return "".join(panels)


def _individual_review_reason(obj: dict[str, Any], *, priority: bool = False) -> str:
    if priority:
        return "Deze passage vraagt een eigen oordeel, omdat zij advies, een voorwaarde, een uitzondering of mogelijk risico bevat."
    uncertainty = obj.get("uncertainty") if isinstance(obj.get("uncertainty"), dict) else {}
    if uncertainty.get("has_uncertainty"):
        return "Deze passage vraagt een eigen beoordeling, omdat de betekenis of context nog niet zeker genoeg is."
    return "Deze passage kan niet veilig samen met andere passages worden bevestigd. Beoordeel haar daarom afzonderlijk."


_PROCESSING_FAMILY_LABELS = {
    "source_binding": "Bronkoppeling",
    "unit_completeness": "Zelfstandigheid van passage",
    "semantic_contract": "Semantisch contract",
    "dependency_resolution": "Ontbrekende afhankelijkheid of context",
    "processing_completeness": "Verwerking niet volledig",
    "unclassified": "Nog niet ingedeeld",
}


def _review_route_objects(
    objects: list[dict[str, Any]],
    *,
    review_path: str,
    bindings: list[dict[str, Any]] | None,
    reviewer_id: str,
    canonical_task: str,
    fragments=None,
    routes=None,
) -> list[dict[str, Any]]:
    if canonical_task == "structure" and review_path != "boom":
        from src.review.knowledge_path_v1 import is_structural_projection
        rows = [
            obj
            for obj in objects
            if review_lane(obj, review_path=review_path) == "fast"
            and is_structural_projection(obj)
            and not _review_is_final(obj)
        ]
        return sorted(rows, key=review_priority_rank)
    rows: list[dict[str, Any]] = []
    for obj in objects:
        if bindings is None:
            duty = review_duty_for(
                obj,
                review_path=review_path,
                bindings=None, fragments=fragments
            )
            if not duty:
                continue
            task = (
                "second_review"
                if duty.get("stage") == "second_review"
                else str(duty.get("lane") or "")
            )
            if task == canonical_task:
                rows.append(obj)
            continue

        route = routes.get(str(obj.get("object_id") or "")) if routes is not None else reviewer_route_for(
            obj,
            review_path=review_path,
            reviewer_id=reviewer_id,
            bindings=bindings, fragments=fragments
        )
        if not route or not route.get("actionable"):
            continue
        if str(route.get("canonical_task") or "") != canonical_task:
            continue
        rows.append(obj)
    return sorted(rows, key=review_priority_rank)


def _decision_paths_html(console: OperationsConsole, snapshot_id: str, obj: dict[str, Any], objects: list[dict[str, Any]]) -> str:
    from src.vorming.decision_graph_v1 import ordered_paths, publication_issues
    envelope = console._tree_envelope(snapshot_id)
    if "decision_graph" not in envelope:
        return ""
    result = ordered_paths(envelope["decision_graph"], objects, envelope["decision_graph_evidence"], str(obj["object_id"]))
    if result["issues"]:
        return '<section data-decision-paths><h4>Beslispad</h4><p class="banner warn">Pad nog niet vastgesteld. Controleer de beslisroutes.</p></section>'
    by_id = {row["object_id"]: row for row in objects}
    paths = []
    for index, path in enumerate(result["paths"], 1):
        steps = ''.join('<li>' + _esc((by_id[step["object_id"]].get("content") or {}).get("clean_text"))
                        + ('<p><b>Antwoord: ' + _esc(step["label"]) + '</b></p>' if step["label"] else '<p>Onvoorwaardelijke vervolgstap</p>')
                        + '<p>Vervolg: ' + _esc((by_id[step["next_object_id"]].get("content") or {}).get("clean_text")) + '</p></li>'
                        for step in path["steps"])
        paths.append(f'<article data-path-alternative><h5>Pad {index}</h5><ol>{steps}</ol></article>')
    unresolved = publication_issues(envelope, objects)
    notice = '<p class="banner warn">Deze routes zijn nog niet door alle vereiste reviewers bevestigd.</p>' if unresolved else ''
    return '<section data-decision-paths><h4>Afzonderlijke paden naar deze uitkomst</h4>' + notice + ''.join(paths) + '</section>'


def _ko_state_reasons_html(derived):
    copy = {
        'validation_superseded': 'Een opvolgende versie vervangt dit voorstel.',
        'validation_rejected': 'Dit voorstel is afgewezen.',
        'legacy_revise': 'Dit oudere correctieverzoek vraagt opnieuw beoordeling.',
        'review_stage_first': 'De inhoudelijke beoordeling staat nog open.',
        'review_stage_second': 'De onafhankelijke tweede beoordeling staat nog open.',
        'approved': 'De vereiste goedkeuringen zijn vastgelegd; dit is geen publicatie.',
        'materialisation_failed': 'De vorming van dit voorstel vraagt herstel.',
        'context_necessary_unresolved': 'Noodzakelijke betekeniscontext is nog niet geldig verbonden.',
        'admission_blocked': 'Bronbewijs of verplichte inhoud vraagt eerst herstel.',
        'no_supporting_evidence': 'Er is nog geen onderbouwing gekoppeld.',
        'provenance_unresolved': 'De herkomst kan nog niet worden bevestigd.',
        'package_complete_no_open_review': 'De onderdelen hangen samen; er staat geen reviewtaak open.',
        'release_published': 'Deze versie is gepubliceerd.',
        'release_superseded': 'Een gepubliceerde opvolger vervangt deze versie.',
        'release_withdrawn': 'Deze gepubliceerde versie is ingetrokken.',
    }
    reasons = [copy[code] for code in derived['reasons'] if code in copy]
    return '<ul class="ko-state-reasons">' + ''.join('<li>' + _esc(text) + '</li>' for text in reasons) + '</ul>' if reasons else ''


def _knowledge_review_html(obj: dict[str, Any], objects: list[dict[str, Any]], *, state_label='', include_context=True, reason_html='') -> str:
    from src.review.review_cockpit_v1 import knowledge_review_projection
    projected = knowledge_review_projection(obj, objects)
    essential = "".join(
        f'<li data-context-status="{_esc(row["status"])}"><b>{_esc({"condition": "Voorwaarde", "exception": "Uitzondering", "scope": "Toepassingsgebied", "support": "Onderbouwing"}.get(row["role"], _object_type_label(row["role"])))}</b>: '
        f'{_esc(row["text"])} '
        + ('<strong> — nog niet geldig verbonden</strong>' if row["status"] in {"unresolved", "stale"} else '')
        + '</li>' for row in projected["essential_context"])
    issues = ('<p class="banner warn" data-unresolved-meaning>Er staan nog controles open: '
              + _esc("Betekeniscontext, bronbinding of verplichte velden vragen nog controle.") + '</p>'
              if projected["unresolved_reasons"] else '')
    proposal = ('<aside class="object-expand-merge" data-context-proposal><h4>Voorgestelde wijziging — nog niet opgeslagen</h4>'
                f'<p>{_esc(projected["proposal"])}</p></aside>' if projected["proposal"] else '')
    return f'''<section class="review-card-object review-step" data-review-step="a" aria-label="Geselecteerde passage"
        data-reviewed-version="{_esc(projected['object_version'])}">
      <p class="meta">type <b>{_esc(_object_type_label(str(projected['object_type'] or '')))}</b> ·
        status <b data-ko-state>{_esc(state_label or review_row_status(obj))}</b> · versie <b>{_esc(projected['object_version'])}</b></p>
      {reason_html}<h3 data-full-knowledge-passage>{_esc(projected['text'])}</h3>
      {('<section data-essential-context><h4>Voorwaarden, uitzonderingen en scope</h4>'
        + (f'<ul>{essential}</ul>' if essential else '<p>Geen afzonderlijke betekeniscontext vastgelegd.</p>')
        + '</section>') if include_context else ''}
      {issues}{proposal}
    </section>'''


def _render_second_review_card(
    console: OperationsConsole,
    snapshot_id: str,
    obj: dict[str, Any],
    snapshot_objects: list[dict[str, Any]],
    review_path: str,
    *,
    reviewer_id: str,
    snapshot_revision: str,
    read_inputs=None,
) -> str:
    bindings = (read_inputs.bindings if read_inputs is not None else
                console.object_review_bindings(snapshot_id, objects=snapshot_objects))
    fragments = (read_inputs.fragments if read_inputs is not None else
                 console.review_source_fragments(snapshot_id))
    route = reviewer_route_for(
        obj,
        review_path=review_path,
        reviewer_id=reviewer_id,
        bindings=bindings, fragments=fragments
    )
    if not route or route.get("canonical_task") != "second_review":
        raise ConsoleError("second_review_not_available")
    if not route.get("actionable"):
        raise ConsoleError("independent_second_reviewer_required")

    semantics = confirmed_recommendation_semantics_of(obj)
    semantics_html = ""
    if semantics:
        semantics_html = (
            '<section class="review-step">'
            '<h4>Bevestigde aanbevelingssemantiek</h4>'
            f'<p>Richting: <b>{_esc(semantics.get("direction") or "")}</b> · '
            f'Sterkte: <b>{_esc(semantics.get("strength") or semantics.get("strength_status") or "")}</b></p>'
            '</section>'
        )
    relations = confirmed_knowledge_relations_of(obj)
    relations_html = ""
    if relations:
        items = "".join(
            f'<li><b>{_esc(RELATION_LABELS.get(str(row.get("relation_type") or ""), str(row.get("relation_type") or "")))}</b> '
            f'→ {_esc(row.get("target_object_id") or "")} '
            f'(versie {_esc(row.get("target_object_version") or "")})</li>'
            for row in relations
        )
        relations_html = (
            '<section class="review-step"><h4>Bevestigde relaties</h4>'
            f'<ul>{items}</ul></section>'
        )

    first_reviewers = [
        str(row.get("reviewer") or row.get("reviewer_id") or "")
        for row in bindings
        if row.get("valid")
        and row.get("decision") == "approve"
        and row.get("object_id") == obj.get("object_id")
        and row.get("object_version") == obj.get("object_version")
        and row.get("canonical_object_hash") == (obj.get("provenance") or {}).get("canonical_object_hash")
        and row.get("confirmed_object_type") == obj.get("confirmed_object_type")
    ]
    first_copy = ", ".join(dict.fromkeys(first_reviewers)) or "eerste reviewer"
    from src.review.ko_document_context_ui_v1 import read_document_context, render_document_context
    from src.review.ko_receipt_ui_v1 import knowledge_connections_html
    from src.review.knowledge_object_state_v1 import derive_ko_state
    derived = derive_ko_state(obj, review_path=review_path, bindings=bindings, fragments=fragments)
    return f"""
      <p><a class="btn-secondary" href="/review?document={_esc(snapshot_id)}&amp;task=second_review">← Terug naar kennisvoorstellen</a></p>
      <article class="object review-card-two-column second-review-card" data-object-id="{_esc(obj.get("object_id"))}">
        <div class="review-decision-layout"><div class="review-source-column">
        {render_document_context(snapshot_id, obj, snapshot_objects, task='second_review',
            source=read_document_context(console, read_inputs, obj))}
        <details><summary>Bronbewijs bij het voorstel</summary>{_source_bound_fields_html(obj)}</details>
        </div><div class="review-choices-column">
        {_knowledge_review_html(obj, snapshot_objects, state_label=derived['state'], include_context=False,
            reason_html=_ko_state_reasons_html(derived))}
        {knowledge_connections_html(obj, snapshot_objects, include_proposals=True)}
        <div class="review-cockpit-copy">
          <h3>Onafhankelijke tweede beoordeling</h3>
          <p>Versie {_esc(obj.get("object_version"))}</p>
        </div>
        {_decision_paths_html(console, snapshot_id, obj, snapshot_objects)}
        {_review_context_block(
            obj,
            snapshot_objects,
            snapshot_id=snapshot_id,
            review_path=review_path,
            task="second_review", bindings=bindings, fragments=fragments
        )}
        {semantics_html}
        {relations_html}
        <form method="post" action="/review/second-review" class="review-decision-form">
          <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
          <input type="hidden" name="object_id" value="{_esc(obj.get("object_id") or "")}">
          <input type="hidden" name="interaction_id" value="{_esc(review_interaction_v1.new_review_interaction_id())}">
          {_snapshot_revision_input(snapshot_revision)}
          <section class="review-step">
            <h4>Tweede beoordeling</h4>
            <button class="btn-primary" type="submit" name="action" value="approve">Tweede beoordeling goedkeuren</button>
            <label for="second-review-comment-{_esc(obj.get("object_id") or "")}">Correctie nodig</label>
            <textarea id="second-review-comment-{_esc(obj.get("object_id") or "")}" name="comment"></textarea>
            <button class="btn-secondary" type="submit" name="action" value="revise">Correctie nodig</button>
          </section>
        </form>
        </div></div>
      </article>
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


def _render_review_index(
    snapshot_id: str,
    snapshot_objects: list[dict[str, Any]],
    review_path: str,
    snapshot_revision: str = "",
    task: str = "",
    bindings: list[dict[str, Any]] | None = None,
    reviewer_id: str = "",
    fragments=None,
    page: int = 1,
    console: OperationsConsole | None = None,
    batch_selection=None,
    expected_source_list: str = "",
    pending_object_ids: frozenset[str] = frozenset(),
) -> str:
    task = normalize_review_task(task)
    bindings = list(bindings) if bindings is not None else None
    if task in {"inventory", "disposition", "waiting", "repair"}:
        return _review_inventory(snapshot_id, snapshot_objects, review_path=review_path,
                                 bindings=bindings, reviewer_id=reviewer_id, task=task,
                                 snapshot_revision=snapshot_revision, fragments=fragments, page=page,
                                 expected_source_list=expected_source_list, pending_object_ids=pending_object_ids)
    if task in {"", "contextual", "batch", "second_review"}:
        eligible = [obj for obj in snapshot_objects if obj['object_id'] not in pending_object_ids]
        # This existing renderer owns all presentations of the one content task.
        routes = None
        if bindings is not None:
            routes = {str(row['object_id']): reviewer_route_for(row, review_path=review_path,
                reviewer_id=reviewer_id, bindings=bindings, fragments=fragments)
                for row in eligible}
        normal_content_html = ""
        if isinstance(console, ProportionateReviewConsole):
            normal_content_html = render_normal_risk_batch_panel(console, snapshot_id,
                snapshot=(_review_route_objects(eligible, review_path=review_path,
                    bindings=bindings, reviewer_id=reviewer_id, canonical_task="batch",
                    fragments=fragments, routes=routes), snapshot_revision),
                selected_ids=batch_selection or (), include_individual=False,
                source_inputs=(bindings, fragments), page=page)
        from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
        panels = []
        for lane in ("contextual", "second_review"):
            title, guidance = REVIEW_TASK_COPY[lane]
            if lane == "second_review":
                title, guidance = "Onafhankelijke tweede beoordeling", ""
            queue = _review_route_objects(eligible, review_path=review_path,
                bindings=bindings, reviewer_id=reviewer_id, canonical_task=lane, fragments=fragments, routes=routes)
            visible, navigation = _review_queue_page(queue, snapshot_id, lane, page, label='kennisobjecten')
            if queue:
                panels.append('<section class="review-lane-' + ('slow' if lane == 'contextual' else 'second') + '"><h3>' + title + '</h3>'
                    + (f'<p>{guidance}</p>' if guidance else '') + navigation +
                    _review_section_groups(visible, snapshot_id, task=lane,
                        priority_ids={str(obj['object_id']) for obj in visible} if lane == 'contextual' else set(),
                        context_objects=snapshot_objects, review_path=review_path,
                        bindings=bindings, fragments=fragments) + '</section>')
        if normal_content_html:
            panels.append(normal_content_html)
        content = ''.join(panels) or '<p class="review-task-empty">Geen inhoudelijke beoordeling voor jou beschikbaar. Je eigen werk is klaar of wacht op een andere reviewer.</p>'
        return (_review_task_header(snapshot_id, "Kennisvoorstellen beoordelen", "") +
            '<section data-content-review-workplace>' + content +
            f'<p><a href="/review?document={_esc(snapshot_id)}&amp;task=inventory">Bekijk jouw open kennisobjecten</a></p></section>')
    if task == "structure" and review_path == "boom":
        eligible = [obj for obj in snapshot_objects if obj['object_id'] not in pending_object_ids]
        paths = _review_route_objects(eligible, review_path=review_path, bindings=bindings,
            reviewer_id=reviewer_id, canonical_task="structure", fragments=fragments)
        header = _review_task_header(snapshot_id, f"Paden controleren ({len(paths)})",
            "Paden helpen bij het plaatsen van onderdelen. Zij veranderen de inhoud niet.")
        return f'''
          {header}
          <section class="review-lane-fast">
            <form method="post" action="/review/headings/batch-confirm">
              <input type="hidden" name="snapshot_id" value="{_esc(snapshot_id)}">
              <input type="hidden" name="interaction_id" value="{_esc(review_interaction_v1.new_review_interaction_id())}">
              {_snapshot_revision_input(snapshot_revision)}
              <div class="review-batch-tools">
                <span>Selecteer alleen paden die je hebt gecontroleerd.</span>
                <button class="btn-secondary" type="button" data-select-review-batch>Selecteer alles</button>
                <button class="btn-secondary" type="button" data-clear-review-batch>Selectie wissen</button>
              </div>
              <ol class="object-index review-heading-list">{"".join(_review_index_item(obj, snapshot_id, checkbox=True, task="structure") for obj in paths)}</ol>
              <button class="btn-primary" type="submit">Bevestig geselecteerde paden als structuur</button>
            </form>
          </section>
        '''
    return ""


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
    from src.review.knowledge_path_v1 import is_structural_projection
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
    from src.review.ko_document_context_ui_v1 import read_document_context, render_document_context
    from src.review.ko_receipt_ui_v1 import knowledge_connections_html
    from src.review.knowledge_object_state_v1 import derive_ko_state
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
                      {suitability_choices_html(str(draft.get("suitability", ""))).replace('Is deze passage op zichzelf bruikbaar?', 'Is dit toepasbaar?')}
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


def _source_context_card(console: OperationsConsole, snapshot_id: str, obj: dict[str, Any],
                         panel: str, *, context_target: str, context_mode: str, task: str,
                         read_inputs=None) -> str:
    """Keep fragment handling separate from approval of independent knowledge."""
    if "data-source-repair" in panel:
        return panel
    from src.vorming.source_accountability_v1 import is_source_record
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


def _review_document_source_inputs(console, snapshot_id, objects, read_inputs):
    """Share captured bindings and full source across status and document tasks."""
    if read_inputs is not None:
        return read_inputs.bindings, read_inputs.fragments
    fragments = console.review_source_fragments(snapshot_id)
    if fragments is not None:
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(fragments).fragments
    return _review_bindings(console, snapshot_id, objects=objects), fragments


def _review_detail_projection(console, account, snapshot_id, obj, objects, review_path, read_inputs):
    """Project source context and actor route from the same captured read inputs."""
    from src.vorming.source_containers_v1 import source_accountability
    if read_inputs is not None:
        bindings, fragments = read_inputs.bindings, read_inputs.fragments
    else:
        bindings = _review_bindings(console, snapshot_id, objects=objects)
        fragments = console.review_source_fragments(snapshot_id)
    projection = source_accountability(objects, review_path=review_path,
                                      bindings=bindings, fragments=fragments)
    route = (reviewer_route_for(obj, review_path=review_path,
        reviewer_id=str(account.get('account_id') or ''), bindings=bindings, fragments=fragments)
        if bindings is not None else None)
    return projection, route


@source_reconstruction_scope(reuse_existing=True)
@diagnostic_phase("review_render")
def _render_review_room(
    console: OperationsConsole,
    account: dict[str, Any],
    document: str = "",
    object: str = "",
    *,
    task: str = "",
    context_target: str = "",
    context_mode: str = "",
    context_draft: dict[str, Any] | None = None,
    context_error: str = "",
    context_saved: bool = False,
    draft: dict[str, Any] | None = None,
    conflict: bool = False,
    batch_selection: list[str] | None = None,
    batch_completed: int = 0,
    snapshot: tuple[list[dict[str, Any]], str] | None = None,
    read_inputs=None,
    queue_page: int = 1,
    review_revision: str = "",
    overview_url: str = "",
    expected_source_list: str = "",
) -> str:
    reviewer_id = str(account.get("account_id") or "")
    chosen = document.strip()
    chosen_object_id = object.strip()
    chosen_task = normalize_review_task(task)
    draft = _sanitize_review_draft(draft)
    conflict_html = _review_conflict_html(conflict)
    if conflict and batch_completed:
        conflict_html = (
            f'<div class="banner warn" data-partial-batch-conflict>'
            f'{batch_completed} geselecteerde passage'
            f'{" is" if batch_completed == 1 else "s zijn"} al opgeslagen. '
            'Het document is tussentijds gewijzigd; controleer de resterende selectie en probeer die opnieuw.'
            '</div>'
        )
    snapshot_revision = ""
    envelopes = [read_inputs.envelope] if read_inputs is not None else console.list_document_cards()
    chosen_row = next((row for row in envelopes if row["snapshot_id"] == chosen), None)
    cards = []
    if not chosen:
        for row in envelopes:
            cards.append(
                f"""
                    <article class="doc-card review-document-card">
                      {_document_card_heading({**row, "status": row["state"]})}
                      <p class="lead">Beoordeel passages stap voor stap, met de oorspronkelijke bron als uitgangspunt.</p>
                      <p><a class="btn-primary" href="/review?document={_esc(row["snapshot_id"])}">Beoordeel</a></p>
                    </article>
                    """
            )
    objects_html = ""
    evidence_link = ""
    if chosen_row:
        objects_html = (
            f'<div class="doc-card review-document-card">'
            '<div class="review-document-card-top"><span class="review-document-kicker">Document in review</span>'
            '<a class="btn-secondary" href="/review">Ander document kiezen</a></div>'
            f'{_document_card_heading({**chosen_row, "status": chosen_row["state"]})}'
            "</div>"
        )
        snapshot_objects, snapshot_revision = (
            (read_inputs.objects, read_inputs.revision) if read_inputs is not None else
            snapshot if snapshot is not None else console.snapshot_objects_and_revision(chosen))
        review_path = review_path_for_klasse(chosen_row["class"])
        fragments = None
        bindings = None
        if not chosen_object_id:
            bindings, fragments = _review_document_source_inputs(console, chosen, snapshot_objects, read_inputs)
        formation_notice = _review_formation_notice(
            console, chosen, read_inputs, review_path=review_path, document_source=fragments,
        )
        objects_html += formation_notice
        if not formation_notice or review_path == "boom":
            evidence_link = _document_evidence_link(account, chosen_row)
        if not chosen_object_id:
            if read_inputs is not None:
                pending_object_ids = read_inputs.pending_object_ids
            else:
                pending_reader = getattr(getattr(console, 'workflow_document_store', None),
                                         'pending_annotation_review_objects', None)
                pending_object_ids = pending_reader([chosen])[chosen] if pending_reader else frozenset()
            objects_html += _render_review_index(
                chosen,
                snapshot_objects,
                review_path,
                snapshot_revision,
                task=chosen_task,
                expected_source_list=expected_source_list,
                bindings=bindings,
                reviewer_id=reviewer_id, fragments=fragments,
                page=queue_page, console=console, batch_selection=batch_selection,
                pending_object_ids=pending_object_ids,
            )
        else:
            obj = next((row for row in snapshot_objects if row["object_id"] == chosen_object_id), None)
            if obj is None:
                raise ConsoleError("unknown_object")
            from src.review.knowledge_object_state_v1 import is_knowledge_object
            if is_knowledge_object(obj, review_path):
                from src.review.ko_review_page_v1 import render_review_page
                from src.review.review_passage_read_v1 import ReviewPassageInputs
                focused_inputs = read_inputs
                if focused_inputs is None:
                    local_bindings = _review_bindings(console, chosen, objects=snapshot_objects) or []
                    local_fragments = console.review_source_fragments(chosen)
                    try:
                        console.open_source_passage(snapshot_id=chosen, object_id=chosen_object_id)
                        source_available = True
                    except ConsoleError:
                        source_available = False
                    focused_inputs = ReviewPassageInputs(chosen_row, snapshot_objects, local_bindings,
                        snapshot_revision, local_fragments, source_available)
                return render_review_page(console, account, focused_inputs, obj,
                    task=chosen_task, draft=draft, conflict=conflict,
                    origin_revision=review_revision, overview_url=overview_url, queue_page=queue_page)
            objects_html += '<h2>Kennisvoorstellen beoordelen</h2>'
            if review_revision and review_revision != snapshot_revision:
                objects_html += '<p class="banner warn" data-review-return-changed>De revisie is gewijzigd sinds je naar Vorming ging. Controleer het huidige voorstel en beoordeel deze versie opnieuw.</p>'
            detail_projection, route = _review_detail_projection(
                console, account, chosen, obj, snapshot_objects, review_path, read_inputs)
            context_html = ""
            if ('reviewer' in (account.get('roles') or [])
                    and reviewer_id in chosen_row.get('named_reviewers', [])
                    and not console.snapshot_is_published(chosen)):
                context_html = _source_context_panel(obj, snapshot_objects, chosen, projection=detail_projection)
            conflict_html = _review_conflict_html(conflict, current=obj, draft=draft)
            source_card = _source_context_card(console, chosen, obj, context_html,
                context_target=context_target, context_mode=context_mode, task=chosen_task,
                read_inputs=read_inputs)
            if source_card:
                objects_html += conflict_html + source_card
                if conflict:
                    for field, label in (("comment", "Niet opgeslagen toelichting"),
                                         ("proposed_correction", "Niet opgeslagen correctie")):
                        if draft.get(field):
                            objects_html += (f'<aside data-unsaved-review-draft><h3>{label}</h3>'
                                             f'<p>{_esc(draft[field])}</p></aside>')
            elif route and route.get("canonical_task") == "second_review":
                if route.get("actionable"):
                    objects_html += _render_second_review_card(
                        console,
                        chosen,
                        obj,
                        snapshot_objects,
                        review_path,
                        reviewer_id=reviewer_id,
                        snapshot_revision=snapshot_revision,
                        read_inputs=read_inputs,
                    )
                else:
                    objects_html += f"""
                      <p><a class="btn-secondary" href="/review?document={_esc(chosen)}">← Terug naar kennisvoorstellen</a></p>
                      <div class="banner warn">Deze tweede beoordeling moet door een andere onafhankelijke reviewer worden uitgevoerd.</div>
                    """
            elif chosen_task == "second_review":
                objects_html += _render_second_review_card(
                    console,
                    chosen,
                    obj,
                    snapshot_objects,
                    review_path,
                    reviewer_id=reviewer_id,
                    snapshot_revision=snapshot_revision,
                    read_inputs=read_inputs,
                )
            else:
                objects_html += _render_review_card(
                    console,
                    chosen,
                    obj,
                    snapshot_objects,
                    review_path,
                    draft,
                    conflict_html,
                    snapshot_revision,
                    chosen_task,
                    context_html=context_html,
                    read_inputs=read_inputs,
                )

    empty = '<p class="muted">Nog geen documenten om te reviewen.</p>' if not envelopes else ""
    return _page(
        f"""
            {_nav(account, "review")}
            <section class="room review-room">
              <h1>Review</h1>
              {_task_links("review")}
              {conflict_html if not chosen_object_id else ""}
              {"".join(cards) if not chosen else ""}
              {objects_html or empty}
              {evidence_link}
            </section>
            """
    )


def _refusal_records(state, snapshot_id, issues=None):
    """Refusal store records for the evidence export.

    Corrupt records and an unreadable store MOETEN be reported (issues list + one
    `publication_refusal_export_issue` warning each); they are NOOIT silently dropped.
    An unreadable store returns None (manifest: unreadable).
    """
    import json as _json
    import logging as _logging
    issues = [] if issues is None else issues
    logger = _logging.getLogger('metis.evidence_export')

    def report(code):
        issues.append(code)
        logger.warning(_json.dumps({'event': 'publication_refusal_export_issue', 'snapshot_id': str(snapshot_id),
                                    'issue': code}, sort_keys=True))
    from src.publication import publication_refusal_store_v1 as refusal_store
    try:
        pg = refusal_store.postgres_store(state)
        if pg is None:
            raise refusal_store.RefusalStoreUnavailable('refusal_postgres_store_required')
        return pg.records_for(snapshot_id)  # PostgreSQL table, bounded per document
    except Exception as error:  # reported with the type only (no message: it can carry secrets)
        report(f'store_unreadable:{type(error).__name__}')
        return None


def create_console_app(
    console: OperationsConsole,
    *,
    trusted_origin: str | None = None,
    api_access_store: Any | None = None,
) -> FastAPI:
    state = console
    install_ingest_limits(state)
    from src.console_entra_v1 import install_entra
    entra = install_entra(state, trusted_origin)
    access_store = api_access_store
    access_store_error = ""
    selected_access_mode = str(os.getenv("METIS_API_ACCESS_STORE", "legacy") or "legacy").strip().lower()
    if access_store is None and selected_access_mode == "postgres":
        try:
            access_store = PostgresApiAccessStore()
            access_store.verify_schema()
        except ApiAccessStoreError as exc:
            access_store_error = str(exc)
    app = FastAPI(
        title="V&VN Data Services Internal Operations Console",
        version=SERVICE_VERSION,
        description="Internal researcher/reviewer console. Not the Product API. Chat is not a room.",
    )
    if BRAND_DIR.is_dir():
        app.mount("/brand", StaticFiles(directory=str(BRAND_DIR)), name="brand")

    expected_origin = ""
    if trusted_origin is not None:
        parsed = urlsplit(str(trusted_origin).strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("console_trusted_origin_invalid")
        expected_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"

    @app.middleware("http")
    async def require_same_origin(request: Request, call_next):
        if expected_origin and request.url.path != "/mcp" and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            supplied = str(request.headers.get("origin") or "").strip().lower().rstrip("/")
            if supplied != expected_origin:
                return HTMLResponse(
                    "Cross-origin request blocked.",
                    status_code=403,
                )
        return await call_next(request)

    if entra is not None:
        from src.console_entra_routes_v1 import install_entra_routes
        install_entra_routes(app, state, entra, render_page=_page)

    login_limiter = SlidingWindowRateLimiter()
    login_attempts_per_minute = 10

    def _current(request: Request) -> dict[str, Any] | None:
        scoped = getattr(request.state, 'view_check_account', None)
        if scoped is not None:
            return scoped
        token = request.cookies.get(COOKIE)
        try:
            return state.session_account(token)
        except ConsoleError as exc:
            if exc.code == "workflow_identity_unavailable":
                raise
            return None

    def _require(request: Request) -> dict[str, Any]:
        account = _current(request)
        if not account:
            raise ConsoleError("not_authenticated")
        return account

    @app.middleware("http")
    async def source_read_calculation(request: Request, call_next):
        if request.method == "GET":
            with source_reconstruction_scope(reuse_existing=True):
                return await call_next(request)
        return await call_next(request)

    from src.vorming.source_selection_ui_v1 import install as install_source_selection, require_decision_tree
    source_dispatcher = install_source_selection(app, state, _require, _page, _nav, _esc)
    # The controlled stop stays until the old AI start and worker paths are retired (#1017).
    from src.vorming.prose_transition_api_v1 import install as install_prose_transition
    install_prose_transition(app, state, _require)
    from src.vorming.human_annotation_ui_v1 import install as install_annotations
    install_annotations(app, state, _require, _page, _nav, _esc, dispatcher=source_dispatcher)
    from src.documents.test_document_deletion_ui_v1 import install as install_test_document_deletion
    install_test_document_deletion(app, state, _require, _page, _nav, _esc)

    from src.settings.metis_mcp_v1 import install_mcp
    install_mcp(app, state, entra, expected_origin, require_account=_require, render_page=_page, nav=_nav)
    from src.telemetry.routes import install_telemetry_routes
    install_telemetry_routes(app, require_account=_require)
    from src.settings.insight_v1 import install_insight_routes
    install_insight_routes(app, state, require_account=_require, render_page=_page, nav=_nav)
    from src.settings.view_check import install as install_view_checks
    install_view_checks(app, state, _require, _page, _nav)
    from src.care_companion_v1 import install as install_care_companion
    install_care_companion(app, state, _require)

    @app.exception_handler(ConsoleError)
    async def console_errors(_request: Request, exc: ConsoleError) -> HTMLResponse:
        # Only the body read is async; the session lookup and page rendering
        # are synchronous and must not hold the single worker's event loop.
        submitted_revision = None
        if (exc.code == SNAPSHOT_OBJECT_WRITE_CONFLICT and _request.url.path in {
                '/review/source-exclusions', '/review/source-group', '/review/source-group/reset'}):
            form = await _request.form()
            submitted_revision = str(form.get('snapshot_revision') or '')
        return await run_in_threadpool(_console_error_page, _request, exc, submitted_revision)

    def _console_error_page(_request: Request, exc: ConsoleError, submitted_revision: str | None) -> HTMLResponse:
        from src.console_entra_routes_v1 import identity_unavailable_response
        from src.request_diagnostics_v1 import current_request_id
        if exc.code == "workflow_document_unavailable":
            from src.request_diagnostics_v1 import note_handled_exception
            note_handled_exception(exc)
        else:
            note_handled_error(exc.code)
        if exc.code == "workflow_identity_unavailable":
            return identity_unavailable_response(_page)
        try:
            account = _current(_request)
        except ConsoleError:
            return identity_unavailable_response(_page)
        status = 401 if exc.code in {"not_authenticated", "invalid_credentials"} else 403 if "role_required" in exc.code or exc.code in {"entra_access_denied", "entra_local_auth_disabled"} else 400
        if submitted_revision is not None:
            from src.review.review_passage_read_v1 import PREFIX
            if submitted_revision.startswith(PREFIX):
                status = 409
        message = disposition_conflict_message(exc) or ERROR_COPY.get(exc.code, "Metis kon deze actie niet afronden. Controleer de huidige status voordat je opnieuw probeert. Blijft dit gebeuren? Meld het bij de beheerder.")
        filename_error = exc.code == "invalid_store_path" and _request.url.path == "/ingest"
        hint = f'<p class="field-help">{_esc(FILENAME_HINT)}</p>' if filename_error else ""
        processing_details = ""
        if account and exc.code.startswith("pre_review_llm_"):
            diagnostic = getattr(exc, "pre_review_diagnostics", {})
            reason = str(diagnostic.get("reason_code") or "")
            reference = str(diagnostic.get("reference") or "")
            if re.fullmatch(r"(?:semantic|recommendation|source_bound)_[a-z_]{1,100}", reason):
                processing_details += f'<p>Validatiereden: <code>{_esc(reason)}</code></p>'
            if re.fullmatch(r"[a-f0-9]{32}", reference):
                processing_details += f'<p>Verwerkingsreferentie: <code>{reference}</code></p>'
        back = (
            '<p><a href="/ingest">Terug naar Inleveren</a></p>'
            if _request.url.path == "/ingest" and account
            else '<p><a href="/">Naar mijn startpagina</a></p>' if account
            else '<p><a href="/login">Naar aanmelden</a></p>'
        )
        if account and _request.url.path == "/review/participants":
            document = _request.query_params.get("document") or getattr(_request.state, "review_participation_document", "")
            back = '<p><a href="/review?work=all">Terug naar reviewoverzicht</a></p>'
            if document:
                back += f'<p><a href="/review/participants?{_esc(urlencode({"document": document}))}">Terug naar deelnemersbeheer</a></p>'
        technical_details = (
            f'<details><summary>Technische informatie voor de beheerder</summary><code>{_esc(exc.code)}</code>{processing_details}</details>'
            if _request.url.path.startswith("/inzicht") else ""
        )
        if not technical_details and (exc.code.startswith(("pre_review_", "processing_"))):
            message = "De verwerking is niet beschikbaar. Deze taak kan nu niet worden uitgevoerd."
        body = _page(
            f"""
            {_nav(account)}
            <section class="room">
              <h1>Actie niet uitgevoerd</h1>
              <div class="banner err" data-error-code="{_esc(exc.code)}" data-request-id="{_esc(current_request_id() or "")}">{_esc(message)}</div>
              {hint}
              {technical_details}
              {back}
            </section>
            """
        )
        return HTMLResponse(body, status_code=status)

    def _home_dashboard(account):
        from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError
        from src.publication.publish_readiness_ui_v1 import dashboard_publication_actions
        from src.review.review_workboard_v1 import dashboard_review
        from src.vorming.human_annotation_recovery_v1 import dashboard_actions as build_recovery_actions
        from src.vorming.source_selection_v1 import dashboard_formation_actions

        roles = set(account["roles"])
        review_visible = "reviewer" in roles
        review_count = None
        review_actions = []
        formation_actions = []
        publication_actions = []
        published_count = None
        unavailable_workplaces = set()
        # A failing read (also a PostgreSQL store failure) only marks that part
        # unknown; the rest of Mijn werk stays visible.
        from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
        if review_visible:
            try:
                review_count, review_actions = dashboard_review(state, account)
            except (ConsoleError, WorkflowDocumentStoreError) as exc:
                note_handled_error(getattr(exc, "code", None) or str(exc))
            if review_count is None:
                unavailable_workplaces.add("review")
        if roles & {"researcher", "reviewer"}:
            try:
                formation_actions = dashboard_formation_actions(state, account)
            except (ConsoleError, WorkflowDocumentStoreError) as exc:
                note_handled_error(getattr(exc, "code", None) or str(exc))
                unavailable_workplaces.add("formation")
        try:
            formation_actions.extend(build_recovery_actions(state, account["account_id"]))
        except (ConsoleError, WorkflowDocumentStoreError) as exc:
            note_handled_error(getattr(exc, "code", None) or str(exc))
            unavailable_workplaces.add("formation")
        try:
            documents = state.list_document_cards()
        except ConsoleError as exc:
            if exc.code != "workflow_document_unavailable":
                raise
            note_handled_error(exc.code)
            documents = None
        try:
            published_count = sum(row["object_count"] for row in state.canonical_publication_store.active_publication_catalog())
        except CanonicalPublicationStoreError as exc:
            note_handled_error(str(exc))
        if "publisher" in roles:
            if documents is None:
                unavailable_workplaces.add("publication")
            else:
                try:
                    publication_actions, unavailable = dashboard_publication_actions(state, account, documents)
                    if unavailable:
                        unavailable_workplaces.add("publication")
                except (ConsoleError, WorkflowDocumentStoreError) as exc:
                    note_handled_error(getattr(exc, "code", None) or str(exc))
                    unavailable_workplaces.add("publication")
        return {
            "documents": None if documents is None else len({row["logical_document_id"] for row in documents}),
            "review": review_count,
            "review_visible": review_visible,
            "published": published_count,
            "actions_html": _home_actions(
                formation_actions, review_actions, publication_actions, unavailable=unavailable_workplaces
            ),
        }

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home(request: Request):
        account = _current(request)
        if not account:
            return login_form()
        if entra is not None and getattr(request.state, "view_check_account", None) is None:
            try:
                entra.renew_session(request.cookies.get(COOKIE))
            except ConsoleError as exc:
                if exc.code != "not_authenticated":
                    raise
                return login_form()
        dashboard = _home_dashboard(account)
        body = _page(
            _nav(account, "home") + f"""
            <section class="room my-work" aria-labelledby="my-work-title">
              <div class="my-work-heading">
                <h1 id="my-work-title" tabindex="-1">Mijn werk</h1>
                <div class="my-work-freshness" data-my-work-freshness hidden>
                  <span role="status">Niet bijgewerkt sinds <time></time></span>
                  <form action="/" method="get" data-my-work-retry="dashboard">
                    <button class="btn-secondary" type="submit">Opnieuw proberen</button>
                  </form>
                </div>
              </div>
              <nav class="my-work-metrics" aria-label="Overzichten">
                {_home_metric("Documenten", "/tree", "documents", dashboard["documents"])}
                {_home_metric("Kennisobjecten in review", "/review", "review", dashboard["review"],
                              hidden=not dashboard["review_visible"])}
                {_home_metric("Gepubliceerde kennisobjecten", "/publicaties", "published", dashboard["published"])}
              </nav>
              <section class="my-work-tasks" aria-labelledby="my-work-attention">
                <h2 id="my-work-attention">Vraagt jouw aandacht</h2>
                <div data-my-work-actions>{dashboard["actions_html"]}</div>
                <p class="my-work-empty">Er zijn geen taken die jouw aandacht vragen.</p>
                <p data-my-work-signed-out hidden>Je sessie is verlopen.
                  <a href="/login">Meld opnieuw aan</a>.
                </p>
              </section>
            </section>
            """ + _MY_WORK_REFRESH,
            title="Mijn werk — V&amp;VN Data Services",
            stylesheets=("my-work.css",),
        )
        return HTMLResponse(body, headers={"Cache-Control": "no-store"})

    @app.get("/mijn-werk/status", include_in_schema=False)
    def home_status(request: Request) -> JSONResponse:
        headers = {"Cache-Control": "no-store"}
        try:
            account = _current(request)
        except ConsoleError as exc:
            if exc.code != "workflow_identity_unavailable":
                raise
            note_handled_error(exc.code)
            return JSONResponse({"documents": None}, status_code=503, headers=headers)
        if not account:
            return JSONResponse({"error": "not_authenticated"}, status_code=401, headers=headers)
        dashboard = _home_dashboard(account)
        return JSONResponse(dashboard, status_code=503 if dashboard["documents"] is None else 200, headers=headers)

    @app.get("/publicaties", response_class=HTMLResponse, include_in_schema=False)
    def active_publications(request: Request) -> HTMLResponse:
        from src.publication.publish_readiness_ui_v1 import active_publications_page

        return active_publications_page(state, _require(request))

    @app.get("/help/{topic}", response_class=HTMLResponse)
    def task_instructions(request: Request, topic: str) -> str:
        from src.review.review_task_copy_v1 import REVIEW_TASK_COPY
        account = _require(request)
        individual_title, individual_help = REVIEW_TASK_COPY["contextual"]
        batch_title, batch_help = REVIEW_TASK_COPY["batch"]
        topics = {
            "ingest": ("Document inleveren", "/ingest", """
              <h2>Documentgegevens</h2><p>Lever HTML, PDF of een vastgelegde beslisboom aan.
              Gebruik het versienummer van het brondocument en de publicatiedatum uit het colofon.
              Kies bij een opvolgende bronversie het bestaande document.</p>
              <h2>Beoordelaars</h2><p>De verantwoordelijke beoordelaar kan de uploader zijn als die bevoegd is.
              De gekozen reviewvorm bepaalt de aanvullende deelname; bestaande onafhankelijke
              controles blijven gelden. Bij bestaande reviewregels mag de uploader niet de enige reviewer zijn.</p>
              <h2>Verwerking</h2><p>Bij een richtlijn bevestig je de inhoudsopgave en annoteer je de bron. Rond Documentcontrole af en kies ‘Afronden en bouwen’.
              Bij een beslisboom start of hervat je de verwerking op de documentkaart in Vorming. De diagnose staat in Inzicht.</p>"""),
            "review": ("Beoordelen", "/review", f"""
              <h2>{individual_title}</h2><p>{individual_help}</p>
              <h2>{batch_title}</h2><p>{batch_help}</p>
              <h2>Bron en betekenis</h2><p>Controleer de passage met de oorspronkelijke bron en de relevante context.
              Metis doet een voorstel; jij bepaalt wat met de passage gebeurt.
              Een zelfstandige passage is begrijpelijk zonder de rest van het document.
              Een definitie legt een begrip uit; een toelichting beschrijft of verklaart iets;
              een advies zegt wat iemand zou moeten doen. De kop van een richtlijn is al bevestigd in de inhoudsopgave. Controleer het type van het kennisobject.</p>
              <h2>Richting en sterkte</h2><p>Neem de sterkte over uit de oorspronkelijke richtlijn.
              Kies Sterk of Zwak alleen als de bron dit expliciet vermeldt.
              ‘De werkgroep adviseert’ is geen sterkteaanduiding. Een klinische voorwaarde maakt een advies
              niet automatisch zwak. Kies Niet vermeld in de bron wanneer geen sterkte wordt genoemd.</p>
              <h2>Beslisboom</h2><p>Een pad beschrijft de route of resultaatbundel. Een pad is zelf geen advies. Een knoop is een vraag, beslispunt of scorelijstitem;
              een uitkomst is het afsluitende advies. Een route bestaat uit opeenvolgende stappen: een verbinding legt één stap van een onderdeel naar het volgende vast. Controleer de voorwaarden en verbindingen met de bron.</p>
              <h2>Voortgang en selecties</h2><p>Afwijzen, context, onderbouwing en gemotiveerd niet opnemen
              tellen als afhandeling. Passageaantallen en aantallen handelingen kunnen overlappen.
              Controleer iedere passage voordat je een selectie bevestigt; dezelfde kop of hetzelfde type
              betekent niet dat passages hetzelfde zeggen. Geen beschikbaar werk betekent niet dat publicatie mogelijk is.</p>
              <h2>Voorstellen uit verwerking</h2><p>PDF-fragmenten kunnen standaard het type Knoop hebben gekregen bij het inlezen. Dit is geen inhoudelijke classificatie. Opsommingen kunnen automatisch gegroepeerd zijn als resultaatbundel, met afzonderlijk afgesplitste uitkomsten. Bepaal het juiste type aan de hand van de bron.</p>
              <h2>Broncontrole</h2><p>Bronbinding bewijst niet dat alle noodzakelijke context is herkend. Controleer ook de oorspronkelijke bron.</p>
              <h2>Reviewdeelname</h2><p>Archiveren bewaart historie. Een verplichte plek blijft open tot vervanging. De vervanger beoordeelt zelf; geldig werk van anderen blijft behouden. Vervang de primaire reviewer in één handeling.</p>
              <h2>Correctie en bronrol</h2><p>Een correctie maakt een nieuw voorstel voor beoordeling.
              Open voor een correctie ‘Aanpassen in de kaart’, wijzig de annotatie en bouw de gewijzigde versie via Documentcontrole.
              Alleen de geselecteerde passage wordt met het beoordelingsformulier beoordeeld. Metis doet relationele voorstellen; bevestig alleen relaties die volgens de bron bij deze passage horen. Een voorwaarde verandert de sterkte van een aanbeveling niet.
              Koppel een bronlabel of context alleen aan passages waarvoor het aantoonbaar geldt.
              Controleer daarbij ook tabellen en kolommen. Nabijheid alleen is onvoldoende.</p>"""),
            "publish": ("Publiceren", "/publish", """
              <h2>Publicatiebesluit</h2><p>De review, bronafhandeling en publicatiecontroles moeten gereed zijn.
              Metis controleert deze voorwaarden opnieuw bij het besluit. Afgeronde review betekent
              niet automatisch dat het document gepubliceerd kan worden.</p>
              <h2>Beschikbaarheid</h2><p>Een historische publicatie kan vervangen, ingetrokken of niet actief zijn.
              Na intrekking wordt een oudere versie niet automatisch opnieuw actief.</p>"""),
            "documents": ("Documenten", "/tree", """
              <h2>Documentbeheer</h2><p>Zoek een document en open de beschikbare taak.
              Gepubliceerde versies blijven ongewijzigd. Een wijziging van documenttype kan een nieuwe
              beoordeling of verwerking vereisen. Open de annotatiewerkplek voor een richtlijn. Een beslisboom start of hervat je in Vorming. Bewijs en downloads staan bij de documentversie.</p>"""),
        }
        if topic not in topics:
            raise ConsoleError("unknown_document")
        title, back, content = topics[topic]
        return _page(f'{_nav(account, "settings")}<section class="room">'
                     f'<h1>Uitleg: {_esc(title)}</h1>{content}'
                     f'<p><a href="{back}">Terug naar {_esc(title)}</a></p></section>',
                     title=f'Uitleg: {_esc(title)} — Metis')

    @app.get("/settings", response_class=HTMLResponse)
    def settings_home(request: Request) -> str:
        account = _require(request)
        cards = """
          <h2>Inzicht</h2>
          <p class="field-help">Eén plek met vier tabbladen: wat er gebeurt, waar werk blijft liggen en wat de volgende stap is.</p>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/inzicht?tab=systeem" style="text-decoration:none;"><p class="doc-title">Systeem</p><p>Verzoeken, fouten, fasen en deploys, tot op de milliseconde.</p></a>
            <a class="doc-card" href="/inzicht?tab=kwaliteit" style="text-decoration:none;"><p class="doc-title">Kwaliteit &amp; werkproces</p><p>Bruikbaarheid van voorstellen, herstelwerk en open werk.</p></a>
            <a class="doc-card" href="/inzicht?tab=documenten" style="text-decoration:none;"><p class="doc-title">Documenten</p><p>Verwerking, blokkades en systeemfouten per document.</p></a>
            <a class="doc-card" href="/inzicht?tab=controles" style="text-decoration:none;"><p class="doc-title">Controles</p><p>Bekijk signalen uit de review.</p></a>
          </div>
          <div style="height:18px" aria-hidden="true"></div>
          <h2>Beheer</h2>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/accounts" style="text-decoration:none;">
              <p class="doc-title">Accounts</p>
              <p>Beheer interne gebruikers en rollen.</p>
            </a>
            <a class="doc-card" href="/settings/llm" style="text-decoration:none;"><p class="doc-title">Modelconfiguratie</p><p>Bekijk de ingestelde provider en het model.</p></a>
            <a class="doc-card" href="/settings/api-access" style="text-decoration:none;"><p class="doc-title">API-toegang</p><p>Beheer koppelingen en toegangsgegevens.</p></a>
            <a class="doc-card" href="/settings/chatgpt" style="text-decoration:none;"><p class="doc-title">ChatGPT-koppeling</p><p>Verbindingsstatus en toegang tot alleen-lezen onderzoek vanuit ChatGPT.</p></a>
          </div>
          <div style="height:18px" aria-hidden="true"></div>
          <h2>Uitleg</h2>
          <div class="doc-list settings-links">
            <a class="doc-card" href="/over-console" style="text-decoration:none;">
              <p class="doc-title">Over Metis</p>
              <p>Lees hoe Metis werkt, welke begrippen het gebruikt en waar de grenzen liggen.</p>
            </a>
          </div>
        """
        return _page(
            f"""
            {_nav(account, "settings")}
            <section class="room">
              <h1>Instellingen</h1>
              <p class="lead">Inzicht in systeem en werk, beheer van accounts en techniek, en uitleg over Metis.</p>
              {cards}
            </section>
            """,
            title="Instellingen — Metis",
        )

    @app.get("/settings/api-access", response_class=HTMLResponse)
    def settings_api_access(request: Request) -> str:
        account = _require(request)
        if access_store is None:
            reason = access_store_error or "API Access is nog niet geactiveerd voor deze omgeving."
            return _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings">← Terug naar Instellingen</a></p>
                  <p class="eyebrow">Instellingen · API Access</p>
                  <h1>API Access</h1>
                  <div class="banner warn">{_esc(reason)}</div>
                </section>
                """,
                title="API Access — Metis",
            )

        try:
            consumers = access_store.list_consumers()
        except ApiAccessStoreError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <p><a href="/settings">← Terug naar Instellingen</a></p>
                      <h1>API Access</h1>
                      <div class="banner err">De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """,
                    title="API Access — Metis",
                ),
                status_code=503,
            )

        def _scope_boxes(name: str, selected: list[str]) -> str:
            chosen = set(selected or [])
            return "".join(
                f'<label class="check"><input type="checkbox" name="{_esc(name)}" value="{_esc(scope)}"'
                + (" checked" if scope in chosen else "")
                + f'> {_esc(scope)}</label>'
                for scope in sorted(VALID_SCOPES)
            )

        def _scope_option(current: str, value: str, label: str) -> str:
            selected = " selected" if current == value else ""
            return f'<option value="{value}"{selected}>{_esc(label)}</option>'

        cards = ""
        for row in consumers:
            credentials = row.get("credentials") or []
            credential_rows = "".join(
                f"""
                <div class="meta">
                  <span><b>{_esc(item.get("credential_id"))}</b></span>
                  <span>{_esc(item.get("state"))}</span>
                  {
                    f'<form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/credentials/{_esc(item.get("credential_id"))}/revoke" style="display:inline"><button type="submit">Revoken</button></form>'
                    if "publisher" in account["roles"] and item.get("state") == "ACTIVE"
                    else ""
                  }
                </div>
                """
                for item in credentials
            ) or '<p class="muted">Geen credentials.</p>'

            publisher_controls = ""
            if "publisher" in account["roles"]:
                tenant_docs = "\n".join(row.get("tenant_document_ids") or [])
                app_docs = "\n".join(row.get("application_document_ids") or [])
                tenant_state_button = (
                    "SUSPEND"
                    if row.get("tenant_state") == "ACTIVE"
                    else "ACTIVATE"
                )
                app_state = str(row.get("application_state") or "")
                application_buttons = ""
                if app_state != "RETIRED":
                    app_toggle = "SUSPEND" if app_state == "ACTIVE" else "ACTIVATE"
                    application_buttons = f"""
                      <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/state">
                        <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                        <input type="hidden" name="target_state" value="{app_toggle}">
                        <button type="submit">{"Pauzeren" if app_toggle == "SUSPEND" else "Heractiveren"}</button>
                      </form>
                      <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/state">
                        <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                        <input type="hidden" name="target_state" value="RETIRE">
                        <button type="submit">Definitief retireren</button>
                      </form>
                    """

                publisher_controls = f"""
                  <details>
                    <summary>Klanttoegang wijzigen</summary>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/policy" class="stack">
                      <input type="hidden" name="expected_version" value="{int(row.get("tenant_policy_version") or 0)}">
                      <label>Content scope</label>
                      <select name="content_scope">
                        {_scope_option(str(row.get("tenant_content_scope")), "ALL_PUBLISHED", "Alle gepubliceerde kennis")}
                        {_scope_option(str(row.get("tenant_content_scope")), "RESOURCE_SET", "Specifieke documenten")}
                      </select>
                      <label>Document-id's</label>
                      <textarea name="document_ids">{_esc(tenant_docs)}</textarea>
                      <fieldset><legend>Capabilities</legend>{_scope_boxes("scopes", row.get("tenant_scopes") or [])}</fieldset>
                      <label>Requests per minuut</label>
                      <input type="number" name="requests_per_minute" min="1" value="{int(row.get("tenant_requests_per_minute") or 1)}" required>
                      <label>Max top_k</label>
                      <input type="number" name="max_top_k" min="1" value="{int(row.get("tenant_max_top_k") or 1)}" required>
                      <button type="submit">Klanttoegang opslaan</button>
                    </form>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/state">
                      <input type="hidden" name="expected_version" value="{int(row.get("tenant_policy_version") or 0)}">
                      <input type="hidden" name="target_state" value="{tenant_state_button}">
                      <button type="submit">{"Klant pauzeren" if tenant_state_button == "SUSPEND" else "Klant heractiveren"}</button>
                    </form>
                  </details>

                  <details>
                    <summary>Applicatietoegang wijzigen</summary>
                    <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/grant" class="stack">
                      <input type="hidden" name="expected_version" value="{int(row.get("application_policy_version") or 0)}">
                      <label>Content scope</label>
                      <select name="content_scope">
                        {_scope_option(str(row.get("application_content_scope")), "ALL_PUBLISHED", "Volledige klanttoegang")}
                        {_scope_option(str(row.get("application_content_scope")), "RESOURCE_SET", "Specifieke documenten")}
                      </select>
                      <label>Document-id's</label>
                      <textarea name="document_ids">{_esc(app_docs)}</textarea>
                      <fieldset><legend>Capabilities</legend>{_scope_boxes("scopes", row.get("application_scopes") or [])}</fieldset>
                      <label>Requests per minuut</label>
                      <input type="number" name="requests_per_minute" min="1" value="{int(row.get("application_requests_per_minute") or 1)}" required>
                      <label>Max top_k</label>
                      <input type="number" name="max_top_k" min="1" value="{int(row.get("application_max_top_k") or 1)}" required>
                      <button type="submit">Applicatietoegang opslaan</button>
                    </form>
                    <div class="actions">{application_buttons}</div>
                  </details>

                  <form method="post" action="/settings/api-access/tenants/{_esc(row.get("tenant_id"))}/applications/{_esc(row.get("application_id"))}/credentials">
                    <button type="submit"{" disabled" if app_state != "ACTIVE" or row.get("tenant_state") != "ACTIVE" else ""}>Nieuwe credential genereren</button>
                  </form>
                """

            cards += f"""
              <article class="doc-card">
                <p class="doc-title">{_esc(row.get("tenant_name"))} · {_esc(row.get("application_name"))}</p>
                <p class="meta">
                  <span>omgeving <b>{_esc(row.get("environment"))}</b></span>
                  <span>tenant <b>{_esc(row.get("tenant_state"))}</b> · v{int(row.get("tenant_policy_version") or 0)}</span>
                  <span>app <b>{_esc(row.get("application_state"))}</b> · v{int(row.get("application_policy_version") or 0)}</span>
                  <span>actieve credentials <b>{int(row.get("active_credentials") or 0)}</b></span>
                </p>
                {publisher_controls}
                <h4>Credentials</h4>
                {credential_rows}
              </article>
            """
        cards = cards or '<p class="muted">Nog geen API-consumers.</p>'

        form = ""
        if "publisher" in account["roles"]:
            scope_boxes = _scope_boxes("application_scopes", sorted(DEFAULT_SCOPES))
            tenant_scope_boxes = _scope_boxes("tenant_scopes", sorted(DEFAULT_SCOPES))
            form = f"""
              <form method="post" action="/settings/api-access/provision" class="stack">
                <div class="sections">
                  <div class="section">
                    <h3>Klant en maximale toegang</h3>
                    <label>Klantnaam</label>
                    <input name="tenant_name" required>
                    <label>Content scope</label>
                    <select name="tenant_content_scope">
                      <option value="ALL_PUBLISHED">Alle gepubliceerde kennis</option>
                      <option value="RESOURCE_SET">Specifieke documenten</option>
                    </select>
                    <label>Document-id's (één per regel, alleen bij specifieke documenten)</label>
                    <textarea name="tenant_document_ids"></textarea>
                    <fieldset><legend>Maximale API-capabilities</legend>{tenant_scope_boxes}</fieldset>
                    <label>Requests per minuut</label>
                    <input type="number" name="tenant_requests_per_minute" value="600" min="1" required>
                    <label>Max top_k</label>
                    <input type="number" name="tenant_max_top_k" value="20" min="1" required>
                  </div>
                  <div class="section">
                    <h3>Consumer-applicatie</h3>
                    <label>Naam</label>
                    <input name="application_name" required>
                    <label>Omgeving</label>
                    <input name="environment" value="PRODUCTION" required>
                    <label>Content scope</label>
                    <select name="application_content_scope">
                      <option value="ALL_PUBLISHED">Binnen de volledige klanttoegang</option>
                      <option value="RESOURCE_SET">Specifieke documenten</option>
                    </select>
                    <label>Document-id's (één per regel)</label>
                    <textarea name="application_document_ids"></textarea>
                    <fieldset><legend>API-capabilities</legend>{scope_boxes}</fieldset>
                    <label>Requests per minuut</label>
                    <input type="number" name="application_requests_per_minute" value="600" min="1" required>
                    <label>Max top_k</label>
                    <input type="number" name="application_max_top_k" value="20" min="1" required>
                    <button class="btn-primary" type="submit">Consumer aanmaken en key genereren</button>
                  </div>
                </div>
              </form>
            """

        return _page(
            f"""
            {_nav(account, "settings")}
            <section class="room">
              <p><a href="/settings">← Terug naar Instellingen</a></p>
              <p class="eyebrow">Instellingen · API Access</p>
              <h1>API Access</h1>
              <p class="lead">Een credential identificeert een consumer-applicatie; tenant- en applicatiebeleid bepalen de effectieve toegang.</p>
              {form}
              <div class="doc-list">{cards}</div>
            </section>
            """,
            title="API Access — Metis",
        )

    @app.post("/settings/api-access/provision", response_class=HTMLResponse)
    def settings_api_access_provision(
        request: Request,
        tenant_name: str = Form(...),
        tenant_content_scope: str = Form(...),
        tenant_document_ids: str = Form(""),
        tenant_scopes: list[str] = Form(default=[]),
        tenant_requests_per_minute: int = Form(...),
        tenant_max_top_k: int = Form(...),
        application_name: str = Form(...),
        environment: str = Form(...),
        application_content_scope: str = Form(...),
        application_document_ids: str = Form(""),
        application_scopes: list[str] = Form(default=[]),
        application_requests_per_minute: int = Form(...),
        application_max_top_k: int = Form(...),
    ) -> HTMLResponse:
        account = _require(request)
        if "publisher" not in account["roles"]:
            raise ConsoleError("publisher_role_required")
        if access_store is None:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">API Access is in deze omgeving niet beschikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """
                ),
                status_code=503,
            )

        parse_ids = lambda raw: [part.strip() for line in raw.splitlines() for part in line.split(",") if part.strip()]
        try:
            result = access_store.provision_consumer(
                actor_id=str(account["account_id"]),
                tenant_name=tenant_name,
                tenant_content_scope=tenant_content_scope,
                tenant_document_ids=parse_ids(tenant_document_ids),
                tenant_scopes=tenant_scopes,
                tenant_requests_per_minute=tenant_requests_per_minute,
                tenant_max_top_k=tenant_max_top_k,
                application_name=application_name,
                environment=environment,
                application_content_scope=application_content_scope,
                application_document_ids=parse_ids(application_document_ids),
                application_scopes=application_scopes,
                application_requests_per_minute=application_requests_per_minute,
                application_max_top_k=application_max_top_k,
            )
        except ApiAccessError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">De toegang kon niet worden aangemaakt. Controleer de ingevulde grenzen en probeer opnieuw.</div>
                      <p><a href="/settings/api-access">Terug</a></p>
                    </section>
                    """
                ),
                status_code=400,
            )
        except ApiAccessStoreError:
            return HTMLResponse(
                _page(
                    f"""
                    {_nav(account, "settings")}
                    <section class="room">
                      <h1>API Access</h1>
                      <div class="banner err">De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.</div>
                    </section>
                    """
                ),
                status_code=503,
            )

        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <p class="eyebrow">Credential uitgegeven</p>
                  <h1>Bewaar deze API-key nu</h1>
                  <div class="banner warn">Deze plaintext key wordt na deze pagina niet opnieuw getoond.</div>
                  <article class="doc-card">
                    <p>Tenant <b>{_esc(result.tenant_id)}</b></p>
                    <p>Applicatie <b>{_esc(result.application_id)}</b></p>
                    <p>Credential <b>{_esc(result.credential_id)}</b></p>
                    <label>API-key</label>
                    <input value="{_esc(result.credential)}" readonly>
                  </article>
                </section>
                """,
                title="API-key uitgegeven — Metis",
            ),
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    def _api_access_parse_ids(raw: str) -> list[str]:
        return [
            part.strip()
            for line in str(raw or "").splitlines()
            for part in line.split(",")
            if part.strip()
        ]

    def _api_access_publisher(request: Request) -> dict[str, Any]:
        account = _require(request)
        if "publisher" not in account["roles"]:
            raise ConsoleError("publisher_role_required")
        return account

    def _api_access_error_response(
        account: dict[str, Any],
        message: str,
        *,
        status_code: int,
    ) -> HTMLResponse:
        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <h1>API Access</h1>
                  <div class="banner err">{_esc(message)}</div>
                </section>
                """,
                title="API Access — Metis",
            ),
            status_code=status_code,
        )

    @app.post("/settings/api-access/tenants/{tenant_id}/policy")
    def settings_api_access_tenant_policy(
        tenant_id: str,
        request: Request,
        expected_version: int = Form(...),
        content_scope: str = Form(...),
        document_ids: str = Form(""),
        scopes: list[str] = Form(default=[]),
        requests_per_minute: int = Form(...),
        max_top_k: int = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.set_tenant_entitlement(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                expected_version=expected_version,
                content_scope=content_scope,
                document_ids=_api_access_parse_ids(document_ids),
                scopes=scopes,
                requests_per_minute=requests_per_minute,
                max_top_k=max_top_k,
            )
        except ApiAccessConflict:
            return _api_access_error_response(
                account,
                "De klanttoegang is intussen gewijzigd. Herlaad de pagina en probeer opnieuw.",
                status_code=409,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "De klanttoegang kan niet zo worden gewijzigd. Bestaande applicatiegrants moeten binnen de nieuwe grens blijven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/grant")
    def settings_api_access_application_grant(
        tenant_id: str,
        application_id: str,
        request: Request,
        expected_version: int = Form(...),
        content_scope: str = Form(...),
        document_ids: str = Form(""),
        scopes: list[str] = Form(default=[]),
        requests_per_minute: int = Form(...),
        max_top_k: int = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.set_application_grant(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                expected_version=expected_version,
                content_scope=content_scope,
                document_ids=_api_access_parse_ids(document_ids),
                scopes=scopes,
                requests_per_minute=requests_per_minute,
                max_top_k=max_top_k,
            )
        except ApiAccessConflict:
            return _api_access_error_response(
                account,
                "De applicatietoegang is intussen gewijzigd. Herlaad de pagina en probeer opnieuw.",
                status_code=409,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "De applicatietoegang moet volledig binnen de klanttoegang blijven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/state")
    def settings_api_access_tenant_state(
        tenant_id: str,
        request: Request,
        expected_version: int = Form(...),
        target_state: str = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        target = {"SUSPEND": "SUSPENDED", "ACTIVATE": "ACTIVE"}.get(str(target_state).upper())
        if target is None:
            return _api_access_error_response(account, "Ongeldige tenanttransitie.", status_code=400)
        try:
            access_store.set_tenant_state(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                expected_version=expected_version,
                target_state=target,
            )
        except ApiAccessConflict:
            return _api_access_error_response(account, "De tenant is intussen gewijzigd. Herlaad de pagina.", status_code=409)
        except ApiAccessError:
            return _api_access_error_response(account, "Deze tenanttransitie is niet toegestaan.", status_code=400)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/state")
    def settings_api_access_application_state(
        tenant_id: str,
        application_id: str,
        request: Request,
        expected_version: int = Form(...),
        target_state: str = Form(...),
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        target = {
            "SUSPEND": "SUSPENDED",
            "ACTIVATE": "ACTIVE",
            "RETIRE": "RETIRED",
        }.get(str(target_state).upper())
        if target is None:
            return _api_access_error_response(account, "Ongeldige applicatietransitie.", status_code=400)
        try:
            access_store.set_application_state(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                expected_version=expected_version,
                target_state=target,
            )
        except ApiAccessConflict:
            return _api_access_error_response(account, "De applicatie is intussen gewijzigd. Herlaad de pagina.", status_code=409)
        except ApiAccessError:
            return _api_access_error_response(account, "Deze applicatietransitie is niet toegestaan.", status_code=400)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/credentials")
    def settings_api_access_issue_credential(
        tenant_id: str,
        application_id: str,
        request: Request,
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            result = access_store.issue_credential(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
            )
        except ApiAccessError:
            return _api_access_error_response(
                account,
                "Een nieuwe credential kan alleen voor een actieve tenant en actieve applicatie worden uitgegeven.",
                status_code=400,
            )
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return HTMLResponse(
            _page(
                f"""
                {_nav(account, "settings")}
                <section class="room">
                  <p><a href="/settings/api-access">← Terug naar API Access</a></p>
                  <p class="eyebrow">Credential uitgegeven</p>
                  <h1>Bewaar deze API-key nu</h1>
                  <div class="banner warn">Deze plaintext key wordt na deze pagina niet opnieuw getoond.</div>
                  <article class="doc-card">
                    <p>Tenant <b>{_esc(result.tenant_id)}</b></p>
                    <p>Applicatie <b>{_esc(result.application_id)}</b></p>
                    <p>Credential <b>{_esc(result.credential_id)}</b></p>
                    <label>API-key</label>
                    <input value="{_esc(result.credential)}" readonly>
                  </article>
                </section>
                """,
                title="API-key uitgegeven — Metis",
            ),
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    @app.post("/settings/api-access/tenants/{tenant_id}/applications/{application_id}/credentials/{credential_id}/revoke")
    def settings_api_access_revoke_credential(
        tenant_id: str,
        application_id: str,
        credential_id: str,
        request: Request,
    ):
        account = _api_access_publisher(request)
        if access_store is None:
            return _api_access_error_response(account, "API Access is niet beschikbaar.", status_code=503)
        try:
            access_store.revoke_credential(
                actor_id=str(account["account_id"]),
                tenant_id=tenant_id,
                application_id=application_id,
                credential_id=credential_id,
            )
        except ApiAccessError:
            return _api_access_error_response(account, "Credential niet gevonden binnen deze tenant/applicatie.", status_code=404)
        except ApiAccessStoreError:
            return _api_access_error_response(account, "De API Access-opslag is niet bereikbaar. Er is niets gewijzigd.", status_code=503)
        return RedirectResponse("/settings/api-access", status_code=303)

    @app.get("/settings/llm", response_class=HTMLResponse)
    def settings_llm(request: Request) -> str:
        account = _require(request)
        provider = load_llm_provider_config()
        key_status = "Geconfigureerd" if provider.api_key else "Niet geconfigureerd"
        model = provider.model or "Niet geconfigureerd"
        return _page(
            f"""
            {_nav(account, "llm-settings")}
            <section class="room">
              <p><a href="/settings">← Terug naar Instellingen</a></p>
              <p class="eyebrow">Instellingen · LLM</p>
              <h1>LLM-instellingen</h1>
              {_passage_formation_status_html(state)}
              <p class="lead">Metis gebruikt één gedeelde deploymentconfiguratie voor alle toegestane LLM-capabilities.</p>
              <div class="doc-list">
                <article class="doc-card">
                  <p class="doc-title">Model</p>
                  <p><b>{_esc(model)}</b></p>
                </article>
                <article class="doc-card">
                  <p class="doc-title">API-key</p>
                  <p><b>{key_status}</b></p>
                  <p class="muted">De sleutel wordt nooit in de console getoond.</p>
                </article>
              </div>
              <div class="banner warn">Wijzigingen aan providercredential of model worden buiten de console als deploymentconfiguratie beheerd.</div>
            </section>
            """,
            title="LLM-instellingen — Metis",
        )

    @app.get("/over-console", response_class=HTMLResponse)
    def about_console(request: Request, section: str = "start",
                      q: str = Query(default="", max_length=200), model: str = "") -> str:
        account = _require(request)
        try:
            explanation = render_metis_dictionary(_esc, section=section, query=q, model_id=model)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return _page(
            f"""
            {_nav(account, "about")}
            {explanation}
            """,
            title="Metis uitgelegd — V&amp;VN Data Services",
            stylesheets=("metis-explained.css",),
            main_id="uitleg-inhoud",
        )

    @app.get("/wat-is-nieuw", response_class=HTMLResponse)
    def release_notes() -> str:
        from src.console_release_v1 import console_release
        release = console_release()
        changes = ''.join(f'<li>{_esc(change)}</li>' for change in release['changes'])
        return _page(f"""
            <section class="room login-card">
              {_login_brand()}
              <h1>Wat is nieuw?</h1>
              <p>{_esc(release['label'])}</p>
              <ul>{changes}</ul>
              <p><a href="/">Terug naar Metis</a></p>
            </section>""", title="Wat is nieuw? — Metis", light=True)

    @app.get("/login", response_class=HTMLResponse)
    def login_form() -> str:
        if entra is not None:
            return _page(f"""
                <section class="room login-card">{_login_brand()}
                <h1>Aanmelden bij Metis</h1>
                <p class="lead">Lever documenten in, review of publiceer.</p>
                <p>Gebruik je werkaccount. Je organisatie bepaalt of je toegang hebt.</p>
                <a class="btn-primary" href="/auth/microsoft">Inloggen met Microsoft</a>
                <p>Je hebt geen apart Metis-wachtwoord nodig. Geen toegang? Neem contact op met je Metis-beheerder.</p>
                </section>""", light=True)
        return _page(
            f"""
            <section class="room login-card">
              {_login_brand()}
              <h1>Aanmelden</h1>
              <p class="lead">Interne account. Geen open registratie.</p>
              <form method="post" action="/login">
                <label for="gebruikersnaam">Gebruikersnaam</label>
                <input id="gebruikersnaam" name="username" autocomplete="username" required>
                <label for="wachtwoord">Wachtwoord</label>
                <input id="wachtwoord" type="password" name="password" autocomplete="current-password" required>
                <button class="btn-primary" type="submit">Aanmelden</button>
              </form>
            </section>
            """, light=True
        )

    @app.post("/login")
    def login(username: str = Form(...), password: str = Form(...)):
        if entra is not None:
            raise ConsoleError("entra_local_auth_disabled")
        login_key = str(username or "").strip()
        allowed, retry_after = login_limiter.allow(login_key, login_attempts_per_minute)
        if not allowed:
            body = _page(
                """
                <section class="room login-card">
                  <h1>Aanmelden tijdelijk begrensd</h1>
                  <div class="banner err">Te veel aanmeldpogingen. Probeer het later opnieuw.</div>
                  <p><a href="/login">Terug naar aanmelden</a></p>
                </section>
                """
            )
            return HTMLResponse(
                body,
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        session = state.authenticate(username, password)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, session["token"], httponly=True, samesite="lax", secure=True)
        return response

    @app.post("/logout")
    def logout(request: Request) -> RedirectResponse:
        state.logout(request.cookies.get(COOKIE))
        destination = "/login"
        if entra is not None:
            from urllib.parse import urlencode
            destination = entra.config.authority + "/oauth2/v2.0/logout?" + urlencode({"post_logout_redirect_uri": entra.config.origin + "/login"})
        response = RedirectResponse(destination, status_code=303)
        response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=True)
        return response

    @app.get("/ingest", response_class=HTMLResponse)
    def ingest_get(request: Request) -> str:
        account = _require(request)
        reviewers = state.list_reviewer_accounts()
        options = "".join(
            f'<option value="{_esc(row["account_id"])}">{_esc(row["display_name"])} ({_esc(row["username"])})</option>'
            for row in reviewers
        )
        documents = state.list_document_cards()
        family_options = "".join(
            f'<option value="{_esc(family)}"></option>'
            for family in sorted({str(row.get("family") or "") for row in documents if row.get("family")}, key=str.casefold)
        )
        return _page(
            f"""
            {_nav(account, "ingest")}
            <section class="room ingest-room">
              <h1>Document inleveren</h1>
              <p class="lead">Voeg een document toe voor beoordeling.</p>
              {_task_links("ingest")}
              <form method="post" action="/ingest" enctype="multipart/form-data" class="ingest-form">
                <input type="hidden" name="command_id" value="{uuid.uuid4().hex}">
                <div class="sections">
                  <div class="section">
                    <h2>Bron</h2>
                    <label for="file">Bronbestand (HTML, PDF of beslisboom)</label>
                    <input id="file" type="file" name="file" aria-describedby="filename-help">
                    <p id="filename-help" class="field-help">{_esc(FILENAME_HINT)}</p>
                    <label for="url">Of een link naar het PDF-bestand</label>
                    <input id="url" name="url" placeholder="https://...">
                  </div>
                  <div class="section">
                    <h2>Document</h2>
                    <div class="field-row">
                      <div>
                        <label for="title">Titel</label>
                        <input id="title" name="title" required>
                      </div>
                      <div>
                        <label for="version">Versienummer van het brondocument</label>
                        <input id="version" name="version" required pattern="[0-9]+(\\.[0-9]+)*" inputmode="numeric" placeholder="bijv. 2.13" autocomplete="off">
                        <p class="field-help">Alleen getallen met punten, bijvoorbeeld 1.0 of 2.13. Geen jaartal.</p>
                      </div>
                    </div>
                    <div class="field-row">
                      <div>
                        <label for="date">Publicatiedatum (colofon)</label>
                        <div class="date-nl-wrap">
                          <input id="date" name="date" type="date" required lang="nl" autocomplete="off">
                          <p class="date-nl-display" data-date-nl aria-live="polite">dd-mm-jjjj</p>
                        </div>
                        <p class="field-help">Datum uit het colofon / publicatiedatum, weergave dd-mm-jjjj. Leeg is niet toegestaan.</p>
                      </div>
                      <div>
                        <label for="class_">Documenttype</label>
                        <select id="class_" name="class_">{_class_options()}</select>
                      </div>
                    </div>
                    <label for="family">Onderwerp</label>
                    <input id="family" name="family" required autocomplete="off" list="family-options" placeholder="Kies bestaand of typ nieuw onderwerp">
                    <datalist id="family-options">{family_options}</datalist>

                    <label for="ingest_kind">Nieuw of nieuwe versie</label>
                    <select id="ingest_kind" name="ingest_kind">
                      <option value="new">Nieuw document</option>
                      <option value="new_version">Nieuwe versie van een bestaand document</option>
                    </select>
                    <div id="replaces-row" hidden>
                      <label for="replaces_document">Bestaand document</label>
                      <select id="replaces_document" name="replaces_document">{_document_options(documents)}</select>
                    </div>
                    <label for="live_url">Link naar de online bron (optioneel)</label>
                    <input id="live_url" name="live_url">
                    <label for="source_status">Vaststellingsstatus volgens de bron</label>
                    <select id="source_status" name="source_status"><option value="unknown">Niet opgegeven</option><option value="established">Vastgesteld</option><option value="draft">Concept</option></select>
                  </div>
                  <div class="section">
                    <h2>Reviewers</h2>
                    <fieldset id="review-configuration">
                      <legend>Wie beoordeelt dit document?</legend>
                      <input type="hidden" name="review_mode" value="choice">
                      <div class="choice-row">
                        <label class="choice"><input type="radio" name="review_option" value="uploader_sole" required> Alleen ik</label>
                        <label class="choice"><input type="radio" name="review_option" value="one_other" required> Een collega</label>
                        <label class="choice"><input type="radio" name="review_option" value="uploader_and_other" required> Een collega en ik</label>
                        <label class="choice"><input type="radio" name="review_option" value="two_others" required> Twee collega's</label>
                      </div>
                      <div id="review-colleagues">
                        <label for="review_reviewers">Welke collega's (niet nodig bij Alleen ik)</label>
                        <select id="review_reviewers" name="review_reviewers" multiple size="6" aria-describedby="review-reviewers-help">{options}</select>
                        <p id="review-reviewers-help" class="field-help">Houd Ctrl (Mac: Cmd) ingedrukt om een tweede collega te kiezen.</p>
                      </div>
                    </fieldset>
                    <fieldset id="review-four-eyes">
                      <legend>Is het vierogenprincipe verplicht?</legend>
                      <div class="choice-row">
                        <label class="choice"><input type="radio" name="four_eyes" value="no"> Nee, één beoordeling is voldoende</label>
                        <label class="choice"><input type="radio" name="four_eyes" value="yes"> Ja, beide personen moeten goedkeuren</label>
                      </div>
                    </fieldset>
                    <fieldset>
                      <details id="review-more">
                        <summary>Meer opties</summary>
                        <label for="review_readers">Lezers (lezen mee, keuren niet goed)</label>
                        <select id="review_readers" name="review_readers" multiple size="6">{options}</select>
                      </details>
                    </fieldset>

                  </div>
                </div>
                <div class="form-submit">
                  <button class="btn-primary" type="submit" id="ingest-submit">Inleveren</button>
                  <p id="ingest-status" role="status" aria-live="polite" aria-atomic="true" hidden></p>
                </div>
              </form>
            </section>
            <script>
            (function () {{
              var button = document.getElementById("ingest-submit");
              var form = button.form;
              var status = document.getElementById("ingest-status");
              var submitting = false;
              form.addEventListener("submit", function (event) {{
                if (submitting) {{ event.preventDefault(); return; }}
                submitting = true;
                form.setAttribute("aria-busy", "true");
                button.disabled = true;
                button.textContent = "Bezig met inleveren…";
                status.hidden = false;
                status.textContent = "Je document wordt veilig opgeslagen. Daarna opent Vorming met je document geselecteerd. De bronverwerking start pas wanneer je op Starten klikt.";
              }});
              var fourEyes = document.getElementById("review-four-eyes");
              function showFourEyes() {{
                if (!fourEyes || !form.querySelectorAll) return;
                var picked = form.querySelector("[name=review_option]:checked");
                var two = !!picked && (picked.value === "uploader_and_other" || picked.value === "two_others");
                fourEyes.hidden = !two;
                fourEyes.disabled = !two;
                fourEyes.querySelectorAll("input").forEach(function (input) {{ input.required = two; }});
              }}
              if (form.querySelectorAll) form.querySelectorAll("[name=review_option]").forEach(function (input) {{
                input.addEventListener("change", showFourEyes);
              }});
              showFourEyes();
              window.addEventListener("pageshow", function () {{
                submitting = false;
                form.removeAttribute("aria-busy");
                button.disabled = false;
                button.textContent = "Inleveren";
                status.hidden = true;
                status.textContent = "";
              }});
              var kind = document.getElementById("ingest_kind");
              var row = document.getElementById("replaces-row");
              function sync() {{ row.hidden = kind.value !== "new_version"; }}
              kind.addEventListener("change", sync);
              sync();
              var date = document.getElementById("date");
              var out = document.querySelector("[data-date-nl]");
              function showNl() {{
                if (!date || !out) return;
                if (!date.value) {{ out.textContent = "dd-mm-jjjj"; return; }}
                var parts = date.value.split("-");
                if (parts.length !== 3) {{ out.textContent = "dd-mm-jjjj"; return; }}
                out.textContent = parts[2] + "-" + parts[1] + "-" + parts[0];
              }}
              if (date) {{
                date.addEventListener("input", showNl);
                date.addEventListener("change", showNl);
                showNl();
              }}
            }})();
            </script>
            <script>
            (function () {{
              // "Alleen ik" needs no colleagues: hide the list and send none.
              var colleagues = document.getElementById("review-colleagues");
              var list = document.getElementById("review_reviewers");
              var options = document.querySelectorAll('input[name="review_option"]');
              var label = colleagues.querySelector("label");
              var help = document.getElementById("review-reviewers-help");
              function syncColleagues() {{
                var chosen = document.querySelector('input[name="review_option"]:checked');
                var alone = !!chosen && chosen.value === "uploader_sole";
                var two = !!chosen && chosen.value === "two_others";
                // Ask for colleagues only once the chosen form of review needs them.
                colleagues.hidden = !chosen || alone;
                list.disabled = alone;
                if (label) label.textContent = two ? "Kies twee collega's" : "Kies een collega";
                if (help) help.hidden = !two;
              }}
              options.forEach(function (radio) {{ radio.addEventListener("change", syncColleagues); }});
              syncColleagues();
            }})();
            </script>
            """
        )

    @app.post("/ingest", response_class=HTMLResponse)
    async def ingest_post(
        request: Request,
        ingest_kind: str = Form(...),
        title: str = Form(...),
        version: str = Form(...),
        date: str = Form(...),
        live_url: str = Form(""),
        class_: str = Form(...),
        family: str = Form(...),
        url: str = Form("") ,
        replaces_document: str = Form(""),
        named_reviewers: list[str] = Form(default=[]),
        review_mode: str = Form("legacy"),
        primary_reviewer: str = Form(""),
        review_option: str = Form(""),
        four_eyes: str = Form(""),
        review_reviewers: list[str] = Form(default=[]),
        review_readers: list[str] = Form(default=[]),
        source_status: str = Form("unknown"),
        command_id: str = Form(""),
        file: UploadFile | None = File(None),
    ) -> str:
        account = await asyncio.to_thread(_require, request)
        filename = None
        data = None
        content_type = None
        if file is not None and file.filename:
            filename = file.filename
            data = await read_upload_limited(file)
            content_type = file.content_type
        if isinstance(named_reviewers, str):
            named_reviewers = [named_reviewers] if named_reviewers.strip() else []
        # The form names required reviewers once, in the B10 choice. Optional
        # participants are neither reviewers nor readers there, so only the
        # optional mode shows its own list.
        if not named_reviewers and review_mode == "required":
            named_reviewers = [i for i in review_reviewers if i.strip()]
        # H2-7 (a): het HTTP-uploadformulier MOET een B10-keuze meekrijgen.
        if not review_option.strip():
            raise ConsoleError("review_configuration_required")
        review_choice = {"option": review_option.strip(), "four_eyes_required": four_eyes == "yes",
                         "reviewers": [i for i in review_reviewers if i.strip()],
                         "readers": [i for i in review_readers if i.strip()]}
        policy = None
        if review_mode == "choice":
            # v2: wie beoordeelt en of vier ogen verplicht is zijn twee keuzes; de kernel
            # leidt de goedkeuringseis af. Bij twee personen MOET vier ogen expliciet gekozen zijn.
            from src.review.review_configuration_v1 import CONTRACT_V2, FOUR_EYES_CHOICE_V2
            if review_choice["option"] in FOUR_EYES_CHOICE_V2 and four_eyes not in {"yes", "no"}:
                raise ConsoleError("review_four_eyes_choice_required")
            review_choice["contract"] = CONTRACT_V2
        elif review_mode != "legacy":
            if review_mode not in {"single", "optional", "required"}:
                raise ConsoleError("invalid_review_policy")
            primary = primary_reviewer.strip() or account["account_id"]
            extras = [i for i in named_reviewers if i != primary]
            if (review_mode == "single" and extras) or (review_mode == "required" and not extras):
                raise ConsoleError("invalid_review_assignment")
            from src.review.review_policy_v1 import CONTRACT
            policy = {"contract": CONTRACT, "revision": 1, "primary": primary,
                      "assignments": [{"reviewer_id": i, "participation": review_mode} for i in extras]}
        receipt = await asyncio.to_thread(
            state.receive_source,
            actor_id=account["account_id"],
            filename=filename,
            data=data or None,
            content_type=content_type,
            url=url.strip() or None,
            ingest_kind=ingest_kind,
            title=title,
            version=version,
            date=date,
            live_url=live_url,
            class_=class_,
            family=family,
            named_reviewers=[] if policy else named_reviewers,
            review_policy=policy,
            review_choice=review_choice,
            source_status=source_status,
            command_id=command_id or None,
            replaces_snapshot_id=replaces_document.strip() or None,
        )
        target = "/annotations"
        return RedirectResponse(target + "?" + urlencode({"document": receipt["snapshot_id"], "received": "yes"}), status_code=303)

    @app.get("/tree", response_class=HTMLResponse)
    def tree(request: Request, q: str = "", page: int = 1, document: str = "") -> HTMLResponse:
        account = _require(request)
        if document:
            envelope = state._envelope(document)
            processing_access = ("researcher" in account["roles"] or
                                 ("reviewer" in account["roles"] and account["account_id"] in envelope.get("named_reviewers", [])))
            if not processing_access and "publisher" in account["roles"]:
                evidence = ('<section id="bewijs"><h3>Bewijs en downloads</h3>'
                            '<p>Een onderzoeker of toegewezen reviewer kan het verwerkingsbewijs bekijken.</p></section>')
            else:
                from src.settings.document_evidence_v1 import document_evidence_panel
                from src.vorming.source_selection_authorization_v1 import authorize_account
                authorize_account(account, envelope)
                evidence = document_evidence_panel(
                    app, state, account, state._processing_history_envelope(document),
                    attempt=request.query_params.get("attempt"),
                    origin_request=request.query_params.get("origin_request"),
                )
            return HTMLResponse(_page(
                _nav(account, "tree") + '<section class="room" id="documents"><h1>Documenten</h1>'
                '<p><a href="/tree">Alle documenten</a></p>'
                f'<h2>{_esc(envelope.get("title") or document)}</h2>'
                f'<p>Bronversie {_esc(envelope.get("version") or "")}</p>{evidence}</section>',
                title="Bewijs en downloads — Documenten — V&amp;VN Data Services",
            ), headers={"Cache-Control": "no-store"})
        can_move = "researcher" in account["roles"] or "publisher" in account["roles"]
        can_promote = "reviewer" in account["roles"]
        payload = state.family_tree()
        named_on = ({row["snapshot_id"] for row in state.list_document_cards()
                     if account["account_id"] in (row.get("named_reviewers") or [])}
                    if can_promote and "researcher" not in account["roles"] else set())
        move_family_options = "".join(
            f'<option value="{_esc(family)}"></option>'
            for family in sorted(payload["families"], key=str.casefold)
        )
        visible, list_controls = _document_list_page(
            [child for node in payload["families"].values() for child in node["children"]],
            q=q, page=page, path="/tree", quiet_single_page=True,
        )
        visible_ids = {row["snapshot_id"] for row in visible}
        blocks: list[str] = []
        for family, node in payload["families"].items():
            cards = []
            for child in node["children"]:
                if child["snapshot_id"] not in visible_ids:
                    continue
                rows = []
                pre_review_notice = ""
                try:
                    mutable = not state.snapshot_is_published(child["snapshot_id"])
                except ConsoleError:
                    mutable = False
                blocked = mutable and child.get("publication_eligibility") == PRE_REVIEW_BLOCKED
                # Receipt records "not started" as a normal reason; nothing is stuck yet.
                not_started = blocked and child.get("processing_blocker") == PROCESSING_NOT_STARTED
                if not mutable:
                    locked = ['<p class="muted">Voor deze versie zijn wijzigacties niet beschikbaar. Gepubliceerde versies blijven ongewijzigd.</p>']
                    if "researcher" in account["roles"]:
                        locked.append('<a class="btn-secondary" href="/ingest">Nieuwe bronversie inleveren</a>')
                    rows.append(_document_action_row("Wijzigen", "".join(locked)))
                if blocked:
                    query = _esc(urlencode({"document": child["snapshot_id"]}))
                    if child["class"] == "beslisboom":
                        notice = ("Verwerking nog niet gestart." if not_started else "Verwerking niet afgerond.")
                        link = f'<a href="/source-selection?{query}">Open de beslisboom in Vorming</a>'
                    else:
                        notice = "Na het annoteren en bouwen van kennisobjecten kan de beoordeling beginnen."
                        link = f'<a href="/annotations?{query}">Open de bron om te annoteren</a>'
                    if "researcher" in account["roles"] or child["snapshot_id"] in named_on:
                        notice += " " + link
                    banner = "banner" if not_started else "banner warn"
                    pre_review_notice = f'<p class="{banner}">{notice}</p>'
                if can_move and mutable:
                    rows.append(_document_action_row("Onderwerp", f"""
                        <p class="document-current">Nu: <b>{_esc(child["family"])}</b></p>
                        <form method="post" action="/tree/move" class="document-action-form">
                          <input type="hidden" name="snapshot_id" value="{_esc(child["snapshot_id"])}">
                          <input type="hidden" name="title" value="{_esc(child["title"])}">
                          <input type="hidden" name="version" value="{_esc(child["version"])}">
                          <input type="hidden" name="family" value="{_esc(child["family"])}">
                          <label>Ander onderwerp
                            <input name="new_family" required list="move-family-options" placeholder="Kies bestaand of typ nieuw onderwerp" autocomplete="off">
                          </label>
                          <button class="btn-secondary" type="submit">Verplaatsen</button>
                        </form>
                        """))
                if can_promote and mutable:
                    rows.append(_document_action_row("Klasse", f"""
                        <p class="document-current">Nu: <b>{_esc(child["class"])}</b></p>
                        <form method="post" action="/tree/promote" class="document-action-form">
                          <input type="hidden" name="snapshot_id" value="{_esc(child["snapshot_id"])}">
                          <input type="hidden" name="title" value="{_esc(child["title"])}">
                          <input type="hidden" name="version" value="{_esc(child["version"])}">
                          <input type="hidden" name="family" value="{_esc(child["family"])}">
                          <label>Nieuwe klasse
                            <select name="new_class">{_class_options(child["class"])}</select>
                          </label>
                          <div class="klasse-wijzigen-consequence">
                            <p>Deze wijziging vereist een nieuwe beoordeling. De bron blijft ongewijzigd.</p>
                            <p>Van of naar een beslisboom gaat via Review → Nieuwe werkrevisie.</p>
                          </div>
                          <label class="check">
                            <input type="checkbox" name="confirm" value="1">
                            <span>Ik bevestig de consequentie van Klasse wijzigen</span>
                          </label>
                          <button class="btn-secondary" type="submit">Klasse wijzigen</button>
                        </form>
                        """))
                query = _esc(urlencode({"document": child["snapshot_id"]}))
                if "researcher" in account["roles"] or child["snapshot_id"] in named_on:
                    rows.append(_document_action_row(
                        "Bewijs",
                        f'<p><a href="/tree?{query}#bewijs">Bekijk bewijs en downloads</a></p>',
                    ))
                elif "publisher" in account["roles"]:
                    rows.append(_document_action_row(
                        "Bewijs",
                        f'<p><a href="/publish?{query}#bewijs">Bekijk publicatiebewijs</a></p>',
                    ))
                cards.append(
                    f"""
                    <details class="doc-card document-disclosure document-row">
                      <summary>{_document_row_summary(child, blocked=blocked, not_started=not_started)}</summary>
                      {pre_review_notice}
                      <div class="doc-actions document-actions">{"".join(rows)}</div>
                      {_unpublished_delete_control(child, account=account, console=state, next_path="/tree", mutable=mutable)}
                    </details>
                    """
                )
            if not cards:
                continue
            blocks.append(
                f'<h2>Onderwerp {_esc(family)}</h2><div class="doc-list">{"".join(cards)}</div>'
            )
        empty = '<p class="muted document-empty">Nog geen documenten. <a href="/ingest">Lever een document in</a> om te beginnen.</p>'
        return HTMLResponse(_page(
            f"""
            {_nav(account, "tree")}
            <section class="room" id="documents">
              <h1>Documenten</h1>
              {_task_links("documents")}
              <datalist id="move-family-options">{move_family_options}</datalist>
              {list_controls}
              {"".join(blocks) or (f'<p class="document-empty">Geen documenten gevonden voor ‘{_esc(q.strip())}’. <a href="/tree">Wis zoekopdracht</a></p>' if q else empty)}
            </section>
            """,
            title="Documenten — V&amp;VN Data Services",
        ))

    def source_recovery_error(account, snapshot_id, draft, error):
        # Presentation only: reuse the current processing-read guard and one form renderer.
        # Publisher-only direct callers keep their original generic error response.
        from src.vorming.source_selection_ui_v1 import source_recovery_controls
        from src.vorming.source_selection_authorization_v1 import authorize_account
        envelope = state._envelope(snapshot_id)
        try:
            authorize_account(account, envelope)
        except ConsoleError:
            return None
        processing = state.processing_status(snapshot_id, actor_id=account['account_id'])
        body = source_recovery_controls(envelope, processing, account, draft=draft, error=error)
        back = '/source-selection?' + urlencode({'document': snapshot_id})
        return HTMLResponse(_page(_nav(account, 'selection') + '<section class="room"><h1>Vorming</h1>' +
            '<p><a href="' + _esc(back) + '">Terug naar dit document in Vorming</a></p>' + body + '</section>'), status_code=400)

    @app.post("/tree/processing-recovery")
    def tree_processing_recovery(request: Request, snapshot_id: str = Form(...), reason: str = Form(...)):
        account = _require(request)
        require_decision_tree(state._envelope(snapshot_id))
        try:
            state.authorize_processing_recovery(actor_id=account["account_id"], snapshot_id=snapshot_id, reason=reason)
        except ConsoleError as exc:
            if exc.code in {'processing_recovery_reason_required', 'processing_recovery_not_required',
                            'processing_recovery_already_authorized', 'processing_structural_limit',
                            'pre_review_retry_existing_work'}:
                response = source_recovery_error(account, snapshot_id, {'reason': reason}, exc.code)
                if response is not None:
                    return response
            raise
        from src.vorming.source_selection_authorization_v1 import authorize_account
        try:
            authorize_account(account, state._envelope(snapshot_id))
        except ConsoleError:
            # Supported publisher-only command callers have no processing-read rights.
            return RedirectResponse('/publish?' + urlencode({'document': snapshot_id}) + '#bewijs', status_code=303)
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id}) + '#processing-recovery', status_code=303)

    @app.post("/inzicht/document/pagina-verantwoorden")
    def account_source_page(request: Request, snapshot_id: str = Form(...), page: int = Form(...),
                            category: str = Form(...), note: str = Form(...)):
        account = _require(request)
        require_decision_tree(state._envelope(snapshot_id))
        try:
            state.account_source_page(actor_id=account["account_id"], snapshot_id=snapshot_id,
                                      page=page, category=category, note=note)
        except ConsoleError as exc:
            if exc.code in {'source_page_accounting_category_invalid', 'source_page_accounting_note_required',
                            'source_page_accounting_requires_unformed_source', 'source_page_accounting_not_required',
                            'source_page_accounting_already_recorded'}:
                response = source_recovery_error(account, snapshot_id,
                    {'page': page, 'category': category, 'note': note}, exc.code)
                if response is not None:
                    return response
            raise
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id}) + '#paginas', status_code=303)

    @app.post("/tree/move")
    def tree_move(
        request: Request,
        new_family: str = Form(...),
        snapshot_id: str = Form(""),
        title: str = Form(""),
        version: str = Form(""),
        family: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        if snapshot_id.strip():
            state.move_family(actor_id=account["account_id"], snapshot_id=snapshot_id, new_family=new_family)
        else:
            state.move_family_document(
                actor_id=account["account_id"],
                title=title,
                version=version,
                family=family,
                new_family=new_family,
            )
        return RedirectResponse("/tree", status_code=303)

    @app.post("/tree/promote")
    def tree_promote(
        request: Request,
        new_class: str = Form(...),
        snapshot_id: str = Form(""),
        title: str = Form(""),
        version: str = Form(""),
        family: str = Form(""),
        confirm: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        confirmed = str(confirm or "").strip().lower() in {"1", "on", "true", "yes", "ja"}
        if not confirmed:
            raise ConsoleError("class_change_confirmation_required")
        if snapshot_id.strip():
            state._envelope(snapshot_id)  # Existing unknown_snapshot guard; commands reload their own state.
            state.promote_class(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                new_class=new_class,
            )
        else:
            state.promote_class_document(
                actor_id=account["account_id"],
                title=title,
                version=version,
                family=family,
                new_class=new_class,
            )
        return RedirectResponse("/tree", status_code=303)

    @app.post("/documents/delete")
    def documents_delete(
        request: Request,
        snapshot_id: str = Form(...),
        confirm: str = Form(""),
        confirm_title: str = Form(""),
        next_path: str = Form("/tree", alias="next"),
        object_ids: list[str] = Form(default=[]),
    ) -> RedirectResponse:
        account = _require(request)
        chosen: list[str] = []
        if isinstance(object_ids, str):
            chosen = [object_ids] if object_ids.strip() else []
        elif object_ids:
            chosen = [str(item).strip() for item in object_ids if str(item).strip()]
        if chosen:
            raise ConsoleError("hide_selected_objects_forbidden")
        confirmed = str(confirm or "").strip().lower() in {"1", "on", "true", "yes", "ja"}
        state.delete_unpublished_snapshot(
            actor_id=account["account_id"],
            snapshot_id=snapshot_id,
            confirmed=confirmed,
            confirm_title=confirm_title,
        )
        target = (next_path or "").strip()
        if target == "/ingest":
            return RedirectResponse("/ingest", status_code=303)
        if target == "/review":
            return RedirectResponse("/review", status_code=303)
        return RedirectResponse("/tree", status_code=303)


    @app.get("/inzicht/document/passages")
    def review_passages_export(request: Request, document: str = "", format: str = "json") -> Response:
        account = _require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if format not in {"json", "csv"}:
            return JSONResponse({"error": "unsupported_export_format"}, status_code=400)
        objects, revision = state.snapshot_objects_and_revision(snapshot_id)
        rows = passage_export_rows(objects)
        filename = re.sub(r"[^A-Za-z0-9_-]", "_", snapshot_id)
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}-passages.{format}"',
            "Cache-Control": "no-store",
        }
        if format == "csv":
            return Response(passage_export_csv(rows), media_type="text/csv", headers=headers)
        return JSONResponse({
            "schema_version": "passage-export-v1",
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": revision,
            "passage_count": len(rows),
            "rows": rows,
        }, headers=headers)

    @app.get("/inzicht/document/verwerkingsbewijs")
    def review_processing_evidence_export(request: Request, document: str = "") -> Response:
        account = _require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        envelope=state._processing_history_envelope(snapshot_id)
        objects, revision = state.snapshot_objects_and_revision(snapshot_id)
        refusal_issues: list[str] = []
        task_evidence = {}
        if envelope.get("processing_storage") == "task-v1":
            from src.workflows.formation_task_store_v1 import FormationTaskStore
            task_store = FormationTaskStore(state.workflow_document_store)
            task_evidence = {"input_resolver":lambda ref:task_store.resolve_input(ref,expected_snapshot_id=snapshot_id),"diagnostic_reader":task_store.diagnostic}
        if envelope.get("human_formation_ref"):
            task_evidence["source_reader"] = state._prepared_review_source
        payload = processing_evidence_zip(snapshot_id=snapshot_id, revision=revision,
                                          envelope=envelope, objects=objects,
                                          bindings=state.object_review_bindings(snapshot_id, objects=objects),
                                          refusals=_refusal_records(state, snapshot_id, issues=refusal_issues),
                                          refusal_issues=refusal_issues, **task_evidence)
        filename = re.sub(r"[^A-Za-z0-9_-]", "_", snapshot_id)
        return Response(payload, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{filename}-processing-evidence.zip"',
            "Cache-Control": "no-store",
        })

    @app.get("/inzicht/document/diagnostiek", response_class=JSONResponse)
    def review_processing_diagnostics(request: Request, document: str = "") -> JSONResponse:
        account = _require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        if not snapshot_id:
            raise ConsoleError("unknown_snapshot")
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        envelope=state._processing_history_envelope(snapshot_id)
        objects = state.snapshot_objects(snapshot_id)
        pre_review_blocked = envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED
        processing = state.processing_status(snapshot_id, actor_id=account["account_id"])
        blocker = processing.get("error_code") or processing.get("reason_code") or str(envelope.get("processing_blocker") or "")
        blocker = blocker if blocker in ERROR_COPY else None
        payload = {
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": state.objects_revision(snapshot_id),
            "processing_attempts": envelope.get("processing_attempts", []),
            "processing_recovery": envelope.get("processing_recovery"),
            "processing": processing,
            "diagnostics": processing_diagnostics(objects),
            "pre_review": {
                "blocked": pre_review_blocked,
                "reason_code": blocker if pre_review_blocked else None,
                "message": (ERROR_COPY.get(blocker, "De voorcontrole is geblokkeerd; laat de beheerder de oorzaak onderzoeken.")
                            if pre_review_blocked else "Geen opgeslagen voorcontroleblokkade. Dit is geen bewijs van geslaagde verwerking."),
                "object_count": len(objects),
                "diagnostics_scope": "stored_objects_only",
                "note": "De kandidaattellers beschrijven alleen opgeslagen objecten. Nul kandidaten betekent niet dat de voorcontrole is geslaagd. Nieuwe herstelpogingen bewaren hun uitkomst, veilige foutcode en eventuele validatiereden en verwerkingsreferentie. Historische ontbrekende gegevens worden niet achteraf ingevuld.",
            },
        }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})


    @app.get("/inzicht/document/detaildiagnostiek", response_class=JSONResponse)
    def review_processing_diagnostics_detail(request: Request, document: str = "") -> JSONResponse:
        account = _require(request)
        if "reviewer" not in set(account.get("roles") or []):
            raise ConsoleError("reviewer_role_required")
        snapshot_id = document.strip()
        if not snapshot_id:
            raise ConsoleError("unknown_snapshot")
        envelope = state._envelope(snapshot_id)
        if account["account_id"] not in (envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        objects = state.snapshot_objects(snapshot_id)
        payload = {
            "snapshot_id": snapshot_id,
            "document_id": str(envelope.get("document_id") or ""),
            "title": str(envelope.get("title") or ""),
            "version": str(envelope.get("version") or ""),
            "objects_revision": state.objects_revision(snapshot_id),
            "rows": processing_diagnostic_rows(objects),
        }
        return JSONResponse(payload)


    @app.get("/review/context-section", response_class=HTMLResponse)
    def review_context_section(request: Request, document: str, object: str, task: str = ""):
        from src.review.ko_document_context_ui_v1 import render_source_section
        safe_task = requested_review_task(task)
        return HTMLResponse(render_source_section(state, _require(request), document, object,
            task=safe_task), headers={'Cache-Control': 'no-store'})

    @app.get("/review/bronpassage", response_class=HTMLResponse)
    def review_bronpassage(request: Request, document: str = "", object: str = "", task: str = "") -> str:
        safe_task = requested_review_task(task)
        account = _require(request)
        chosen = document.strip()
        object_id = object.strip()
        if not chosen or not object_id:
            raise ConsoleError("unknown_object")
        opened = state.open_source_passage(
            snapshot_id=chosen, object_id=object_id, include_document=True,
        )
        source_url = html.escape(
            f"/review/brondocument?document={quote(chosen, safe='')}&object={quote(object_id, safe='')}",
            quote=True,
        )
        back_params = {"document": chosen, "object": object_id}
        if safe_task:
            back_params["task"] = safe_task
        back_url = html.escape("/review?" + urlencode(back_params), quote=True)
        passage = html.escape(researcher_visible_prose(opened.get("passage") or ""), quote=True)
        if opened["content_kind"] == "pdf":
            page, _ = parse_page_bbox(opened["locator_value"])
            document_html = (
                f'<p>De PDF opent op pagina {page}. Alle bronfragmenten van de geselecteerde passage zijn gemarkeerd.</p>'
                f'<object data="{source_url}#page={page}" type="application/pdf" '
                'style="width:100%;height:80vh" aria-label="Volledige richtlijn">'
                '<p>De PDF kan hier niet worden weergegeven. Gebruik de downloadlink hieronder.</p>'
                '</object>'
            )
        else:
            try:
                segments = full_document_segments(
                    opened["freeze_bytes"], opened["content_kind"],
                    opened.get("locators") or [{"locator_type": opened["locator_type"], "locator_value": opened["locator_value"]}],
                )
            except OpenOriginalError as exc:
                raise ConsoleError(exc.code) from exc
            found = any(selected and text.strip() for text, selected in segments)
            marked = "".join(
                '<mark class="broncontext-marked">' + html.escape(text, quote=True) + '</mark>'
                if selected else html.escape(text, quote=True)
                for text, selected in segments
            )
            warning = "" if found else (
                '<p class="muted">De geselecteerde passage staat hierboven; '
                'deze kon niet eenduidig in de volledige tekst worden gemarkeerd.</p>'
            )
            document_html = (
                '<p class="muted">Veilige tekstweergave van het volledige brondocument. Afbeeldingen en oorspronkelijke opmaak staan in de download.</p>' + warning + '<div class="full-source-text" style="white-space:pre-wrap">'
                + marked + '</div>'
            )
        return _page(
            f"""
            {_nav(account, "review")}
            <section class="room">
              <h1>Volledige richtlijn</h1>
              <p class="lead">Het vastgelegde origineel dat bij deze bronpassage hoort.</p>
              <article class="object">
                <h2>Geselecteerde bronpassage</h2>
                <p class="bronpassage-prose">{passage}</p>
              </article>
              <section aria-label="Volledig brondocument" data-full-source>
                {document_html}
              </section>
              <p><a class="btn-secondary" href="{source_url}&amp;download=true">Download volledig origineel</a></p>
              <p><a class="btn-secondary" href="{back_url}">Terug naar review</a></p>
            </section>
            """
        )

    @app.get("/review/brondocument")
    def review_brondocument(
        request: Request, document: str = "", object: str = "", download: bool = False,
    ) -> Response:
        _require(request)
        opened = state.open_source_passage(
            snapshot_id=document.strip(), object_id=object.strip(), include_document=True,
        )
        kind = opened["content_kind"]
        # Only PDF is displayed inline. Uploaded HTML is always an attachment;
        # the console displays an escaped, inert text projection instead.
        extension = {"pdf": "pdf", "html": "html", "boom": "json", "json": "json"}.get(kind, "txt")
        inline_pdf = kind == "pdf" and not download
        disposition = "inline" if inline_pdf else "attachment"
        display_bytes = opened["freeze_bytes"]
        if inline_pdf:
            import fitz

            # Highlight every contributing fragment on a disposable display
            # copy; the immutable source and original download are unchanged.
            locators = opened.get("locators") or [{"locator_value": opened["locator_value"]}]
            with fitz.open(stream=display_bytes, filetype="pdf") as pdf:
                for locator in locators:
                    page, bbox = parse_page_bbox(locator["locator_value"])
                    pdf_page = pdf[page - 1]
                    pdf_page.draw_rect(
                        fitz.Rect(bbox), color=(1, 0.55, 0), fill=(1, 1, 0),
                        fill_opacity=0.25, overlay=True,
                    )
                display_bytes = pdf.tobytes()
        return Response(
            display_bytes,
            media_type="application/pdf" if inline_pdf else "application/octet-stream",
            headers={
                "Content-Disposition": f'{disposition}; filename="richtlijn.{extension}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
            },
        )

    async def submitted_review_assessment(request: Request) -> dict[str, Any] | None:
        form = await request.form()
        fields = ('applicable', 'complete', 'placed_correctly')
        if not any(field in form for field in fields):
            return None
        return {'version': 'review-assessment-v1', **{field: form.get(field) or None for field in fields}}

    @app.post("/review")
    def review_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        decision: str = Form(""),
        comment: str = Form(""),
        proposed_correction: str = Form(""),
        confirmed_object_type: str = Form(""),
        recommendation_strength: str = Form(""),
        recommendation_direction: str = Form(""),
        recommendation_strength_level: str = Form(""),
        recommendation_review_action: str = Form(""),
        recommendation_proposal_token: str = Form(""),
        relation_choice: list[str] = Form(default=[]),
        relation_review_ack: str = Form(""),
        suitability: str = Form(""),
        eindoordeel: str = Form(""),
        documentpositie_action: str = Form(""),
        found_under: str = Form(""),
        parent_choice: str = Form(""),
        type_action: str = Form(""),
        proposed_object_type: str = Form(""),
        snapshot_revision: str = Form(""),
        return_task: str = Form(""),
        interaction_id: str = Form(""),
        source_discrepancy: list[str] = Form(default=[]),
        review_ui: str = Form(""),
        review_action: str = Form(""),
        applicable: str = Form(""),
        complete: str = Form(""),
        placed_correctly: str = Form(""),
        evidence_not_applicable: str = Form(""),
        submitted_assessment: dict[str, Any] | None = Depends(submitted_review_assessment),
    ) -> RedirectResponse:
        account = _require(request)
        if review_ui == "compact-v1":
            from src.review.ko_review_page_v1 import handle_compact_review
            return handle_compact_review(state, account, snapshot_id, object_id,
                snapshot_revision, interaction_id, normalize_review_task(return_task), review_action,
                dict(applicable=applicable, complete=complete, placed_correctly=placed_correctly), comment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
                recommendation_action=recommendation_review_action, proposal_token=recommendation_proposal_token,
                semantics_choice=(recommendation_direction, recommendation_strength_level))
        mapped = map_eindoordeel(eindoordeel, decision)
        if eindoordeel == "later_beoordelen" or mapped == "later":
            mapped = "later"
        elif mapped not in {"approve", "revise", "reject"}:
            raise ConsoleError("invalid_review_decision")
        if mapped in {"revise", "reject"} and not comment.strip():
            raise ConsoleError("review_comment_required")
        if (suitability or "").strip() not in SUITABILITY_VALUES:
            raise ConsoleError("suitability_required")
        if not snapshot_revision.strip():
            raise ConsoleError("snapshot_revision_required")
        if type_action == "dit_klopt" and not confirmed_object_type.strip():
            confirmed_object_type = proposed_object_type
        bounded = getattr(state, '_metis_workflow_review_authority', False)
        evidence = None
        if not bounded:
            current_rows = state.snapshot_objects(snapshot_id)
            focal = next(
                (row for row in current_rows if row.get("object_id") == object_id),
                None,
            )
            if focal is None:
                raise ConsoleError("unknown_object")
            review_path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
            bindings = state.object_review_bindings(snapshot_id)
            duty = review_duty_for(
                focal,
                review_path=review_path,
                bindings=bindings, fragments=state.review_source_fragments(snapshot_id)
            )
            evidence = (
                build_review_interaction_evidence(
                    interaction_id=interaction_id,
                    interaction_kind="contextual",
                    reviewer_account_id=str(account["account_id"]),
                    snapshot_id=snapshot_id,
                    review_stage=str((duty or {}).get("stage") or "first_review"),
                    focal=focal,
                    objects=current_rows,
                    review_path=review_path,
                )
                if interaction_id.strip() and mapped != "later"
                else None
            )
        try:
            from src.review.review_passage_read_v1 import resolve_review_revision
            if not bounded:
                snapshot_revision = resolve_review_revision(state, snapshot_id, snapshot_revision.strip())
            state.review_object(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                assessment=submitted_assessment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
                decision=mapped,
                comment=comment,
                proposed_correction=proposed_correction,
                confirmed_object_type=confirmed_object_type.strip() or None,
                recommendation_strength=recommendation_strength.strip() or None,
                recommendation_direction=recommendation_direction.strip() or None,
                recommendation_strength_level=recommendation_strength_level.strip() or None,
                relation_choices=(
                    [relation_choice]
                    if isinstance(relation_choice, str)
                    else list(relation_choice or [])
                ),
                relation_review_ack=relation_review_ack == "1",
                suitability=suitability.strip() or None,
                eindoordeel=eindoordeel.strip() or None,
                documentpositie_action=documentpositie_action.strip() or None,
                found_under=found_under.strip() or None,
                parent_choice=parent_choice.strip() or None,
                type_action=type_action.strip() or None,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
                source_discrepancy=list(source_discrepancy or []),
                **({'_compact_result': True, '_interaction_id': interaction_id} if bounded else {}),
            )
        except ConsoleError as exc:
            semantic_error = exc.code in {
                "recommendation_direction_required",
                "recommendation_strength_confirmation_required",
                "recommendation_direction_evidence_missing",
                "recommendation_strength_evidence_required",
                "recommendation_strength_not_stated_conflict",
                "recommendation_semantics_confirmation_invalid",
            }
            discrepancy_error = exc.code in {
                "source_discrepancy_requires_correction_or_rejection",
                "source_discrepancy_invalid",
                "source_discrepancy_not_applicable",
            }
            if exc.code != SNAPSHOT_OBJECT_WRITE_CONFLICT and not (semantic_error or discrepancy_error):
                raise
            if bounded:
                from src.review.review_command_response_v1 import review_command_error
                return review_command_error(state, account, snapshot_id, object_id,
                    snapshot_revision, normalize_review_task(return_task), {
                        'suitability': suitability, 'documentpositie_action': documentpositie_action,
                        'found_under': found_under, 'parent_choice': parent_choice,
                        'type_action': type_action, 'confirmed_object_type': confirmed_object_type,
                        'recommendation_strength': recommendation_strength,
                        'recommendation_direction': recommendation_direction,
                        'recommendation_strength_level': recommendation_strength_level,
                        'relation_choice': list(relation_choice or []), 'relation_review_ack': relation_review_ack,
                        'validation_error': exc.code if semantic_error else '',
                        'discrepancy_error': exc.code if discrepancy_error else '',
                        'source_discrepancy': list(source_discrepancy or []), 'eindoordeel': eindoordeel,
                        'decision': decision, 'comment': comment, 'proposed_correction': proposed_correction,
                        'proposed_object_type': proposed_object_type,
                    }, exc, render_review_card=_render_review_card)
            # Render the same object set and revision that we compare here. A
            # second read could silently replace the posted revision after a
            # semantic validation error, hiding another reviewer's change.
            review_snapshot = state.snapshot_objects_and_revision(snapshot_id)
            if snapshot_revision.strip() and snapshot_revision.strip() != review_snapshot[1]:
                semantic_error = discrepancy_error = False
            input_error = semantic_error or discrepancy_error
            if not input_error:
                state.refresh_objects_expected_revision(snapshot_id, review_snapshot[1])
            return HTMLResponse(
                _render_review_room(
                    state,
                    account,
                    snapshot_id,
                    object_id,
                    task=return_task,
                    draft={
                        "suitability": suitability,
                        "documentpositie_action": documentpositie_action,
                        "found_under": found_under,
                        "parent_choice": parent_choice,
                        "type_action": type_action,
                        "confirmed_object_type": confirmed_object_type,
                        "recommendation_strength": recommendation_strength,
                        "recommendation_direction": recommendation_direction,
                        "recommendation_strength_level": recommendation_strength_level,
                        "relation_choice": ([relation_choice] if isinstance(relation_choice, str) else list(relation_choice or [])),
                        "relation_review_ack": relation_review_ack,
                        "validation_error": exc.code if semantic_error else "",
                        "discrepancy_error": exc.code if discrepancy_error else "",
                        "source_discrepancy": list(source_discrepancy or []),
                        "eindoordeel": eindoordeel,
                        "decision": decision,
                        "comment": comment,
                        "proposed_correction": proposed_correction,
                        "proposed_object_type": proposed_object_type,
                    },
                    conflict=not input_error,
                    snapshot=review_snapshot,
                ),
                status_code=400 if input_error else 409,
            )
        from src.review.ko_receipt_ui_v1 import receipt_location
        def saved_location(location):
            return receipt_location(location, interaction_id if mapped != 'later' else '', object_id)
        if bounded:
            params = {'document': snapshot_id, 'after': object_id}
            if safe_task := normalize_review_task(return_task):
                params['task'] = safe_task
            return RedirectResponse(saved_location('/review?' + urlencode(params)), status_code=303)
        if mapped == "revise" and proposed_correction.strip():
            state.correct_object(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                patch={
                    "reason": comment or "reviewer correction",
                    "operations": [{"op": "set", "path": "content.clean_text", "value": proposed_correction.strip()}],
                },
            )
        safe_task = normalize_review_task(return_task)
        if safe_task in {"contextual", "structure", "batch", "second_review"}:
            current = state.snapshot_objects(snapshot_id)
            path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
            bindings = state.object_review_bindings(snapshot_id)
            nxt = next(
                (
                    str(row.get("object_id") or "")
                    for row in current
                    if str(row.get("object_id") or "") != object_id
                    and (
                        route := reviewer_route_for(
                            row,
                            review_path=path,
                            reviewer_id=str(account.get("account_id") or ""),
                            bindings=bindings, fragments=state.review_source_fragments(snapshot_id)
                        )
                    )
                    and route.get("actionable")
                    and route.get("canonical_task") == safe_task
                ),
                "",
            )
            if nxt:
                return RedirectResponse(
                    saved_location(_review_location(
                        state,
                        snapshot_id,
                        nxt,
                        task=safe_task,
                    )),
                    status_code=303,
                )
            return RedirectResponse(
                saved_location(_review_location(state, snapshot_id)),
                status_code=303,
            )
        if not safe_task:
            nxt = state.next_review_object_id(snapshot_id, object_id)
            if nxt:
                return RedirectResponse(
                    saved_location(_review_location(state, snapshot_id, nxt)),
                    status_code=303,
                )
        return RedirectResponse(
            saved_location(_review_location(state, snapshot_id, task=safe_task)),
            status_code=303,
        )

    @app.post("/review/source-exclusions")
    def review_source_exclusions(request: Request, snapshot_id: str = Form(...),
            source_object_ids: list[str] = Form(default=[]), reason: str = Form(""),
            command_id: str = Form(""), snapshot_revision: str = Form(""),
            source_checked: str = Form("")) -> Response:
        account = _require(request)
        require_decision_tree(state._envelope(snapshot_id))
        if source_checked != "1":
            raise ConsoleError("source_context_check_required")
        from src.review.source_context_commands_v1 import confirm_source_exclusions
        confirm_source_exclusions(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            source_object_ids=source_object_ids, reason=reason, command_id=command_id,
            expected_revision=snapshot_revision)
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id, 'task': 'disposition'}), status_code=303)

    @app.post("/review/source-group")
    def review_source_group(request: Request, snapshot_id: str = Form(...),
            section_path: list[str] = Form(default=[]), group_reason: str = Form(""),
            shown_object_ids: list[str] = Form(default=[]),
            source_object_ids: list[str] = Form(default=[]), members_hash: str = Form(""),
            reason: str = Form(""), command_id: str = Form(""), snapshot_revision: str = Form(""),
            source_checked: str = Form("")) -> Response:
        account = _require(request)
        require_decision_tree(state._envelope(snapshot_id))
        if source_checked != "1":
            raise ConsoleError("source_context_check_required")
        from src.review.source_context_commands_v1 import confirm_source_group
        confirm_source_group(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            section_path=section_path, group_reason=group_reason, shown_object_ids=shown_object_ids,
            source_object_ids=source_object_ids,
            members_hash=members_hash, reason=reason, command_id=command_id, expected_revision=snapshot_revision)
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id, 'task': 'disposition'}), status_code=303)

    @app.post("/review/source-group/reset")
    def review_source_group_reset(request: Request, snapshot_id: str = Form(...),
            group_command_id: str = Form(""), reason: str = Form(""), command_id: str = Form(""),
            snapshot_revision: str = Form("")) -> Response:
        account = _require(request)
        require_decision_tree(state._envelope(snapshot_id))
        from src.review.source_context_commands_v1 import reset_source_group
        reset_source_group(state, actor_id=account["account_id"], snapshot_id=snapshot_id,
            group_command_id=group_command_id, reason=reason, command_id=command_id,
            expected_revision=snapshot_revision)
        return RedirectResponse('/source-selection?' + urlencode({'document': snapshot_id, 'task': 'disposition'}), status_code=303)

    @app.post("/review/headings/batch-confirm")
    def review_headings_batch_confirm(
        request: Request,
        snapshot_id: str = Form(...),
        object_ids: list[str] = Form(default=[]),
        snapshot_revision: str = Form(""),
        interaction_id: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        if review_path_for_klasse(state._envelope(snapshot_id)["class"]) != "boom":
            raise HTTPException(status_code=404)
        raw = [object_ids] if isinstance(object_ids, str) else list(object_ids or [])
        try:
            documents = getattr(state, 'workflow_document_store', None)
            current_rows = (documents.review_command_current_heads(snapshot_id, raw)
                            if documents is not None else state.snapshot_objects(snapshot_id))
            by_id = {
                str(row.get("object_id") or ""): row
                for row in current_rows
            }
            members = [by_id[oid] for oid in raw if oid in by_id]
            evidence = (
                build_review_interaction_evidence(
                    interaction_id=interaction_id,
                    interaction_kind="structure",
                    reviewer_account_id=str(account["account_id"]),
                    snapshot_id=snapshot_id,
                    review_stage="first_review",
                    members=members,
                )
                if interaction_id.strip()
                else None
            )
            confirm_heading_batch(
                state,
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_ids=raw,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
            )
        except ConsoleError as exc:
            if exc.code != SNAPSHOT_OBJECT_WRITE_CONFLICT:
                raise
            return HTMLResponse(
                _render_review_room(
                    state,
                    account,
                    html.escape(snapshot_id, quote=True),
                    task="structure",
                    conflict=True,
                ),
                status_code=409,
            )
        return RedirectResponse(_review_location(state, snapshot_id, task="structure"), status_code=303)

    @app.post("/review/relations")
    def review_relations_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        relation: list[str] = Form(default=[]),
        parent_choice: str = Form(default=""),
        snapshot_revision: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        raw = [relation] if isinstance(relation, str) else list(relation or [])
        rows = []
        for item in raw:
            rel_type, sep, target = item.partition(":")
            if not sep or not rel_type or not target:
                raise ConsoleError("unknown_relation_type")
            rows.append({"relation_type": rel_type, "target_object_id": target})
        chosen_parent = (parent_choice or "").strip()
        if chosen_parent and chosen_parent != object_id:
            already = any(
                row.get("relation_type") == "child" and row.get("target_object_id") == chosen_parent
                for row in rows
            )
            if not already:
                rows.append({"relation_type": "child", "target_object_id": chosen_parent})
        state.confirm_relations(
            actor_id=account["account_id"],
            snapshot_id=snapshot_id,
            object_id=object_id,
            relations=rows,
            expected_revision=snapshot_revision.strip() or None,
        )
        return RedirectResponse(_review_location(state, snapshot_id, object_id), status_code=303)

    @app.post("/review/second-review")
    def second_review_post(
        request: Request,
        snapshot_id: str = Form(...),
        object_id: str = Form(...),
        snapshot_revision: str = Form(""),
        action: str = Form(""),
        comment: str = Form(""),
        interaction_id: str = Form(""),
        review_ui: str = Form(""),
        review_action: str = Form(""),
        applicable: str = Form(""),
        complete: str = Form(""),
        placed_correctly: str = Form(""),
        evidence_not_applicable: str = Form(""),
        submitted_assessment: dict[str, Any] | None = Depends(submitted_review_assessment),
    ) -> RedirectResponse:
        account = _require(request)
        if review_ui == "compact-v1":
            from src.review.ko_review_page_v1 import handle_compact_review
            return handle_compact_review(state, account, snapshot_id, object_id,
                snapshot_revision, interaction_id, 'second_review', review_action,
                dict(applicable=applicable, complete=complete, placed_correctly=placed_correctly), comment, second=True,
                evidence_not_applicable=evidence_not_applicable == 'yes')
        if not snapshot_revision.strip():
            raise ConsoleError("snapshot_revision_required")
        from src.review.review_passage_read_v1 import resolve_review_revision
        snapshot_revision = resolve_review_revision(state, snapshot_id, snapshot_revision.strip())
        current_rows = state.snapshot_objects(snapshot_id)
        focal = next(
            (row for row in current_rows if row.get("object_id") == object_id),
            None,
        )
        if focal is None:
            raise ConsoleError("unknown_object")
        review_path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
        evidence = (
            build_review_interaction_evidence(
                interaction_id=interaction_id,
                interaction_kind="second_review",
                reviewer_account_id=str(account["account_id"]),
                snapshot_id=snapshot_id,
                review_stage="second_review",
                focal=focal,
                objects=current_rows,
                review_path=review_path,
            )
            if interaction_id.strip()
            else None
        )
        if action == "approve":
            state.approve_second_review(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
                assessment=submitted_assessment,
                evidence_not_applicable=evidence_not_applicable == 'yes',
            )
        elif action == "revise":
            if not comment.strip():
                raise ConsoleError("review_comment_required")
            state.review_object(
                actor_id=account["account_id"],
                snapshot_id=snapshot_id,
                object_id=object_id,
                decision="revise",
                comment=comment.strip(),
                expected_revision=snapshot_revision.strip() or None,
                interaction_evidence=evidence,
            )
        else:
            raise ConsoleError("invalid_review_decision")

        current = state.snapshot_objects(snapshot_id)
        review_path = review_path_for_klasse(state._envelope(snapshot_id)["class"])
        bindings = state.object_review_bindings(snapshot_id)
        nxt = next(
            (
                str(row.get("object_id") or "")
                for row in current
                if str(row.get("object_id") or "") != object_id
                and (
                    route := reviewer_route_for(
                        row,
                        review_path=review_path,
                        reviewer_id=str(account.get("account_id") or ""),
                        bindings=bindings, fragments=state.review_source_fragments(snapshot_id)
                    )
                )
                and route.get("actionable")
                and route.get("canonical_task") == "second_review"
            ),
            "",
        )
        from src.review.ko_receipt_ui_v1 import receipt_location
        if nxt:
            return RedirectResponse(
                receipt_location(_review_location(state, snapshot_id, nxt, task="second_review"), interaction_id, object_id),
                status_code=303,
            )
        return RedirectResponse(
            receipt_location(_review_location(state, snapshot_id), interaction_id, object_id),
            status_code=303,
        )


    @app.post("/publish/document-release")
    def publish_document_release(
        request: Request,
        snapshot_id: str = Form(...),
        publish_confirmed: str = Form(""),
        expected_document_revision: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        if publish_confirmed != "yes":
            raise ConsoleError("publish_confirmation_required")
        with diagnostic_phase("publish_commit"):
            kwargs = {"expected_document_revision": expected_document_revision} if expected_document_revision else {}
            result = state.publish(actor_id=account["account_id"], snapshot_id=snapshot_id, **kwargs)
        if result.get("status") != "PASS":
            blockers = result.get("blockers") or ["object_tuple_required"]
            raise ConsoleError(str(blockers[0]))
        return RedirectResponse("/publish?published=yes", status_code=303)

    @app.get("/accounts", response_class=HTMLResponse)
    def accounts_get(request: Request) -> str:
        account = _require(request)
        rows = []
        access_rows = entra.access_rows() if entra is not None else {}
        for public in sorted(state.list_accounts(), key=lambda item: item["username"]):
            role_boxes = "".join(
                f'<label class="choice"><input type="checkbox" name="roles" value="{name}"'
                f'{" checked" if name in public["roles"] else ""}> {name}</label>'
                for name in ("researcher", "reviewer", "publisher")
            )
            role_form = ""
            if "publisher" in account["roles"] and entra is None:
                role_form = f"""
                  <form method="post" action="/accounts/roles">
                    <input type="hidden" name="account_id" value="{_esc(public["account_id"])}">
                    <fieldset class="account-roles">
                      <legend>Rollen</legend>
                      <div class="choice-row">{role_boxes}</div>
                    </fieldset>
                    <button class="btn-secondary" type="submit">Rollen wijzigen</button>
                  </form>
                """
            if entra is not None:
                blocked = access_rows.get(public["account_id"], True)
                role_form = '<p>' + ('Geblokkeerd in Metis' if blocked else 'Microsoft-aanmelding vereist') + '</p>'
                if "publisher" in account["roles"] and public["account_id"] != account["account_id"]:
                    role_form += f"""<form method="post" action="/accounts/access">
                    <input type="hidden" name="account_id" value="{_esc(public['account_id'])}">
                    <input type="hidden" name="blocked" value="{'false' if blocked else 'true'}">
                    <button class="btn-secondary" type="submit">{'Blokkering opheffen' if blocked else 'Toegang direct blokkeren'}</button></form>"""
            if public.get("retirement"):
                role_form = '<p><b>Historisch account — aanmelden uitgeschakeld</b></p><p>Behouden voor eerdere beoordelingen en auditgegevens. Niet beschikbaar voor nieuwe reviewertoewijzingen.</p>'
            rows.append(
                f"""
                <article class="doc-card">
                  <p class="doc-title">{_esc(public["display_name"])}</p>
                  <p class="meta">
                    <span>{"Microsoft-werkaccount" if entra is not None else "gebruikersnaam " + _esc(public["username"])}</span>
                    <span>rollen <b>{", ".join(_esc(r) for r in public["roles"])}</b></span>
                  </p>
                  {role_form}
                </article>
                """
            )
        form = ""
        if "publisher" in account["roles"] and entra is None:
            form = """
              <form method="post" action="/accounts" class="account-new">
                <div class="sections">
                  <div class="section">
                    <h3>Nieuwe gebruiker</h3>
                    <label for="username">Gebruikersnaam</label>
                    <input id="username" name="username" required>
                    <label for="display_name">Weergavenaam</label>
                    <input id="display_name" name="display_name" required>
                    <label for="password">Wachtwoord</label>
                    <input id="password" type="password" name="password" required>
                    <label for="roles">Rol</label>
                    <select id="roles" name="roles">
                      <option value="researcher">researcher</option>
                      <option value="reviewer">reviewer</option>
                      <option value="publisher">publisher</option>
                    </select>
                    <button class="btn-primary" type="submit">Gebruiker aanmaken</button>
                  </div>
                </div>
              </form>
            """
        account_lead = (
            "Toegang en rollen worden toegekend in Microsoft Entra. Gebruikers verschijnen hier na hun eerste aanmelding. "
            "Een blokkering in Metis beëindigt hun toegang direct; opheffen geeft alleen toegang als Microsoft die nog toestaat. "
            "Rollen hieronder zijn laatst gecontroleerd bij aanmelding; Microsoft-toegang wordt na maximaal vijf minuten opnieuw gecontroleerd."
            if entra is not None else "Interne gebruikers. Alleen een publisher maakt accounts en wijzigt rollen."
        )
        return _page(
            f"""
            {_nav(account, "accounts")}
            <section class="room">
              <h1>Accounts</h1>
              <p class="lead">{account_lead}</p>
              {form}
              <div class="doc-list">{"".join(rows) or '<p class="muted">Nog geen accounts.</p>'}</div>
            </section>
            """
        )

    @app.post("/accounts", response_class=HTMLResponse)
    def accounts_post(
        request: Request,
        username: str = Form(...),
        display_name: str = Form(...),
        password: str = Form(...),
        roles: str = Form(...),
    ) -> HTMLResponse:
        account = _require(request)
        state.create_managed_account(
            actor_id=account["account_id"],
            username=username,
            display_name=display_name,
            password=password,
            roles=[item.strip() for item in roles.split(",") if item.strip()],
        )
        return RedirectResponse("/accounts", status_code=303)

    @app.post("/accounts/roles")
    def accounts_roles_post(
        request: Request,
        account_id: str = Form(...),
        roles: list[str] = Form(default=[]),
    ) -> RedirectResponse:
        account = _require(request)
        chosen: list[str] = []
        if isinstance(roles, str):
            chosen = [roles]
        elif roles:
            chosen = list(roles)
        if not chosen:
            raise ConsoleError("unknown_role")
        state.assign_roles(
            actor_id=account["account_id"],
            account_id=account_id,
            roles=chosen,
        )
        return RedirectResponse("/accounts", status_code=303)

    from src.request_diagnostics_v1 import deployed_commit as _deployed_commit

    @app.get("/health")
    def health() -> dict[str, Any]:
        from src.console_release_v1 import console_release
        return {
            "status": "ok",
            "service": "operations-console",
            "version": SERVICE_VERSION,
            "product_version": console_release()["version"],
            "deployed_commit": _deployed_commit() or "not_recorded",
            "product_api": False,
            "chat_room": False,
            "nurse_frontend": False,
        }

    from src.settings.quality_metrics_app_v1 import install_quality_routes
    from src.settings.insight_v1 import insight_tabs
    install_quality_routes(app, state, _require, _page, nav=_nav, tabs=insight_tabs)
    from src.review.decision_review_ui_v1 import install_decision_review_routes
    install_decision_review_routes(app, state, _require, _page)
    from src.review.review_participation_ui_v1 import install_routes as install_participation_routes
    install_participation_routes(app, state, _require, _page)
    return app
