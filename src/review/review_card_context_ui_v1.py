"""Source context, decision paths and knowledge details shared by both review cards."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from src.console_presentation_v1 import RELATION_LABELS, _esc, _object_type_label
from src.operations_console_v1 import OperationsConsole, review_row_status
from src.review.review_cockpit_v1 import knowledge_review_projection
from src.review.review_context_v1 import (
    AUTHORITY_CONFIRMED, DIRECTION_OUTGOING, RESOLUTION_CURRENT, RESOLUTION_MISSING,
    RESOLUTION_VERSION_MISMATCH, review_context,
)
from src.review.review_task_v1 import normalize_review_task
from src.vorming.decision_graph_v1 import ordered_paths, publication_issues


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


def _decision_paths_html(console: OperationsConsole, snapshot_id: str, obj: dict[str, Any], objects: list[dict[str, Any]]) -> str:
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
