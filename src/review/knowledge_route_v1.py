"""#1067 part C: the route of a knowledge object from annotation, shown the same way on every workplace.

One line names the milestones and marks where the object is; one sentence says what happens next and who acts.
It is orientation only: it adds no step, question or button, and it derives everything from state the page
already holds. The second review appears only when it applies.
"""
from __future__ import annotations

from html import escape

from src.review.knowledge_object_state_v1 import (
    AFGEWEZEN, GEPUBLICEERD, GOEDGEKEURD, INGETROKKEN, TWEEDE_REVIEW, VERVANGEN,
)

MILESTONES = (
    ('ingest', 'Inleveren'),
    ('annotate', 'Annoteren'),
    ('check', 'Documentcontrole'),
    ('build', 'Bouwen'),
    ('review', 'Review'),
    ('second_review', 'Tweede review'),
    ('publish', 'Publicatie'),
)


def route_html(current: str, next_step: str, *, second_review: bool, guideline: bool = False) -> str:
    """Render the milestones with ``current`` marked and the next step underneath."""
    shown = [(key, label) for key, label in MILESTONES if key != 'second_review' or second_review]
    if guideline:
        shown = [(key, 'Selectie' if key == 'check' else label) for key, label in shown]
    keys = [key for key, _label in shown]
    if current not in keys:
        raise ValueError('unknown_route_milestone')
    position = keys.index(current)
    items = []
    for index, (key, label) in enumerate(shown):
        if index < position:
            items.append('<li data-route-done>' + label + '</li>')
        elif index == position:
            items.append('<li aria-current="step">' + label + '</li>')
        else:
            items.append('<li>' + label + '</li>')
    return ('<nav class="ko-route" aria-label="Route van het kennisobject" data-route="' + current + '">'
            '<ol>' + ''.join(items) + '</ol><p class="ko-route-next">' + escape(next_step) + '</p></nav>')


def build_is_current(entries, bindings) -> bool:
    """A successful build still describes the document: every statement is ready and built, none awaits a rebuild."""
    if any(binding.get('pending') for binding in bindings.values()):
        return False
    # Source text that is no statement (a disposition) is accounted for but never becomes an object.
    return all(entry.get('status') == 'ready' and (entry.get('disposition') or entry.get('annotation_id') in bindings)
               for entry in entries if entry.get('status') != 'withdrawn')


def annotation_build_phase(state) -> str:
    phase = (state.get('current_build') or {}).get('state', '')
    if phase != 'succeeded':
        return phase
    # Documentcontrole verifies all bindings. The windowed reader verifies the sealed generation.
    current = state.get('already_built', state.get('build_is_current'))
    if current is None:
        current = build_is_current(state['entries'], state['object_bindings'])
    return phase if current else ''


def annotation_route(*, checking: bool, second_review: bool, finalized: str = '', round_open: bool = False,
                     guideline: bool = False) -> str:
    """The annotation card and the document check. ``finalized`` is the build state after closing, if any."""
    if finalized == 'running':
        return route_html('build', 'Hierna: Metis bouwt de kennisobjecten. Daarna gaan ze naar de review.',
                          second_review=second_review, guideline=guideline)
    if finalized == 'succeeded':
        return route_html('review', 'Hierna: de reviewer beoordeelt elk kennisobject.', second_review=second_review, guideline=guideline)
    if guideline:
        if checking:
            return route_html('check', 'Bekijk de geselecteerde uitspraken en ga door met bouwen.',
                              second_review=second_review, guideline=True)
        next_step = ('Open het selectieoverzicht om verder te gaan.' if round_open else
                     'Kies ‘Annoteren afronden en controleren’ om de geselecteerde uitspraken te bekijken.')
        return route_html('annotate', next_step, second_review=second_review, guideline=True)
    if checking:
        return route_html('check', 'Gebruik ‘Afronden en bouwen’ zodra de documentcontrole gereed is.',
                          second_review=second_review, guideline=guideline)
    next_step = ('Open Documentcontrole om de bestaande controle te hervatten.' if round_open else
                 'Kies ‘Ik ben klaar met dit document’ om de documentcontrole te openen.')
    return route_html('annotate', next_step, second_review=second_review, guideline=guideline)


def review_route(state: str | None, *, stage_second: bool, required_second: bool, rebuilding: str = '',
                 second_pending: bool = False) -> str:
    """The review card of a knowledge object from annotation."""
    second = required_second or stage_second or state == TWEEDE_REVIEW
    if rebuilding == 'building':
        return route_html('build', 'Hierna: de nieuwe versie komt terug in de review. Deze pagina ververst vanzelf.',
                          second_review=second)
    if rebuilding:
        return route_html('build', 'Rond Documentcontrole af met ‘Afronden en bouwen’. '
                          'Tot de bouw slaagt is goedkeuren geblokkeerd.',
                          second_review=second)
    if state == GEPUBLICEERD:
        return route_html('publish', 'Dit kennisobject is gepubliceerd.', second_review=second)
    if state == AFGEWEZEN:
        return route_html('second_review' if stage_second and second else 'review',
                          'Afgewezen: dit kennisobject wordt niet gepubliceerd. '
                          'Een correctie in de kaart maakt een nieuwe versie.', second_review=second)
    if state == VERVANGEN:
        return route_html('publish', 'Vervangen: een nieuwere versie van dit kennisobject volgt de route.',
                          second_review=second)
    if state == INGETROKKEN:
        return route_html('publish', 'Ingetrokken: dit kennisobject wordt niet meer uitgeleverd.',
                          second_review=second)
    if state == GOEDGEKEURD and second_pending:
        # Approved once, but the four-eyes review still needs its second approval before publication.
        return route_html('second_review', 'Hierna: een tweede reviewer beoordeelt deze versie.', second_review=True)
    if state == GOEDGEKEURD:
        return route_html('publish', 'Hierna: de uitgever controleert of het document gepubliceerd kan worden.',
                          second_review=second)
    if stage_second or state == TWEEDE_REVIEW:
        return route_html('second_review', 'Hierna: na goedkeuren is dit kennisobject klaar voor publicatie.',
                          second_review=True)
    if required_second:
        return route_html('review', 'Hierna: na goedkeuren beoordeelt een tweede reviewer deze versie.',
                          second_review=True)
    return route_html('review', 'Hierna: na goedkeuren is dit kennisobject klaar voor publicatie.',
                      second_review=False)
