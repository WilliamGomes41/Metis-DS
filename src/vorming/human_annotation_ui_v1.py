"""Source-first annotation workplace; every saved choice is server-confirmed."""
from html import escape
import json
from pathlib import Path
import re
from uuid import uuid4
import asyncio
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

from fastapi import Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from src.console_error import ConsoleError
from src.vorming.annotation_task_bindings import MESSAGES as TASK_MESSAGES
from src.vorming.annotation_build_results_ui_v1 import build_results
from src.vorming.annotation_editor_source_routes import QUESTION_ROW, editor_attributes, guideline_panel, install_source_routes
from src.vorming.annotation_editor_styles import EDITOR_STYLE
from src.vorming.human_annotation_scripts import install_annotation_scripts
from src.vorming import annotation_document_check_v1 as document_check, annotation_section_coverage_v1 as section_coverage
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import human_annotation_recovery_v1 as recovery, human_annotation_v1 as domain
from src.vorming.human_annotation_contract_v1 import HISTORICAL_DECISION, HISTORICAL_NEUTRAL, historical_finding
from src.vorming.source_accountability_v1 import ROLES as SOURCE_ROLES

PREPARATION_PHASES = {
    'annotation_source_pending': 'Wachten op beschikbare verwerkingsruimte.',
    'annotation_source_extract': 'De bron wordt uitgelezen. Bij PDF controleren we ook de pagina-indeling en tabellen.',
    'annotation_source_check': 'De brontekst en selectieposities worden gecontroleerd.',
}
BUILD_STEPS = ('Invoer vastleggen', 'Bron en annotaties verifiëren',
               'Kennisobjecten vormen en toetsen', 'Resultaat opslaan en Review voorbereiden')


def preparation_message(phase):
    return PREPARATION_PHASES.get(phase, 'De bron wordt voorbereid.')


LABELS = {'core':'Kernuitspraak','population':'Doelgroep','context':'Context','condition':'Voorwaarde',
    'exception':'Uitzondering','explanation':'Toelichting','evidence':'Onderbouwing',
    'actor':'Uitvoerder','scope':'Toepassingssituatie','timing':'Tijdstip of periode',
    'list_introduction':'Inleiding bij een lijst','row_header':'Rijkop','column_header':'Kolomkop'}
TYPES = {'recommendation':'Aanbeveling','definition':'Definitie','explanation':'Toelichting','condition':'Voorwaarde','exception':'Uitzondering','factual_finding':'Kennisbevinding'}
FIELD_LABELS={'subject_span':'Over wie of wat gaat de uitspraak?','predicate_span':'Wat wordt daarover gezegd?',
    'recommended_action':'Welke handeling wordt aanbevolen?','action_object_or_goal':'Waarop is de handeling gericht?',
    'defined_term':'Welk begrip wordt gedefinieerd?','definiens_span':'Wat is de definitie?',
    'condition_target':'Waarvoor geldt deze voorwaarde?','exception_target':'Waarop is dit een uitzondering?',
    'supported_object':'Welke uitspraak wordt toegelicht?',
    'actor_span':'Wie voert de handeling uit?','target_group_span':'Voor welke doelgroep?',
    'scope_span':'In welke situatie geldt dit?','condition_span':'Welke voorwaarde hoort erbij?'}
SOURCE_LABELS={'document_metadata':'Documentgegevens','page_furniture':'Kop- of voettekst',
    'navigation':'Navigatie','document_structure':'Kop of documentstructuur',
    'unformed_meaning':'Nog niet tot een uitspraak gevormd','uncertain_source_role':'Bronfunctie nog onzeker'}
ERRORS = {**TASK_MESSAGES,
    'annotation_finding_incomplete':'Wijs de volledige bevinding aan als Uitspraak, inclusief de onzekerheid uit de bron.',
    HISTORICAL_NEUTRAL:'Deze annotatie heeft een oud opslagformaat. Controleer de selectie en sla de kaart op; Metis zet haar dan om.',
    HISTORICAL_DECISION:'Deze annotatie is opgeslagen in een eerder formaat. Je kunt haar op de annotatiewerkplek bekijken. Omzetten is nodig voordat je haar kunt wijzigen of het document kunt afsluiten.',
    'annotation_core_duplicate':'Deze kernbereiken horen al bij een andere annotatie. Verwijder het dubbele kernbereik of wijs andere kernbereiken aan om dit concept te bewaren. De oorspronkelijke annotatie blijft bewaard.',
    'annotation_objects_stale':'De objectversie of beoordeling is gewijzigd. Open de opgeslagen annotatie opnieuw; je huidige aanwijzingen blijven hier zichtbaar.',
    'annotation_revision_storage_not_ready':'Broncorrecties kunnen nog niet worden opgeslagen. Laat de beheerder de annotatieopslag bijwerken; de huidige versie blijft bewaard.',
    'annotation_replacement_required':'Een opgebouwd kennisobject kan niet zo worden teruggenomen of vervangen. Behoud deze annotatie en gebruik de expliciete opvolgerroute.',
    'annotation_identity_conflict':'Deze selectie botst met de identiteit van een eerder opgebouwd kennisobject. Pas de oorspronkelijke annotatie aan; maak hiervoor geen nieuwe annotatie.',
    'annotation_overview_stale':'De opgeslagen keuzes of documentgegevens zijn gewijzigd. Open Documentcontrole opnieuw voordat je afsluit.',
    'annotation_document_incomplete':'Er ontbreken nog keuzes of er is nog bronmateriaal niet verantwoord. Open Documentcontrole.',
    'annotation_build_storage_not_ready':'Het document kan nog niet worden afgesloten. De beheerder moet de annotatieopslag eerst bijwerken. Je opgeslagen annotaties blijven bewaard.',
    'annotation_seal_stale':'De bronkeuzes of documentgegevens zijn gewijzigd. Controleer de actuele generatie in Documentcontrole en sluit die af.',
    'processing_attempt_in_progress':'Er loopt al een bouwopdracht voor dit document. Open de opgeslagen bouwopdracht.',
    'annotation_input_storage_not_ready':'Annotaties kunnen nog niet worden opgeslagen. De beheerder moet de annotatieopslag eerst bijwerken. Je aanwijzingen blijven hier zichtbaar.',
    'annotation_write_conflict':'Een andere wijziging is al opgeslagen. Open de opgeslagen versie opnieuw; je huidige aanwijzingen blijven hier zichtbaar.',
    'annotation_suggestion_stale':'De gedeelde passage is gewijzigd. Vergelijk je kaart met de opgeslagen versie en kies de actuele passage.',
    'annotation_command_conflict':'Dit verzoek is al gebruikt met andere keuzes. Open de opgeslagen versie opnieuw.',
    'annotation_anchor_mismatch':'De geselecteerde tekst past niet bij deze bronpositie. Open de bron opnieuw en wijs het bereik opnieuw aan.',
    'annotation_grapheme_boundary_invalid':'De selectie knipt een samengesteld teken door. Selecteer het volledige teken.',
    'annotation_representation_stale':'De bronversie wijkt af. Hervat de oorspronkelijke werkversie; oude selecties worden niet verplaatst.',
    'annotation_evidence_required':'Er is onderbouwing gekoppeld én vastgelegd dat die niet van toepassing is. Kies één van beide.',
    'annotation_definition_incomplete':'Voeg het begrip en de volledige omschrijving toe als Uitspraak.',
    'annotation_core_required':'Wijs een kernuitspraak aan en kies het type voordat je deze selectie gereed meldt.',
    'annotation_pending_range':'Er staat nog een aanwijzing klaar. Voeg die toe aan de annotatie of neem haar terug.',
    'annotation_evidence_function_required':'Kies bij onderbouwing of deze de uitspraak onderbouwt of verklaart.',
    'annotation_source_owned':'Deze bron wordt door een researcher geannoteerd. Hervat de annotaties.',
    'annotation_client_contract_stale':'Dit formulier mist nieuw opgeslagen onderdelen. Open de opgeslagen annotatie opnieuw; er is niets overschreven.',
    'annotation_source_disposition_invalid':'Kies een bronfunctie voor dit bronstuk. Voor een uitspraak gebruik je een eigen annotatie met het passende type.',
    'annotation_source_disposition_unresolved':'Dit bronstuk is nog niet afgehandeld. Kies een vastgestelde bronfunctie en wijs de bijbehorende bronbereiken aan.',
    'source_bound_fields_invalid':'De onderdelen van de uitspraak zijn niet volledig aangeleverd. Open de annotatie opnieuw.',
    'source_bound_field_invalid':'Wijs voor dit onderdeel de exacte brontekst aan.',
    'recommendation_strength_label_not_applicable':'Dit sterktelabel hoort niet bij deze uitspraak. Haal het label weg of wijs het bijbehorende label aan.',
    'recommendation_strength_evidence_conflict':'De bron geeft strijdige sterktelabels bij deze uitspraak. Controleer de selectie.',
    'recommendation_strength_label_cross_section':'Dit label staat in een ander brononderdeel. Kies het label bij deze uitspraak.',
    'recommendation_semantics_invalid':'Controleer de richting en sterkte bij deze aanbeveling en wijs het bijbehorende bronbewijs aan.',
    'annotation_context_proposal_open':'Metis stelt tekst voor die bij deze uitspraak hoort. Voeg het voorstel in de kaart toe met + of wijs het af met −.',
    'annotation_declined_context_invalid':'Een afgewezen voorstel past niet bij deze bron. Open de opgeslagen annotatie opnieuw.',
}
# A point without its own sentence still offers the one action that always works in the card.
UNKNOWN_FINDING = 'Metis kan deze uitspraak zo niet vastleggen. Haal haar weg met − en selecteer haar opnieuw in de bron.'
FINDINGS = {**ERRORS,
    # #1067: every point the card can still show says what is wrong and what to do, in the card.
    'context_necessary_unresolved':'Er is tekst als noodzakelijk voor de betekenis aangemerkt die niet meer gekoppeld is. Selecteer de tekst in de bron en kies Aanvullende context.',
    'recommendation_evidence_missing':'Sla de uitspraak opnieuw op; de aanbeveling moet zelf als uitspraak zijn vastgelegd.',
    'type_evidence_missing':'Sla de uitspraak opnieuw op; de uitspraak moet zelf als bewijs voor haar soort zijn vastgelegd.',
    'recommendation_core_omits_source':'De uitspraak laat woorden uit de bron weg. Haal haar weg met − en selecteer de hele zin opnieuw.',
    'recommendation_core_field_mismatch':'Een onderdeel van de aanbeveling past niet bij de geselecteerde tekst. Haal de uitspraak weg met − en selecteer haar opnieuw.',
    'source_fidelity_failure':'De vastgelegde tekst komt niet letterlijk overeen met de bron. Haal de uitspraak weg met − en selecteer haar opnieuw.',
    'span_not_in_source':'De vastgelegde tekst staat niet letterlijk in de bron. Haal de uitspraak weg met − en selecteer haar opnieuw.',
    'annotation_context_proposal_open':'Metis stelt tekst voor die bij deze uitspraak hoort. Voeg het voorstel toe met + of wijs het af met −.',
    'annotation_source_empty':'Er is geen leesbare brontekst beschikbaar. Controleer het vastgelegde origineel voordat je verdergaat.',
    'annotation_not_ready':'Deze annotatie is nog niet gereed.',
    'annotation_fields_required':'Wijs de noodzakelijke betekenisvelden van deze uitspraak aan.',
    'annotation_relation_target_missing':'Wijs expliciet aan bij welke uitspraak dit onderdeel hoort.',
    'annotation_structure_confirmation_required':'Bevestig eerst de inhoudsopgave op de annotatiewerkplek.',
    'annotation_document_round_required':'Rond eerst de annotatieronde af.',
    'annotation_document_coverage_required':'Kijk deze sectie na op gemiste uitspraken.',
    'annotation_knowledge_required':'Leg ten minste één gereedstaande kennisannotatie vast.',
    'annotation_source_unaccounted':'Er is nog bronmateriaal niet verantwoord. De betreffende tekst staat hieronder.',
    'source_assessment_overlap':'Een bronrolvoorstel overlapt een uitspraak of ander bronrolvoorstel. Controleer beide annotaties.',
    'predicate_missing':'Wijs aan wat over het onderwerp wordt gezegd.',
    'subject_missing':'Wijs aan over wie of wat de uitspraak gaat.',
    'type_contract_incomplete':'Er ontbreekt een noodzakelijk betekenisveld voor dit type uitspraak.',
    'recommendation_direction_missing':'Kies de richting van deze aanbeveling en wijs het bronbewijs aan.',
    'recommendation_strength_unmapped':'De vermelde sterkte is nog onzeker. Controleer de betekenis en het bronbewijs.',
    'incomplete_sentence':'De kern lijkt een onvolledige zin. Controleer of de hele uitspraak is geselecteerd.',
    'no_independent_claim':'Controleer of de kern een zelfstandige uitspraak bevat.',
    'recommendation_subject_missing':'Wijs het onderwerp van deze aanbeveling aan.',
    'recommendation_recommended_action_missing':'Wijs de aanbevolen handeling aan.',
    'recommendation_action_object_or_goal_missing':'Wijs aan waarop de handeling gericht is.',
    'supported_object_missing':'Wijs aan welke uitspraak wordt toegelicht.',
    'condition_target_missing':'Wijs aan waarvoor deze voorwaarde geldt.',
    'exception_target_missing':'Wijs aan waarop dit een uitzondering is.',
}


# #1060: what Metis could not derive. A question for a human, never a blocker.
SIGNALS = {
    'recommendation_semantics_open':'Richting en sterkte van deze aanbeveling stelt de reviewer vast.',
    'subject_missing':'Niet vastgesteld over wie of wat de uitspraak gaat.',
    'recommendation_subject_missing':'Niet vastgesteld over wie of wat de aanbeveling gaat.',
    'predicate_missing':'Niet vastgesteld wat erover gezegd wordt.',
    'type_contract_incomplete':'Een onderdeel dat bij dit type hoort is niet vastgesteld.',
    'recommendation_recommended_action_missing':'De aanbevolen handeling is niet vastgesteld.',
    'recommendation_action_object_or_goal_missing':'Niet vastgesteld waarop de handeling gericht is.',
    'supported_object_missing':'De uitspraak leunt mogelijk op andere tekst. Hoort er een zin bij?',
    'condition_target_missing':'Niet vastgesteld waarvoor deze voorwaarde geldt. Hoort er een zin bij?',
    'exception_target_missing':'Niet vastgesteld waarop dit een uitzondering is. Hoort er een zin bij?',
    'annotation_relation_target_missing':'Niet vastgesteld bij welke uitspraak dit hoort. Hoort er een zin bij?',
    'incomplete_sentence':'De uitspraak lijkt een afgebroken zin. Is de hele zin geselecteerd?',
    'no_independent_claim':'De uitspraak staat mogelijk niet op zichzelf. Hoort er een zin bij?',
    'recommendation_core_incomplete':'De aanbeveling lijkt afgebroken. Is de hele zin geselecteerd?',
}


CHECK_FIELDS = {'subject_missing':'subject_span','recommendation_subject_missing':'subject_span',
    'predicate_missing':'predicate_span','supported_object_missing':'supported_object',
    'condition_target_missing':'condition_target','exception_target_missing':'exception_target',
    'recommendation_recommended_action_missing':'recommended_action','recommendation_action_object_or_goal_missing':'action_object_or_goal'}


def location_label(block):
    labels = ['Bronblok '+str(block['position']+1)]
    for loc in block['locations']:
        if loc['page']:
            label = 'pagina '+str(loc['page'])
        else:
            value = str((loc['locator'] or {}).get('locator_value') or '')
            match = re.match(r'lines:(\d+)-(\d+)',value)
            label = ('regels '+match[1]+'–'+match[2]) if match else value
        if label and label not in labels:
            labels.append(label)
    return ' · '.join(labels)


SOURCE_HEADING_NUMBER = re.compile(r'^\s*([0-9]{1,3}(?:\.[0-9]{1,3}){0,4})\.?\s+(?=\S)')
CONTENTS_PREFERENCE = 'metis-annotation-contents:annoteren'


def contents_numbering(entries):
    """Project heading numbers from confirmed titles and levels, never from storage."""
    if not entries:
        return []
    top = min(row['level'] for row in entries)
    matches = [SOURCE_HEADING_NUMBER.match(row['title']) for row in entries]
    top_matches = [match for row, match in zip(entries, matches) if row['level'] == top]
    source_numbering = 2 * sum(match is not None for match in top_matches) >= len(top_matches)
    stack, counts = [], [0]
    result = []
    for row, match in zip(entries, matches):
        level = row['level']
        while stack and stack[-1][0] >= level:
            stack.pop()
            counts.pop()
        counts[-1] += 1
        stack.append((level, str(counts[-1])))
        counts.append(0)
        if source_numbering:
            number = match[1] if match else '–'
            title = row['title'][match.end():] if match else row['title']
        else:
            number = '.'.join(part for _, part in stack)
            title = row['title']
        result.append((number, title, level - top))
    return result


CONTENTS_TOGGLE = (
    '<button type="button" class="btn-secondary annotation-icon-action annotation-contents-toggle" '
    'aria-controls="annotation-contents-list" aria-expanded="true" disabled '
    'aria-label="Titels in de inhoudsopgave" title="Inhoudsopgave inklappen">'
    '<svg class="icon-side" viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>'
    '<path class="icon-open" d="m13 8 4 4-4 4"/><path class="icon-close" d="m17 8-4 4 4 4"/></svg>'
    '<svg class="icon-row" viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>'
    '<path class="icon-open" d="m8 13 4 4 4-4"/><path class="icon-close" d="m8 17 4-4 4 4"/></svg>'
    '</button>'
)


def source_contents_html(entries, *, coverage=None, document='', editable=True, positions=None, headings=None):
    if not entries:
        return ''
    full = coverage is not None and coverage['scope'] == 'full'

    def coverage_form(fields, label, *, target=''):
        params = {'document': document, 'basis': coverage['basis'], **fields}
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(value, quote=True)}">'
                         for key, value in params.items())
        target_label = f' aria-label="{escape(label + ": " + target, quote=True)}"' if target else ''
        kind = 'section' if 'section' in fields else fields['scope']
        return (f'<form method="post" action="/annotations/coverage" data-coverage-form data-coverage-kind="{kind}">'
                + hidden + f'<button type="submit"{target_label}>{label}</button></form>')

    items = []
    coverage_page = coverage.get('page') if full else None
    if coverage_page:
        known = {row['block_id']:row for row in coverage['sections']}
        rows = [known.get(item['block_id'], item) for item in entries]
    else:
        rows = coverage['sections'] if full else entries
    headings = entries if headings is None else headings
    numbers = {row['block_id']: number for row, number in zip(headings, contents_numbering(headings))}
    for row in rows:
        block_id = row['block_id']
        target = quote(block_id, safe='')
        number, title, indent = numbers.get(block_id, ('–', row['title'], 0))
        top = not headings or (block_id in numbers and indent == 0)
        position = (positions or {}).get(block_id)
        position_attr = f' data-contents-position="{position}"' if type(position) is int else ''
        top_attr = ' data-contents-top' if top else ''
        unnumbered = ' data-number-source="none"' if number == '–' else ''
        chapter_status = row.get('status') or (coverage or {}).get('chapter_statuses', {}).get(block_id)
        status_attr = f' data-chapter-status="{chapter_status}"' if chapter_status else ''
        detail = ''
        if full and 'status' in row:
            status = {'checked': 'Nagekeken', 'stale': 'Opnieuw nakijken', 'open': 'Nog te controleren'}[row['status']]
            detail = f'<span class="annotation-section-status" data-section-status="{row["status"]}">{status}</span>'
            if row['status'] != 'checked':
                detail += ('<p class="annotation-section-finding" hidden>'
                           + escape(FINDINGS['annotation_document_coverage_required']) + '</p>')
            if editable and row['status'] != 'checked':
                detail += coverage_form({'section': row['block_id'], 'fingerprint': row['fingerprint']},
                                        'Markeer als nagekeken', target=row['title'])
        number_hidden = ' aria-hidden="true"' if number == '–' else ''
        tooltip = row['title'] if number == '–' else f'{number} · {title}'
        items.append(
            f'<li style="--contents-indent:{row["level"] - 1}"{top_attr}{unnumbered}{status_attr}{position_attr}>'
            f'<a href="#{target}" title="{escape(tooltip, quote=True)}">'
            f'<span class="annotation-contents-original">{escape(row["title"])}</span>'
            f'<span class="annotation-contents-number"{number_hidden}>{number}</span>'
            f'<span class="annotation-contents-title">{escape(title)}</span></a>{detail}</li>'
        )
    scope = ''
    if coverage is not None and editable:
        scope = (coverage_form({'scope': 'selection'}, 'Alleen selectie vastleggen') if full else
                 coverage_form({'scope': 'full'}, 'Dekking hele richtlijn controleren'))
    if coverage_page and coverage_page['total'] > coverage_page['size']:
        start, end, total = (coverage_page[key] for key in ('start','end','total'))
        scope += f'<p>Sectiecontroles {start + 1}–{end} van {total}.</p>'
        for offset, label in ((start - coverage_page['size'], 'Vorige sectiecontroles'),
                              (end, 'Volgende sectiecontroles')):
            if 0 <= offset < total:
                scope += f'<button type="button" data-coverage-page="{offset}">{label}</button>'
    return ('<nav class="annotation-contents" aria-label="Inhoudsopgave">'
            '<div class="annotation-contents-head"><h2 tabindex="-1">Inhoudsopgave</h2>'
            + CONTENTS_TOGGLE + '</div>' + scope + '<ul id="annotation-contents-list">'
            + ''.join(items) + '</ul></nav>')


def confirm_contents_html(document, basis, entries, *, annotation='', script_url=''):
    rows = []
    for index, (row, (number, _title, indent)) in enumerate(zip(entries, contents_numbering(entries)), 1):
        top = ' data-contents-top' if indent == 0 else ''
        unnumbered = ' data-number-source="none"' if number == '–' else ''
        hidden = ' aria-hidden="true"' if unnumbered else ''
        description = '' if unnumbered else f' aria-describedby="heading-{index}-number"'
        options = ''.join(
            f'<option value="{level}"{" selected" if level == row["level"] else ""}>Niveau {level}</option>'
            for level in range(1, 5)
        )
        rows.append(
            f'<li style="--heading-indent:{indent}"{top}{unnumbered}><input type="hidden" name="anchor" value="' + escape(row['block_id'], quote=True) + '">'
            f'<label for="heading-{index}">Kop {index}</label>'
            f'<span class="annotation-confirm-contents-number" id="heading-{index}-number"{hidden}>{number}</span>'
            f'<input id="heading-{index}" name="title" value="{escape(row["title"], quote=True)}"'
            f'{description} required maxlength="2000">'
            f'<select name="level" aria-label="Kopniveau voor kop {index}">{options}</select></li>'
        )
    if rows:
        body = ('<h2>Klopt de inhoudsopgave?</h2><p class="annotation-confirm-contents-hint">'
                'Het nummer links is het hoofdstuknummer tijdens het annoteren.</p><ol>'
                + ''.join(rows) + '</ol>')
        if script_url:
            body += f'<script type="module" src="{escape(script_url, quote=True)}"></script>'
    else:
        body = '<p>Deze bron bevat geen koppen. Je kunt het hele document als één sectie controleren.</p>'
    annotation_field = (f'<input type="hidden" name="annotation" value="{escape(annotation, quote=True)}">'
                        if annotation else '')
    return (
        '<section class="annotation-confirm-contents">'
        '<form method="post" action="/annotations/structure">'
        f'<input type="hidden" name="document" value="{escape(document, quote=True)}">'
        f'<input type="hidden" name="basis" value="{escape(basis, quote=True)}">'
        + annotation_field + body +
        '<button class="btn-primary" type="submit">Bevestig en ga annoteren</button></form></section>'

    )


def source_document_html(blocks):
    """Read the pinned blocks as one document without changing their anchors."""
    parts = []
    labelled_pages = set()
    page = None
    page_open = toc_open = toc_row_open = False

    def source_text(block):
        identity = escape(block['block_id'], quote=True)
        return ('<span class="annotation-source-text" data-source-block="' + identity +
                '" id="' + identity + '" data-source-position="' + str(block['position']) +
                '" tabindex="0" aria-describedby="annotation-keyboard-hint" title="' +
                escape(location_label(block), quote=True) + '">' + escape(block['text']) + '</span>')

    for index, block in enumerate(blocks):
        text = block['text']
        path = block.get('section_path') or []
        in_toc = structure.in_source_contents(path)
        level = structure.heading_level(block, path)
        current_page = next((loc['page'] for loc in block.get('locations') or [] if loc.get('page')), None)
        if in_toc != toc_open:
            if toc_row_open:
                parts.append('</p>')
                toc_row_open = False
            if page_open:
                parts.append('</section>')
                page_open = False
            if toc_open:
                parts.append('</details>')
            if in_toc:
                parts.append('<details class="annotation-toc"><summary>Inhoudsopgave uit de PDF</summary>')
            toc_open = in_toc
            page = None
        if not page_open or page != current_page:
            if toc_row_open:
                parts.append('</p>')
                toc_row_open = False
            if page_open:
                parts.append('</section>')
            page = current_page
            page_label = 'Pagina ' + str(page) if page else 'Brontekst'
            page_id = 'source-page-' + str(page) if page else 'source-page-unknown'
            anchor = f' id="{page_id}"' if page not in labelled_pages else ''
            labelled_pages.add(page)
            parts.append('<section class="annotation-page" data-source-page="' + str(page or '') + '"' + anchor + ' aria-label="' +
                         escape(page_label, quote=True) + '"><p class="annotation-page-label">' +
                         escape(page_label) + '</p>')
            page_open = True
        span = source_text(block)
        if in_toc and not block.get('heading'):
            continuation = text.lstrip().startswith('.') or text.strip().isdigit() or (
                text.strip().replace(' ', '').isdigit())
            if not toc_row_open or not continuation:
                if toc_row_open:
                    parts.append('</p>')
                parts.append('<p class="annotation-toc-row"' + (' data-toc-continuation' if continuation else '') + '>')
                toc_row_open = True
            else:
                parts.append(' ')
            parts.append(span)
        elif level is not None:
            if toc_row_open:
                parts.append('</p>')
                toc_row_open = False
            parts.append(f'<h{level} class="annotation-document-heading">{span}</h{level}>')
        else:
            next_page = next((loc['page'] for loc in blocks[index + 1].get('locations') or []
                              if loc.get('page')), None) if index + 1 < len(blocks) else None
            page_number = bool(page and text.strip() == str(page) and next_page != page)
            style = ('annotation-page-number' if page_number else
                     'annotation-list-item' if text.lstrip().startswith(('·', '•')) else
                     'annotation-paragraph')
            parts.append('<p class="' + style + '">' + span + '</p>')
    if toc_row_open:
        parts.append('</p>')
    if page_open:
        parts.append('</section>')
    if toc_open:
        parts.append('</details>')
    return ''.join(parts)


def card_return_url(document, raw):
    if not raw:
        return None
    try:
        location = urlsplit(raw)
        query = parse_qs(location.query, max_num_fields=20)
    except ValueError:
        return None
    if location.scheme or location.netloc or query.get('document') != [document]:
        return None
    if location.path == '/annotations' and 'annotation' not in query:
        fields = ('document', 'overview', 'view', 'block', 'start', 'end', 'list_offset')
        fragment = location.fragment
    elif location.path == '/review' and len(query.get('object', ())) == 1:
        fields = ('document', 'object', 'task', 'q', 'page', 'theme', 'queue_page')
        fragment = ''
    else:
        return None
    arguments = [(key, query[key][0]) for key in fields if key in query]
    return urlunsplit(('', '', location.path, urlencode(arguments), fragment))


def annotation_passage_url(document, anchor):
    params = {'document': document, 'view': 'source'}
    if not anchor:
        return '/annotations?' + urlencode(params)
    params['block'] = anchor['block_id']
    for key in ('start', 'end'):
        if key in anchor:
            params[key] = anchor[key]
    return '/annotations?' + urlencode(params) + '#' + quote(anchor['block_id'], safe='')


def historical_annotations_html(state, back, esc, *, standalone=False):
    by_id = {block['block_id']: block for block in [*state['blocks'], *state.get('anchor_blocks', [])]}
    articles = []
    for entry in state['entries']:
        finding = entry.get('historical_finding')
        if not finding:
            continue
        title = 'Eerdere annotatieversie' + (' (teruggenomen)' if entry['status'] == 'withdrawn' else '')
        details = []
        ranges = [*entry['ranges'], *([entry['pending_range']] if entry.get('pending_range') else [])]
        for anchor in ranges:
            if anchor.get('required_for_meaning') is True:
                details.append('Als essentieel aangemerkt: ' + anchor['quote'])
        for link in entry.get('required_links', []):
            _, role, block_id, start, end = json.loads(link['relationship_id'].removeprefix('link-v1:'))
            block = by_id.get(block_id)
            passage = block['text'][start:end] if block and end <= len(block['text']) else ''
            label = LABELS[role] + (' — ' + passage if passage else ' — oorspronkelijke passage niet beschikbaar')
            if link['required_for_meaning']:
                details.append('Eerder als essentieel vastgelegd: ' + label)
            else:
                details.extend(['Teruggenomen verband: ' + label, 'Reden voor terugname: ' + link['withdrawal_reason']])
        for field, evidence in (entry.get('field_evidence') or {}).items():
            span = evidence.get('span')
            if field in FIELD_LABELS and span:
                text = by_id[span['block_id']]['text'][span['start']:span['end']]
                details.append(FIELD_LABELS[field] + ' ' + text)
        if entry['evidence_not_applicable']:
            details.append('Onderbouwing: expliciet niet van toepassing.')
        excerpts = []
        for anchor in ranges:
            href = annotation_passage_url(state['snapshot_id'], anchor) if standalone else '#' + anchor['block_id']
            excerpts.append(f'<li>{esc(LABELS[anchor["role"]])} · {esc(anchor["quote"])} '
                            f'<a href="{esc(href)}">Open in bron</a></li>')
        annotation_id = esc(entry['annotation_id'])
        action = ''
        if finding == HISTORICAL_NEUTRAL:
            action = f'<a href="{esc(back)}&amp;annotation={annotation_id}#annotation-controls">Selectie controleren en opslaan</a>'
        articles.append(f'<article class="annotation-historical" id="historisch-{annotation_id}" tabindex="-1">'
                        f'<h3>{title}</h3>' + ''.join(f'<p>{esc(detail)}</p>' for detail in details)
                        + ('<ul>' + ''.join(excerpts) + '</ul>' if excerpts else '') + action + '</article>')
    return ''.join(articles)


def source_preparation_form(document, revision, label, esc):
    return ('<form method="post" action="/annotations/source">'
            f'<input type="hidden" name="document" value="{esc(document)}">'
            f'<input type="hidden" name="command_id" value="{uuid4().hex}">'
            f'<input type="hidden" name="expected_revision" value="{esc(revision)}">'
            f'<button class="btn-primary" type="submit">{esc(label)}</button></form>')

def install(app, console, require, page, nav, esc, *, dispatcher):
    from src.review.knowledge_route_v1 import annotation_build_phase, annotation_route
    from src.vorming import annotation_editor_read_v1 as editor_read

    script_urls = install_annotation_scripts(app, require)
    editor_modules = ', '.join(f'<{script_urls[name]}>; rel=modulepreload; as=script'
                               for name in ('editor.js', 'binding.mjs', 'sharing.mjs'))
    def editor_state(actor, document, *, include_coverage=False, inspect_document=False):
        # Build state is read before and after the overview. A build read as running keeps the
        # editor polling; a build that changed in between means the overview may be older or
        # newer than the state shown, so the whole read is repeated.
        from src.vorming.human_annotation_records_v1 import latest_build

        def build_state():
            with console.workflow_document_store._connect() as con:
                con.read_only = True
                return latest_build(con, document), document_check.read(con, document)

        for _attempt in range(3):
            before = build_state()
            active, current_round = before
            if inspect_document and (current_round or {}).get('phase') == 'checking':
                from src.vorming import human_annotation_build_v1 as build
                view = build.overview(console, actor_id=actor['account_id'], snapshot_id=document,
                                      include_coverage=include_coverage)
                if (view['current_build'], view['document_round']) != build_state():
                    continue
            else:
                view = domain.overview(console, actor_id=actor['account_id'], snapshot_id=document,
                                       include_coverage=include_coverage)
                if build_state() != before:
                    continue
                view['current_build'] = active
                view['document_round'] = current_round
            for entry in view.get('entries', ()):
                finding = historical_finding(entry)
                if finding:
                    entry['historical_finding'] = finding
            return view
        domain.fail('annotation_overview_stale')

    def confirmed_contents(state, document, *, published=None):
        definition = state[structure.KEY]
        coverage = state.get(section_coverage.KEY)
        if (state.get('document_round') or {}).get('phase') != 'checking':
            coverage = None
        editable = coverage is not None and not (console.snapshot_is_published(document) if published is None else published)
        editable = editable and annotation_build_phase(state) not in {'running', 'succeeded'}
        entries = (state['coverage_outline'] if coverage and coverage['scope'] == 'full' and 'coverage_outline' in state
                   else definition['entries'])
        if not entries and state['blocks']:
            entries = [{'block_id': state['blocks'][0]['block_id'], 'title': 'Hele document', 'level': 1}]
        positions = state.get('contents_positions')
        if positions is None:
            positions = {block['block_id']: block['position'] for block in state['blocks'] if 'position' in block}
        return source_contents_html(entries, coverage=coverage, document=document, editable=editable,
                                    positions=positions, headings=definition['entries'])

    install_source_routes(app, console, require, source_document_html=source_document_html,
                          confirmed_contents=confirmed_contents)

    def workplace_route(state, envelope, *, after_edit=False):
        from src.review.four_eyes_v1 import document_requires_second_review

        round_open = (state.get('document_round') or {}).get('phase') == 'checking'
        return annotation_route(guideline=envelope['class'] == 'richtlijn', checking=round_open and 'inspection' in state, round_open=round_open,
                                finalized='' if after_edit else annotation_build_phase(state),
                                second_review=document_requires_second_review(envelope, state['entries']))

    def round_form(state, document, guideline):
        action = 'Annoteren afronden en controleren' if guideline else 'Ik ben klaar met dit document'
        fields = {'document': document, 'phase': 'checking', 'expected_generation': str(state['generation']),
                  'expected_round': str((state.get('document_round') or {}).get('revision', 0))}
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{esc(value)}">' for key, value in fields.items())
        return ('<form method="post" action="/annotations/round" data-annotation-round>'
                + hidden + f'<button type="submit" class="btn-primary">{action}</button></form>')

    def recovery_reasons(codes):
        fallback = 'Controleer de opgeslagen annotatie en het bronbewijs.'
        reasons = dict.fromkeys(FINDINGS.get(code, fallback) for code in codes)
        return ''.join(f'<p>{esc(reason)}</p>' for reason in reasons)

    def document_check_heading(document, source_position=None, *, guideline=False):
        title = 'Geselecteerde kennisobjecten' if guideline else 'Documentcontrole'
        resume = annotation_passage_url(document, source_position)
        return (f'<h2 id="annotation-document-check-title" tabindex="-1">{title}</h2>'
                f'<a data-resume-annotations href="{esc(resume)}">Terug naar annoteren</a>')

    def document_check_panel(state, document, annotation=None, *, actor=None, published=None, source_position=None,
                             recovery_notice='', include_heading=True, guideline=False):
        if console.snapshot_is_published(document) if published is None else published:
            return ''
        if (state.get('document_round') or {}).get('phase') != 'checking':
            if state.get('document_round') is None and state.get('current_build'):
                return '<p>Deze eerdere bouw heeft geen Documentcontrole.</p>'
            return round_form(state, document, guideline)
        if 'inspection' not in state:
            params = {'document': document, 'overview': 'true'}
            if annotation:
                params['annotation'] = annotation
            url = '/annotations?' + urlencode(params) + '#annotation-document-check-title'
            label = 'Open selectieoverzicht' if guideline else 'Open Documentcontrole'
            return f'<a class="btn-secondary" data-open-document-check href="{esc(url)}">{label}</a>'
        findings = state['inspection']['findings']
        body = '<section class="annotation-document-check" aria-labelledby="annotation-document-check-title">'
        if include_heading:
            body += document_check_heading(document, source_position, guideline=guideline)
        document_findings = [finding for finding in findings if not finding.get('section')]
        body += '<div data-document-annotation-findings>'
        if document_findings:
            body += '<ul>'
            for finding in document_findings:
                message = FINDINGS.get(finding['code'], 'Controleer de opgeslagen annotatie en het bronbewijs.')
                action = ''
                if finding.get('annotation_id'):
                    destination = 'finding-' + finding['annotation_id'] + '-' + finding['code']
                    back = '/annotations?' + urlencode({'document': document, 'overview': 'true'}) + '#' + quote(destination, safe='')
                    url = '/annotations?' + urlencode({'document': document, 'overview': 'true',
                                                       'annotation': finding['annotation_id'], 'back': back}) + '#annotation-controls'
                    label = 'Bekijk de eerdere annotatie' if finding['code'] in {HISTORICAL_NEUTRAL, HISTORICAL_DECISION} else 'Open annotatie'
                    action = f' <a data-open-card id="{esc(destination)}" href="{esc(url)}">{label}</a>'
                body += f'<li>{esc(message)}{action}</li>'
            body += '</ul>'
        elif state['can_finalize']:
            body += '<p>De opgeslagen annotaties zijn klaar voor de bouw.</p>'
        body += '</div>'
        historic = [entry for entry in state['entries'] if entry.get('historical_finding')]
        if historic:
            body += '<ul data-check-history>'
            for entry in historic:
                key = 'history-' + entry['annotation_id']
                back = '/annotations?' + urlencode({'document': document, 'overview': 'true'}) + '#' + quote(key, safe='')
                url = '/annotations?' + urlencode({'document': document, 'overview': 'true',
                                                   'annotation': entry['annotation_id'], 'back': back}) + '#annotation-controls'
                label = 'Eerdere annotatieversie (teruggenomen)' if entry['status'] == 'withdrawn' else 'Eerdere annotatieversie'
                body += f'<li><a data-open-card id="{esc(key)}" href="{esc(url)}">{label}</a></li>'
            body += '</ul>'
        signals = [entry for entry in state['inspection']['entries'] if entry.get('signals')]
        if signals and not guideline:
            body += '<details><summary>Signalen voor Review</summary><ul>'
            for entry in signals:
                destination = 'signal-' + entry['annotation_id']
                back = '/annotations?' + urlencode({'document': document, 'overview': 'true'}) + '#' + quote(destination, safe='')
                url = '/annotations?' + urlencode({'document': document, 'overview': 'true',
                                                   'annotation': entry['annotation_id'], 'back': back}) + '#annotation-controls'
                messages = [SIGNALS.get(code, 'Een onderdeel is niet vastgesteld.') for code in entry['signals']]
                body += f'<li>{esc(" ".join(messages))} <a data-open-card id="{esc(destination)}" href="{esc(url)}">Open annotatie</a></li>'
            body += '</ul></details>'
        body += '<div data-document-check-build>' + recovery_notice
        active = state['current_build']
        grant_required = False
        if active and active['state'] == 'running':
            body += '<p role="status">Metis bouwt de opgeslagen annotaties.</p>'
        elif state['already_built']:
            body += '<p>Metis heeft de opgeslagen annotaties gebouwd.</p>'
        elif active and active['state'] != 'succeeded':
            body += '<p role="status">De bouw is gestopt. Je opgeslagen annotaties zijn bewaard.</p>'
            if actor:
                processing = console.processing_status(document, actor_id=actor['account_id'])
                grant_required = processing.get('reason_code') == 'processing_attempt_limit_reached'
                if grant_required:
                    envelope = console._envelope(document)
                    grant_required_for_actor = 'publisher' in actor['roles'] and (
                        actor['account_id'] == envelope.get('uploader_account_id')
                        or actor['account_id'] in envelope.get('named_reviewers', ()))
                    body += '<p>De bouwlimiet is bereikt. Een bevoegde publisher kan eenmalig herstel toestaan.</p>'
                    if grant_required_for_actor:
                        body += ('<form method="post" action="/annotations/build/authorize-recovery">'
                                 f'<input type="hidden" name="document" value="{esc(document)}">'
                                 f'<input type="hidden" name="attempt" value="{esc(active["attempt_id"])}">'
                                 '<label>Reden voor eenmalig herstel <input name="reason" required maxlength="1000"></label>'
                                 '<p><button class="btn-primary" type="submit">Sta eenmalig herstel toe</button></p></form>')
        if state['can_finalize'] and not grant_required:
            fields = {'document': document, 'command_id': str(uuid4()), 'overview_hash': state['overview_hash'],
                      'expected_generation': str(state['generation']), 'expected_revision': state['objects_revision']}
            hidden = ''.join(f'<input type="hidden" name="{key}" value="{esc(value)}">' for key, value in fields.items())
            action = 'Ga door met bouwen' if guideline else 'Afronden en bouwen'
            pending = ' disabled' if guideline else ''
            body += ('<form method="post" action="/annotations/finalize" data-confirmed-document-build>'
                     + hidden + f'<button class="btn-primary" type="submit"{pending}>{action}</button></form>')
        return body + '</div></section>'

    @app.get('/annotations/source-status', response_class=JSONResponse)
    def preparation_status(request: Request, document: str):
        from src.vorming.human_annotation_source_v1 import poll_status
        headers = {'Cache-Control': 'no-store'}
        try:
            actor = require(request)
            if actor.get('_view_document') and actor['_view_document'] != document:
                raise ConsoleError('reviewer_not_named_on_snapshot')
            result = poll_status(console, actor=actor, snapshot_id=document)
            if result['state'] == 'running':
                result['message'] = preparation_message(result['phase'])
        except ConsoleError as exc:
            if exc.code == 'not_authenticated':
                return JSONResponse({'error': 'not_authenticated'}, status_code=401, headers=headers)
            if exc.code in {'researcher_role_required', 'reviewer_not_named_on_snapshot'}:
                return JSONResponse({'error': 'access_denied'}, status_code=403, headers=headers)
            raise
        return JSONResponse(result, headers=headers)

    @app.get('/annotations', response_class=HTMLResponse)
    def editor(request: Request, document: str = ''):
        actor = require(request)
        if actor.get('_view_document') and actor['_view_document'] != document:
            raise ConsoleError('reviewer_not_named_on_snapshot')
        inspect_document = request.query_params.get('overview') == 'true'
        try:
            landing = editor_read.landing(console, actor_id=actor['account_id'], snapshot_id=document,
                open_editor=not inspect_document, annotation_id=request.query_params.get('annotation'),
                block=request.query_params.get('block'))
        except ConsoleError as exc:
            if exc.code not in {'annotation_not_found', 'annotation_source_block_missing', 'annotation_source_position_invalid'}:
                raise
            url = '/annotations?' + urlencode({'document': document})
            body = ('<section class="room"><h1>Passage of annotatie niet gevonden</h1>'
                    f'<a href="{esc(url)}">Terug naar annoteren</a></section>')
            return HTMLResponse(page(nav(actor, 'selection') + body, title='Annoteren'), status_code=404,
                                headers={'Cache-Control': 'no-store'})
        envelope = landing['envelope']
        if not landing['ready']:
            from src.vorming import human_annotation_source_v1 as source
            progress = source.progress(console, actor_id=actor['account_id'], snapshot_id=document)
            if progress and progress['ready']:
                return RedirectResponse('/annotations?'+urlencode({'document':document}), status_code=303)
            if progress:
                running = progress['state'] == 'running'
                elapsed = progress['elapsed_seconds']
                duration = str(elapsed//60)+' min '+str(elapsed%60)+' sec'
                body = nav(actor,'selection')+'<section class="room"><h1>'+('Bron wordt voorbereid' if running else 'Bronvoorbereiding gestopt')+'</h1><h2>'+esc(envelope['title'])+'</h2>'
                if running:
                    page_url = '/annotations?' + urlencode({'document': document})
                    url = '/annotations/source-status?' + urlencode({'document': document})
                    body += (f'<p role="status" id="annotation-preparation" data-status-url="{esc(url)}"'
                             f' data-elapsed="{elapsed}">' + esc(preparation_message(progress['phase'])) + '</p>'
                             + '<p>Verstreken: <span id="preparation-elapsed">' + duration + '</span>.</p>'
                             + '<p>Je kunt deze pagina verlaten. De voorbereiding loopt door.</p>'
                             + '<p id="preparation-feedback" role="status"></p><p><a href="' + esc(page_url)
                             + '">Ververs de status</a></p><noscript><meta http-equiv="refresh" content="5"></noscript>'
                             + f'<script defer src="{esc(script_urls["source-status.js"])}"></script>')
                else:
                    reason = progress.get('retry_reason') or progress.get('error_code')
                    message = {
                        'processing_attempt_expired': 'De tijdslimiet voor bronvoorbereiding is bereikt.',
                        'processing_timeout': 'Het uitlezen van de bron duurde te lang.',
                        'docling_timeout': 'Het uitlezen van de PDF duurde te lang.',
                        'processing_attempt_limit_reached': 'Het maximum aantal pogingen is bereikt.',
                        'processing_retry_cooldown': 'Wacht tot opnieuw proberen mogelijk is.',
                        'processing_admission_closed': 'Nieuwe voorbereidingen zijn tijdelijk gepauzeerd.',
                        'source_extraction_integrity_failed': 'Metis kon de uitgelezen bron niet verifiëren.',
                    }.get(reason, 'Metis kon de voorbereiding van de bron niet voltooien.')
                    body += '<p class="banner warn" role="alert">'+esc(message)+'</p>'
                    if progress.get('retry_allowed'):
                        body += source_preparation_form(document, console.objects_revision(document),
                                                        'Bronvoorbereiding opnieuw proberen', esc)
                body += '<p><a href="/tree">Terug naar Documenten</a></p></section>'
                return HTMLResponse(page(body,title='Bron voorbereiden'),headers={'Cache-Control':'no-store'})
            notice = '<div class="banner ok" role="status">Document veilig ontvangen. Open de bron om te annoteren.</div>' if request.query_params.get('received') == 'yes' else ''
            return HTMLResponse(page(nav(actor,'selection')+'<section class="room"><h1>Bron aanwijzen</h1><h2>'+esc(envelope['title'])+'</h2>'
                +notice+
                '<p>Open de vastgelegde bron om uitspraken, voorwaarden, uitzonderingen en onderbouwing aan te wijzen. Je kunt concepten opslaan en later hervatten.</p>'
                '<p>Annoteren geeft geen goedkeuring. De bij ontvangst gekozen beoordeling blijft gelden.</p>'
                +source_preparation_form(document, console.objects_revision(document), 'Bron openen voor annotatie', esc)
                +'</section>',title='Bron aanwijzen'),headers={'Cache-Control':'no-store'})
        if envelope['class'] == 'beslisboom':
            from src.vorming.human_annotation_tree_ui_v1 import tree_card
            body = tree_card(console, actor['account_id'], console._envelope(document), script_urls['tree.js'])
            return HTMLResponse(page(nav(actor, 'selection')+'<section class="room">'+body+'</section>',
                                     title='Beslisboom annoteren'), headers={'Cache-Control':'no-store'})
        if inspect_document:
            state = editor_state(actor, document, include_coverage=True, inspect_document=True)
        else:
            state = landing['editor']
            for entry in state['entries']:
                finding = historical_finding(entry)
                if finding:
                    entry['historical_finding'] = finding
        requested = request.query_params.get('annotation')
        if requested:
            state['card_return'] = card_return_url(document, request.query_params.get('back'))
            if request.query_params.get('overview') != 'true' and state['entries'][0].get('historical_finding') == HISTORICAL_DECISION:
                entry = state['entries'][0]
                anchor = next((a for a in entry['ranges'] if a['role'] == 'core'), entry.get('pending_range'))
                destination = state['card_return'] or annotation_passage_url(document, anchor)
                body = (nav(actor, 'selection') + '<section class="room" id="annotation-controls" tabindex="-1">'
                        '<h1>Opgeslagen annotatie</h1><h2>' + esc(state['title']) + '</h2>'
                        '<p>Deze eerdere annotatie is alleen-lezen.</p>' + historical_annotations_html(state, '', esc, standalone=True)
                        + f'<p><a class="btn-secondary" id="annotation-close-card" href="{esc(destination)}">Sluit kaart</a></p></section>')
                return HTMLResponse(page(body, title='Opgeslagen annotatie'), headers={'Cache-Control': 'no-store'})
        from src.vorming.source_bound_fields_v3 import FIELDS, TYPE_FIELDS, CONTEXT_FIELDS
        from src.vorming.human_annotation_contract_v1 import CONTEXT_BINDING_FIELDS, ROLE_MAP
        from src.vorming.human_annotation_v1 import TYPE_CORE_FIELDS
        state['field_contract']={'fields':list(FIELDS),'type_core_fields':TYPE_CORE_FIELDS,
            'type_fields':TYPE_FIELDS,
            'context_bindings':{role:field for role,field in CONTEXT_BINDING_FIELDS.items() if ROLE_MAP[role] in CONTEXT_FIELDS[field]},
            'source_roles':{role:[{'value':reason,'label':SOURCE_LABELS[reason]} for reason in reasons] for role,reasons in SOURCE_ROLES.items()}}
        active_history = next((entry for entry in state['entries'] if entry['annotation_id'] == requested), None)
        history_only = bool(active_history and active_history.get('historical_finding') == HISTORICAL_DECISION)
        version = esc(state['source_identity']['version'])
        back = '/annotations?' + urlencode({'document':document})
        intro = '<h1>Bron aanwijzen</h1><h2>'+esc(state['title'])+'</h2><p data-working-revision="'+esc(state['working_revision_id'])+'">Bronversie '+version+'</p>'
        intro += '<p><a target="_blank" rel="noopener" href="/annotations/original?'+esc(urlencode({'document':document}))+'">Open het vastgelegde origineel</a></p>'
        intro += workplace_route(state, envelope)
        if 'inspection' not in state and annotation_build_phase(state) == 'succeeded':
            state['workplace_route_after_edit_html'] = workplace_route(state, envelope, after_edit=True)
        proposed_contents = state['proposed_contents'] if 'proposed_contents' in state else structure.proposed(state['blocks'])
        confirmed = state.get(structure.KEY)
        needs_confirmation = False
        if confirmed is None:
            with console.workflow_document_store._connect() as con:
                needs_confirmation = not structure.has_seal(con, document)
        if needs_confirmation:
            original = '/annotations/original?' + urlencode({'document': document})
            body = ('<h1>Inhoudsopgave bevestigen</h1><h2>' + esc(state['title']) + '</h2>'
                    f'<p><a target="_blank" rel="noopener" href="{esc(original)}">Open het vastgelegde origineel</a></p>'
                    + confirm_contents_html(document, state['extraction_hash'], proposed_contents,
                                            annotation=request.query_params.get('annotation', ''),
                                            script_url=script_urls['contents-confirm.js']))
            return HTMLResponse(page(nav(actor, 'selection') + '<section class="room">' + body + '</section>',
                                     title='Inhoudsopgave bevestigen', stylesheets=('annotation-contents.css',)),
                                headers={'Cache-Control': 'no-store'})
        published = document in console.published_snapshot_ids([document])
        context_panel = guideline_panel(state) if envelope['class'] == 'richtlijn' and not (published or history_only) else ''
        contents = (confirmed_contents(state, document, published=published) if confirmed is not None else
                    source_contents_html(proposed_contents, positions=state.get('contents_positions')))
        blocks = source_document_html(state['blocks'])
        pages = ([row['page'] for row in state['source_pages']] if 'source_pages' in state else
                 list(dict.fromkeys(loc['page'] for block in state['blocks']
                                    for loc in block.get('locations') or [] if loc.get('page'))))
        page_options = ''.join('<option value="source-page-'+str(p)+'">Pagina '+str(p)+'</option>' for p in pages)
        from src.object_taxonomy_v1 import CLOSED_OBJECT_TYPES
        if envelope['class'] == 'richtlijn' and not published:
            state['coverage_page_size'] = editor_read.COVERAGE_PAGE
            state['selection_fields'] = FIELD_LABELS
            state['selection_types'] = {**TYPES, 'definition': 'Begripsomschrijving'}
        state['kinds'] = [{'value':key,'label':label} for key,label in TYPES.items() if key in CLOSED_OBJECT_TYPES]
        query = request.query_params
        block = query.get('block')
        source_position = None
        if block and any(row['block_id'] == block for row in state['blocks']):
            source_position = {'block_id': block}
            source_position.update({key: query[key] for key in ('start', 'end') if key in query})
        card_notice = section_notice = ''
        if not published and (attempt_id := query.get('recovery')):
            from src.vorming.human_annotation_recovery_v1 import pending
            from src.workflows.workflow_transaction_v1 import workflow_read_transaction
            with workflow_read_transaction(console.workflow_document_store) as con:
                actions = pending(con, [document])
            for row in actions:
                finding = row['finding']
                if row['attempt_id'] != attempt_id or row['assignee_id'] != actor['account_id'] or row['operator_role']:
                    continue
                category = finding.get('category')
                reason = (f'<p>{esc(recovery.TECHNICAL_REASONS[category])}</p>'
                          if category else recovery_reasons(finding['codes']))
                notice = '<div class="banner" data-build-recovery>' + reason + '</div>'
                if finding['kind'] == 'annotation' and finding['target'] == requested:
                    card_notice = notice
                elif finding['kind'] == 'technical' or (finding['kind'] == 'section' and finding['target'] == block):
                    section_notice = notice
        view = 'controle' if 'inspection' in state else 'annoteren'
        guideline = envelope['class'] == 'richtlijn'
        panel = document_check_panel(state, document, requested, guideline=guideline, actor=actor, published=published,
                                     source_position=source_position, recovery_notice=section_notice,
                                     include_heading=view != 'controle')
        page_heading = (document_check_heading(document, source_position, guideline=guideline)
                        if view == 'controle' and not published else '')
        visibility = '' if page_heading else ' hidden'
        intro += f'<div id="annotation-document-check-heading"{visibility}>{page_heading}</div>'
        if view == 'controle':
            back += '&overview=true'
        history_state = state
        if view == 'controle':
            history_state = {**state, 'entries': [active_history] if active_history else []}
        history = historical_annotations_html(history_state, back, esc)
        control_attrs = editor_attributes(history_only, context_panel, view, state['generation'])
        for key in ('inspection', 'materialization_context', 'contents_positions'):
            state.pop(key, None)
        # Visible text travels in the HTML. A card can also cite blocks outside the current window.
        data = json.dumps({k: v for k, v in state.items() if k != 'blocks'},ensure_ascii=False).replace('<','\\u003c')
        windowed = 'source_window' in state
        source_tools = ''
        before = after = ''
        if windowed and state['source_window']['total']:
            source_tools = (
                '<form id="annotation-source-search" role="search"><label for="annotation-query">Zoek in brontekst</label>'
                '<input type="search" id="annotation-query" maxlength="200" required>'
                '<button class="btn-secondary" type="submit">Zoeken</button></form><p id="annotation-search-status" role="status"></p>'
                '<ul id="annotation-search-results"></ul><button id="annotation-search-more" type="button" hidden>'
                'Meer zoekresultaten</button>')
            before = '<button type="button" id="annotation-source-before" hidden>Vorige tekst laden</button>'
            after = '<button type="button" id="annotation-source-after" hidden>Verder lezen</button>'
        contents_setup = (
            '<script>(()=>{const h=document.documentElement;'
            f'h.dataset.annotationView="{view}";'
            'if(h.dataset.annotationView==="annoteren"){let choice;'
            f'try{{choice=localStorage.getItem("{CONTENTS_PREFERENCE}")}}catch(_){{}}'
            'h.dataset.annotationContents=choice==="expanded"?"expanded":"collapsed";}})()</script>'
        )
        body = '<header class="annotation-workspace-intro">' + intro + '''</header><details class="annotation-instruction"><summary>Hulp bij annoteren</summary><p>Wijs een eigen uitspraak aan: iets wat de bron stelt, definieert, verklaart of aanbeveelt. Selecteer tekst in de bron en kies naast de selectie welke rol de tekst in het kennisobject heeft.</p></details>
<nav class="annotation-mobile-nav" aria-label="Wisselen tussen bron en annotatie"><a id="annotation-to-controls" href="#annotation-controls">Naar huidige annotatie</a><a id="annotation-to-source" href="#'''+esc(state['blocks'][0]['block_id'] if state['blocks'] else '')+'''">Terug naar bron</a></nav>
<p id="annotation-coverage-status" role="status"></p>
'''+contents_setup+'''<div class="annotation-workplace" data-annotation-mode="'''+view+'''">'''+contents+'''<div id="annotation-document-check-sidebar" hidden></div><div class="annotation-document" tabindex="-1" aria-label="Document in leesvolgorde"><div class="annotation-document-tools"><strong>Documenttekst</strong><span id="annotation-keyboard-hint" class="sr-only">Selecteer rechtstreeks in de bron. Met toetsenbord: focus een passage en gebruik Shift met de pijltoetsen naar links of rechts. Home en End gaan naar begin en einde van de passage.</span>'''+('<label for="annotation-page-nav">Ga naar pagina</label><select id="annotation-page-nav">'+page_options+'</select>' if pages else '')+source_tools+'''</div>'''+before+'''<div id="annotation-source-windows">'''+blocks+'''</div>'''+after+'''<p id="annotation-window-status" role="status"></p></div>
<aside id="annotation-controls" tabindex="-1" aria-label="Huidige annotatie"'''+control_attrs+'''><h2>Kennisobject voorbereiden</h2>'''+card_notice+'''
<p id="annotation-initializing" role="status">De annotatiewerkplek wordt klaargezet.</p>'''+(QUESTION_ROW if context_panel else '')+'''
<fieldset id="annotation-editor-inputs" aria-label="Annotatie bewerken" disabled>
<p id="annotation-status" role="status" aria-live="polite"></p>'''+context_panel+'''
<section id="annotation-simple" aria-labelledby="annotation-simple-heading"><h3 id="annotation-simple-heading" tabindex="-1">Selecteer de uitspraak in de bron</h3>
<dl id="annotation-simple-rows"></dl>
<p id="annotation-simple-status" role="status" aria-live="polite"></p><ul id="annotation-simple-notes"></ul></section>
<p id="annotation-suggestion-note" role="status" aria-live="polite"></p>
<p id="annotation-conflict" hidden><a id="annotation-conflict-link" target="_blank" rel="noopener">Bestaande annotatie openen in een nieuw venster</a></p>
<section id="annotation-save-conflict" hidden><h3>Je werk en de opgeslagen versie verschillen</h3><p>Je aanwijzingen blijven hier staan. Vergelijk ze met de opgeslagen versie voordat je kiest wat je behoudt.</p><details><summary>Mijn huidige werk</summary><pre id="annotation-local-work"></pre></details><a id="annotation-server-work" target="_blank" rel="noopener">Bekijk opgeslagen versie in een nieuw venster</a></section>
<button class="btn-secondary" type="button" id="annotation-retry" hidden>Opslaan opnieuw proberen</button>
<div class="annotation-task-actions"><button class="btn-primary" type="button" id="annotation-ready" hidden disabled>Opslaan</button><a class="btn-secondary annotation-icon-action" id="annotation-close-card" hidden aria-label="Sluit kaart" title="Sluit kaart"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/></svg></a><button type="button" class="btn-secondary annotation-icon-action annotation-discard" id="annotation-discard-card" hidden aria-label="Kaart verwijderen" title="Kaart verwijderen"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg></button><div id="annotation-discard-confirm" class="annotation-discard-confirm" role="group" aria-labelledby="annotation-discard-question" hidden><p id="annotation-discard-question">Kaart verwijderen? De uitspraak en de gekoppelde tekst verdwijnen uit je annotaties.</p><button type="button" class="btn-secondary annotation-discard" id="annotation-discard-yes">Verwijderen</button><button type="button" class="btn-secondary" id="annotation-discard-no">Annuleren</button></div></div>
</fieldset>
<section id="annotation-saved" aria-labelledby="annotation-saved-heading">
<label id="annotation-order-label" hidden>Volgorde
<select id="annotation-order"><option value="source">Bronvolgorde</option><option value="type">Per KO-type</option></select></label>
<h2 id="annotation-saved-heading">Opgeslagen annotaties</h2>
<div id="annotation-filters" role="group" aria-label="Status" hidden>
<button type="button" data-status="all">Alle</button>
<button type="button" data-status="draft">Concept</button>
<button type="button" data-status="ready">Gereed</button>
<label><input type="checkbox" id="annotation-open-only"> Met openstaande punten</label></div>
<div id="annotation-views" role="group" aria-label="Weergave" hidden>
<strong>Weergave</strong>
<button type="button" data-view="source">Bronvolgorde</button>
<button type="button" data-view="type">Per type</button>
<button type="button" data-view="recent">Laatst gewijzigd</button></div>
<p id="annotation-saved-summary" role="status" aria-live="polite">De opgeslagen annotaties worden geladen.</p>
<ol id="annotation-saved-list"></ol>
<div id="annotation-pages" role="group" aria-label="Lijstpagina" hidden>
<button type="button" data-delta="-1">Vorige</button><span></span>
<button type="button" data-delta="1">Volgende</button></div>
<button type="button" id="annotation-saved-previous" hidden>Eerdere annotaties</button>
<button type="button" id="annotation-saved-more" hidden>Meer opgeslagen annotaties</button>
<p id="annotation-saved-feedback" role="status"></p>
</section>
'''+history+'''
<div id="annotation-document-check-host">'''+panel+'''</div>
<p id="annotation-document-check-feedback" role="alert"></p>
</aside></div>
<script type="application/json" id="annotation-data">'''+data+'''</script><script type="module" src="'''+script_urls['editor.js']+'''"></script>'''
        return HTMLResponse(page(nav(actor,'selection')+'<section class="room">'+body+'</section>'+EDITOR_STYLE,title='Bron aanwijzen',
                                 stylesheets=('annotation-contents.css',)),
                            headers={'Cache-Control':'no-store', 'Link':editor_modules})

    @app.post('/annotations/structure')
    async def confirm_structure(request: Request):
        actor = await asyncio.to_thread(require, request)
        form = await request.form()
        document = str(form.get('document') or '')
        try:
            entries = [
                {'block_id': anchor, 'title': title, 'level': int(level)}
                for anchor, title, level in zip(form.getlist('anchor'), form.getlist('title'), form.getlist('level'),
                                                strict=True)
            ]
            await asyncio.to_thread(structure.confirm, console, actor_id=actor['account_id'], snapshot_id=document,
                                    extraction_hash=str(form.get('basis') or ''), entries=entries)
        except ConsoleError as exc:
            if exc.code not in {'annotation_structure_invalid', 'annotation_structure_stale',
                                'annotation_structure_conflict', 'annotation_structure_already_built'}:
                raise
            back = '/annotations?' + urlencode({'document': document})
            return HTMLResponse(page(nav(actor, 'selection') + '<section class="room"><h1>Inhoudsopgave niet opgeslagen</h1>'
                                     '<p>Open de werkplek opnieuw om de actuele structuur te bekijken.</p>'
                                     f'<p><a href="{escape(back, quote=True)}">Terug naar het document</a></p></section>'),
                                status_code=400 if exc.code == 'annotation_structure_invalid' else 409,
                                headers={'Cache-Control': 'no-store'})
        except ValueError:
            return HTMLResponse('De inhoudsopgave is ongeldig. Open de werkplek opnieuw.', status_code=400)
        location = {'document': document}
        if form.get('annotation'):
            location['annotation'] = str(form['annotation'])
        return RedirectResponse('/annotations?' + urlencode(location), status_code=303)


    @app.post('/annotations/round')
    async def change_document_round(request: Request):
        actor = await asyncio.to_thread(require, request)
        form = await request.form()
        document = str(form.get('document') or '')
        location = '/annotations?' + urlencode({'document': document, 'overview': 'true'})
        try:
            generation = int(str(form.get('expected_generation', '')))
            revision = int(str(form.get('expected_round', '')))
        except ValueError:
            return JSONResponse({'message': 'Open de actuele werkplek en probeer opnieuw.'}, status_code=400)
        try:
            await asyncio.to_thread(document_check.transition, console, actor_id=actor['account_id'],
                                    snapshot_id=document, phase=form.get('phase'),
                                    expected_generation=generation, expected_round=revision)
        except ConsoleError as exc:
            if exc.code not in {'annotation_document_round_stale', 'annotation_document_round_unavailable',
                                'annotation_document_round_invalid', 'annotation_structure_confirmation_required',
                                'processing_attempt_in_progress'}:
                raise
            return JSONResponse({'message': 'De werkrevisie is gewijzigd. Open de actuele annotatiewerkplek.'},
                                status_code=409, headers={'Cache-Control': 'no-store'})
        if request.headers.get('accept') == 'application/json':
            return JSONResponse({'location': location}, headers={'Cache-Control': 'no-store'})
        return RedirectResponse(location, status_code=303)

    @app.post('/annotations/coverage')
    async def record_coverage(request: Request):
        actor = await asyncio.to_thread(require, request)
        form = await request.form()
        document = str(form.get('document') or '')
        basis = str(form.get('basis') or '')
        scope, section, fingerprint = (form.get(key) for key in ('scope', 'section', 'fingerprint'))
        error = None
        try:
            await asyncio.to_thread(section_coverage.write, console, actor_id=actor['account_id'],
                                    snapshot_id=document, basis=basis, scope=scope, section=section,
                                    fingerprint=fingerprint)
        except ConsoleError as exc:
            if exc.code not in {'annotation_coverage_invalid', 'annotation_coverage_stale',
                                'annotation_coverage_scope_closed', 'annotation_coverage_build_locked'}:
                raise
            error = exc.code
        location = '/annotations?' + urlencode({'document': document, 'overview': 'true'})
        if request.headers.get('accept') == 'application/json':
            offset = form.get('coverage_offset')
            if isinstance(offset, str) and offset.isdecimal() and len(offset) <= 9:
                state = await asyncio.to_thread(editor_read.coverage_view, console, actor_id=actor['account_id'],
                                                snapshot_id=document, offset=int(offset))
            else:
                state = await asyncio.to_thread(editor_state, actor, document, include_coverage=True)
            message = 'Sectie gemarkeerd als nagekeken.' if section else 'Reikwijdte opgeslagen.'
            if error == 'annotation_coverage_build_locked':
                message = 'De actieve bouw gebruikt deze reikwijdte en sectiecontroles.'
            elif error:
                message = 'De sectie is gewijzigd. Controleer de actuele inhoudsopgave.'
            return JSONResponse({'generation': state['generation'],
                                 'contents': confirmed_contents(state, document) if structure.KEY in state else '',
                                 'message': message},
                                status_code=409 if error else 200, headers={'Cache-Control': 'no-store'})
        if error:
            return HTMLResponse(page(nav(actor, 'selection') + '<section class="room"><h1>Dekking niet opgeslagen</h1>'
                                     f'<p><a href="{escape(location, quote=True)}">Open de actuele inhoudsopgave</a></p></section>'),
                                status_code=409, headers={'Cache-Control': 'no-store'})
        if isinstance(section, str):
            location += '#' + quote(section, safe='')
        return RedirectResponse(location, status_code=303)

    @app.get('/annotations/tree.js')
    def tree_script(request: Request):
        require(request)
        return Response(Path(__file__).with_name('human_annotation_tree.js').read_text(),
                        media_type='text/javascript', headers={'Cache-Control':'no-store'})

    @app.get('/annotations/editor.js')
    def script(request: Request):
        require(request)
        return Response(Path(__file__).with_name('human_annotation_editor.js').read_text(),media_type='text/javascript',headers={'Cache-Control':'no-store'})

    @app.get('/annotations/binding.mjs')
    def binding_script(request: Request):
        require(request)
        return Response(Path(__file__).with_name('human_annotation_binding.mjs').read_text(),media_type='text/javascript',headers={'Cache-Control':'no-store'})

    @app.post('/annotations/finalize')
    async def finalize_document(request: Request):
        actor = await asyncio.to_thread(require, request)
        form = await request.form()
        document = str(form.get('document') or '')
        from src.vorming import human_annotation_build_v1 as build
        try:
            generation = int(str(form.get('expected_generation') or ''))
        except ValueError:
            raise ConsoleError('annotation_command_invalid')
        try:
            receipt = await asyncio.to_thread(build.finalize, console, actor_id=actor['account_id'],
                snapshot_id=document, command_id=str(form.get('command_id') or ''),
                overview_hash=str(form.get('overview_hash') or ''), expected_generation=generation,
                expected_revision=str(form.get('expected_revision') or ''))
        except ConsoleError as error:
            if error.code in {'researcher_role_required', 'reviewer_not_named_on_snapshot'}:
                return HTMLResponse('Geen toegang tot deze bouwopdracht.', status_code=403,
                                    headers={'Cache-Control': 'no-store'})
            if error.code == 'not_authenticated':
                raise
            params = {'document': document, 'overview': 'true'}
            if form.get('annotation'):
                params['annotation'] = str(form['annotation'])
            return_url = '/annotations?' + urlencode(params) + '#annotation-document-check-title'
            guideline = console._envelope(document)['class'] == 'richtlijn'
            message = ERRORS.get(error.code, 'Afsluiten is niet gelukt. Je opgeslagen annotaties blijven bewaard.')
            if guideline and error.code == 'annotation_overview_stale':
                message = 'De selectie of het document is gewijzigd. Bekijk de actuele selectie voordat je bouwt.'
            body = '<h1>Document nog niet afgesloten</h1><p role="alert">'+esc(message)+'</p>'
            label = 'Open de actuele selectie' if guideline else 'Terug naar documentcontrole'
            body += '<p><a href="'+esc(return_url)+'">' + label + '</a></p>'
            return HTMLResponse(page(nav(actor,'selection')+'<section class="room">'+body+'</section>', title='Document controleren'),
                                status_code=409, headers={'Cache-Control':'no-store'})
        from src.vorming.worker_handover_v1 import native_attempt
        attempt = native_attempt(console, document, receipt['attempt_id'])
        if attempt and attempt['state'] == 'running':
            dispatcher.notify(document, attempt)
        return RedirectResponse('/annotations/build?'+urlencode({'document':document,'attempt':receipt['attempt_id']}), status_code=303)

    def build_state_label(attempt):
        if attempt['state'] == 'running':
            if attempt['dispatch_state'] == 'pending':
                return 'Wacht op verwerking'
            return 'Bezig · stap 4 van 4' if attempt.get('working_steps') == [4] else 'Bezig'
        if attempt.get('recovery_actions'):
            step = stopped_step(attempt)
            return f'Gestopt bij stap {step} · {BUILD_STEPS[step - 1]}' if step else 'Gestopt · stap onbekend'
        return 'Geslaagd' if attempt['state'] == 'succeeded' else 'Gestopt'

    def stopped_step(attempt):
        steps = {action['step'] for action in attempt['recovery_actions']}
        return next(iter(steps)) if len(steps) == 1 else None

    def build_status(actor, document, attempt, *, history=False):
        from src.vorming.human_annotation_build_read_v1 import status_overview
        return status_overview(console, actor, document, attempt, history=history)

    def show_build_time(value):
        from datetime import datetime, timezone
        if not value:
            return 'Niet vastgelegd'
        timestamp = datetime.fromisoformat(value) if isinstance(value, str) else value
        return ('<time datetime="' + esc(timestamp.isoformat()) + '">' +
                timestamp.astimezone(timezone.utc).strftime('%d-%m-%Y %H:%M UTC') + '</time>')

    @app.get('/annotations/build/recovery', response_class=HTMLResponse)
    def recovery_page(request: Request, document: str, kind: str, target: str):
        actor = require(request)
        attempt = request.query_params.get('recovery', '')
        item, recipients = recovery.management_detail(console, actor['account_id'], document, attempt, kind, target)
        headers = {'Cache-Control': 'no-store'}
        if not item:
            return HTMLResponse('Deze herstelactie is niet beschikbaar voor jouw account.', status_code=404, headers=headers)
        finding = item['finding']
        category = finding.get('category')
        reason = (f'<p>{esc(recovery.TECHNICAL_REASONS[category])}</p>'
                  if category else recovery_reasons(finding['codes']))
        values = {'document': document, 'attempt': attempt, 'kind': kind, 'target': target}
        fields = ''.join(f'<input type="hidden" name="{key}" value="{esc(value)}">' for key, value in values.items())
        options = ''.join(f'<option value="{esc(account["account_id"])}">{esc(account["display_name"])}</option>'
                          for account in recipients)
        action = 'Draag over voor herbouw' if item['operator_role'] == 'Technisch beheer' else 'Wijs een bevoegde behandelaar toe'
        body = '<h1>Herstelactie bouwopdracht</h1>' + reason
        body += f'<p>Toegewezen aan <strong>{esc(item["display_name"])}</strong> · {item["operator_role"]}</p>'
        step = finding.get('step', 2 if category is None else None)
        if step:
            body += f'<p>Stap {step} · {BUILD_STEPS[step - 1]}</p>'
        if recipients:
            if item['operator_role'] == 'Technisch beheer':
                body += '<p>Draag de opdracht over zodra de technische oorzaak is opgelost.</p>'
            body += (f'<form method="post" action="/annotations/build/recovery">{fields}'
                     '<label>Behandelaar <select name="recipient" required>'
                     '<option value="">Kies een bevoegde behandelaar</option>' + options + '</select></label>'
                     f'<p><button class="btn-primary" type="submit">{action}</button></p></form>')
        else:
            body += '<p>Wijs eerst een bevoegde researcher of reviewer aan volgens de bestaande afspraken voor dit document.</p>'
        body += ('<details><summary>Technische details</summary>'
                 f'<p>Meldcode: {esc(", ".join(finding["codes"]))}</p><p>Poging-ID: {esc(attempt)}</p>'
                 f'<p>Gestopt op {show_build_time(item["finished_at"])}</p></details>')
        return HTMLResponse(page(nav(actor, 'selection') + '<section class="room">' + body + '</section>',
                                 title='Herstelactie bouwopdracht'), headers=headers)

    @app.post('/annotations/build/recovery')
    def assign_recovery(request: Request, document: str = Form(...), attempt: str = Form(...),
                        kind: str = Form(...), target: str = Form(...), recipient: str = Form(...)):
        actor = require(request)
        if recovery.handoff(console, actor_id=actor['account_id'], snapshot_id=document, attempt_id=attempt,
                            kind=kind, target=target, recipient=recipient):
            return RedirectResponse('/', status_code=303)
        return HTMLResponse('Deze herstelactie of behandelaar is niet meer beschikbaar.',
                            status_code=409, headers={'Cache-Control': 'no-store'})

    @app.post('/annotations/build/authorize-recovery')
    def authorize_recovery(request: Request, document: str = Form(...), attempt: str = Form(...), reason: str = Form(...)):
        actor = require(request)
        console.authorize_processing_recovery(actor_id=actor['account_id'], snapshot_id=document,
                                              reason=reason, build_attempt_id=attempt)
        return RedirectResponse('/annotations?' + urlencode({'document': document, 'overview': 'true'})
                                + '#annotation-document-check-title', status_code=303)

    @app.get('/health/build-recovery', include_in_schema=False)
    def build_recovery_health():
        # A monitor outside PostgreSQL must treat an HTTP failure or timeout as unavailable.
        status = 200 if recovery.operational_ready(console) else 503
        return JSONResponse({'status': 'ok' if status == 200 else 'unavailable'}, status_code=status,
                            headers={'Cache-Control': 'no-store'})

    @app.get('/annotations/build/api')
    def get_build_status(request: Request, document: str, attempt: str = ''):
        envelope, selected, _ = build_status(require(request), document, attempt)
        result = {'title': envelope['title'], 'attempt_id': None}
        if selected:
            result.update(attempt_id=selected['attempt_id'], state=selected['state'],
                          message=build_state_label(selected), duration_seconds=selected['duration_seconds'],
                          current=selected['current'], started_at=selected['claimed_at'],
                          completed_steps=selected['completed_steps'], working_steps=selected['working_steps'],
                          wait_seconds=selected['wait_seconds'], active_seconds=selected['active_seconds'],
                          detail=ERRORS.get(selected['error_code'], ''))
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})

    @app.get('/annotations/build', response_class=HTMLResponse)
    def build_page(request: Request, document: str, attempt: str = ''):
        actor = require(request)
        envelope, selected, attempts = build_status(actor, document, attempt, history=True)
        title = 'Bouwopdrachten'
        body = '<h1>' + title + '</h1><p class="lead">' + esc(envelope['title'])
        if envelope.get('version'):
            body += ' · Bronversie ' + esc(envelope['version'])
        body += '</p>'
        if not selected:
            body += '<p>Er is nog geen bouwopdracht voor dit document.</p>'
        else:
            params = {'document': document, 'attempt': selected['attempt_id']}
            poll_url = '/annotations/build/api?' + urlencode(params)
            label = 'Laatste bouwopdracht' if selected['latest'] else 'Geselecteerde bouwopdracht'
            body += '<div class="annotation-build-layout">'
            if len(attempts) > 1:
                items = []
                for row in attempts:
                    link = '/annotations/build?' + urlencode({'document': document, 'attempt': row['attempt_id']})
                    current = ' aria-current="page"' if row['attempt_id'] == selected['attempt_id'] else ''
                    items.append(f'<li><a href="{esc(link)}"{current}><strong>{build_state_label(row)}</strong>'
                                 f' · {show_build_time(row["started_at"])}'
                                 f'<span>Annotatieversie {row["generation"]}</span></a></li>')
                body += (f'<details class="annotation-build-history" id="annotation-build-history">'
                         f'<summary>Eerdere pogingen ({len(attempts) - 1})</summary>'
                         '<nav aria-label="Bouwpogingen"><ul>' + ''.join(items) + '</ul></nav></details>')
            body += f'<article class="doc-card annotation-build-attempt"><h2>{label}</h2>'
            body += (f'<p id="annotation-build-status" class="banner" role="status" '
                     f'data-build-state="{esc(selected["state"])}" data-status-url="{esc(poll_url)}">'
                     f'{build_state_label(selected)}</p>')
            body += (f'<p class="annotation-build-meta">Annotatieversie {selected["generation"]} · '
                     f'Ingediend {show_build_time(selected["started_at"])} '
                     '<span id="annotation-build-timing">')
            if selected['wait_seconds'] is not None:
                body += f' · Wachttijd {selected["wait_seconds"]} s · Actieve bouwtijd {selected["active_seconds"]} s'
            elif selected['duration_seconds'] is not None:
                body += f' · Sinds indienen {selected["duration_seconds"]} s'
            body += '</span></p>'
            if not selected['current']:
                body += '<p class="banner warn">Deze opdracht hoort bij een eerdere bouw of annotatieversie.</p>'
            stop = ''
            recovery_actions = selected['recovery_actions']
            failed_step = stopped_step(selected)
            if selected['state'] not in {'running', 'succeeded'}:
                reason = ERRORS.get(selected['error_code'], '') or 'De bouw is gestopt. Je opgeslagen annotaties zijn bewaard.'
                stop = '<div class="annotation-build-stop">'
                if recovery_actions:
                    for task in recovery_actions:
                        stop += (f'<p>{esc(recovery.TECHNICAL_REASONS[task["category"]])}</p>'
                                 if task['category'] else recovery_reasons(task['codes']))
                        if not task['open']:
                            continue
                        if task['display_name']:
                            role = task['operator_role'] or ('Reviewer' if task['role'] == 'reviewer' else 'Researcher')
                            stop += f'<p>Toegewezen aan <strong>{esc(task["display_name"])}</strong> · {role}</p>'
                        else:
                            stop += '<p>Er is geen bevoegde behandelaar voor deze herstelactie.</p>'
                        if action := task['action']:
                            stop += f'<p><a class="btn-primary" href="{esc(action["href"])}">{action["label"]}</a></p>'
                else:
                    stop += f'<p id="annotation-build-detail">{esc(reason)}</p>'
                if not recovery_actions and selected['can_recover'] and selected['document_check']:
                    check = '/annotations?' + urlencode({'document': document, 'overview': 'true'})
                    check += '#annotation-document-check-title'
                    stop += f'<a class="btn-primary" href="{esc(check)}">Open Documentcontrole</a>'
                if any(task['category'] for task in recovery_actions):
                    stop += '<p>Je opgeslagen annotaties zijn bewaard.</p>'
                stop += ('<details><summary>Technische details</summary><dl>'
                         f'<div><dt>Meldcode</dt><dd>{esc(selected["error_code"] or "Niet vastgelegd")}</dd></div>'
                         f'<div><dt>Poging-ID</dt><dd>{esc(selected["attempt_id"])}</dd></div></dl></details></div>')
            elif selected['state'] == 'running':
                body += '<p id="annotation-build-feedback" class="muted" role="status" hidden></p>'
            if failed_step is None:
                body += stop

            body += '<ol class="annotation-build-steps" aria-label="Bouwstappen">'
            for number, name in enumerate(BUILD_STEPS, start=1):
                if number == failed_step:
                    step_state, step_label = 'stopped', 'Gestopt'
                elif number <= selected['completed_steps']:
                    step_state, step_label = 'complete', 'Afgerond'
                elif number in selected['working_steps']:
                    step_state, step_label = 'working', 'In uitvoering'
                else:
                    step_state, step_label = 'open', 'Nog niet bevestigd'
                body += (f'<li data-build-step="{number}" data-step-state="{step_state}">'
                         f'<span class="annotation-build-marker" aria-hidden="true">{number}</span>'
                         f'<div><strong>{name}</strong><span class="sr-only" data-step-label> · {step_label}</span>')
                if number == failed_step:
                    body += stop
                if number == 4 and selected['state'] == 'succeeded':
                    body += build_results(selected, document)
                body += '</div></li>'
            body += '</ol>'
            outline = selected['outline']
            if outline and outline['entries']:
                body += '<details><summary>Bevestigde inhoudsopgave</summary><ul>' + ''.join(
                    f'<li>{esc(row["title"])}</li>' for row in outline['entries']) + '</ul></details>'
            body += '</article></div>'
            body += f'<script src="{script_urls["build.js"]}" defer></script>'
        return HTMLResponse(page(nav(actor, 'selection') + '<section class="room annotation-build-room">' +
                            body + '</section>', title=title, stylesheets=('annotation-build.css',)),
                            headers={'Cache-Control': 'no-store'})

    @app.get('/annotations/build.js')
    def build_script(request: Request):
        require(request)
        return Response(Path(__file__).with_name('human_annotation_build_status.js').read_text(),
                        media_type='text/javascript', headers={'Cache-Control':'no-store'})

    @app.post('/annotations/source')
    async def prepare_source(request: Request):
        actor = await asyncio.to_thread(require, request)
        form = await request.form()
        from src.vorming import human_annotation_source_v1 as source
        document = str(form.get('document') or '')
        try:
            attempt, fresh = await asyncio.to_thread(source.reserve, console,
                actor_id=actor['account_id'], snapshot_id=document,
                command_id=str(form.get('command_id') or ''),
                expected_revision=str(form.get('expected_revision') or ''))
        except ConsoleError as exc:
            messages = {
                'annotation_source_not_received':'Deze bron valt onder een andere vormingsroute.',
                'annotation_source_storage_not_ready':'De bronvoorbereiding is nog niet beschikbaar. Laat de beheerder de opslag bijwerken.',
                'annotation_processing_in_progress':'Er loopt al een andere verwerking voor dit document. Open Documenten om de voortgang te bekijken.',
                'annotation_objects_stale':'Het document is gewijzigd. Open de bronpagina opnieuw voordat je verdergaat.',
                'processing_admission_closed':'Nieuwe voorbereidingen zijn tijdelijk gepauzeerd. Probeer het later opnieuw.',
                'processing_attempt_limit_reached':'Er zijn meerdere voorbereidingen gestopt. Laat de beheerder de oorzaak controleren voordat je opnieuw probeert.',
                'published_working_revision_immutable':'Deze versie is gepubliceerd. Bereid een nieuwe werkversie voor.',
                'published_objects_must_not_be_rewritten':'Deze versie is gepubliceerd. Bereid een nieuwe werkversie voor.',
                'annotation_existing_work_requires_takeover':'Dit document bevat al gevormd werk. Open de bestaande werkversie.',
            }
            from src.request_diagnostics_v1 import note_handled_error
            note_handled_error(exc.code)
            status = 403 if exc.code in {'researcher_role_required','reviewer_not_named_on_snapshot','not_authenticated'} else 409
            body = nav(actor,'selection')+'<section class="room"><h1>Bron kon niet worden voorbereid</h1><p class="banner warn" role="alert">'+esc(messages.get(exc.code,'De voorbereiding kon niet worden gestart. Open de bronpagina opnieuw en controleer het document.'))+'</p><p><a href="/annotations?'+esc(urlencode({'document':document}))+'">Terug naar de bronpagina</a></p></section>'
            return HTMLResponse(page(body,title='Bron voorbereiden'),status_code=status,headers={'Cache-Control':'no-store'})
        if attempt is not None and attempt['state'] == 'running':
            dispatcher.notify(document, attempt)
        return RedirectResponse('/annotations?'+urlencode({'document':document}),status_code=303)

    @app.get('/annotations/api')
    def get(request: Request, document: str, source_work: bool = False, objects_revision: str = ''):
        actor = require(request)
        # Forms keep the complete document-check revision. A windowed editor compares
        # its own object witness on both sides of that full read before displaying it.
        compact = source_work and objects_revision.startswith(editor_read.WITNESS)
        before = editor_read.basis(console, actor_id=actor['account_id'], snapshot_id=document) if compact else None
        state = editor_state(actor, document, include_coverage=source_work, inspect_document=source_work)
        if source_work:
            output = {key: state[key] for key in ('working_revision_id', 'extraction_hash', 'generation',
                                                  'objects_revision', 'document_round', 'current_build')}
            if compact:
                after = editor_read.basis(console, actor_id=actor['account_id'], snapshot_id=document)
                if before != after or any(after[k] != state[k] for k in ('working_revision_id', 'extraction_hash', 'generation')):
                    return JSONResponse({'error': 'annotation_overview_stale'}, status_code=409, headers={'Cache-Control': 'no-store'})
                output['objects_revision'] = after['objects_revision']
            envelope = console._envelope(document)
            output['document_check_html'] = document_check_panel(
                state, document, actor=actor, guideline=envelope['class'] == 'richtlijn')
            output['workplace_route_html'] = workplace_route(state, envelope)
            if section_coverage.KEY in state:
                output['contents'] = confirmed_contents(state, document)
            state = output
        return JSONResponse(state, headers={'Cache-Control': 'no-store'})

    @app.get('/annotations/check')
    def check(request: Request, document: str, annotation: str, objects_revision: str | None = None):
        actor = require(request)
        try:
            result = domain.check_current(console, actor_id=actor['account_id'],
                snapshot_id=document, annotation_id=annotation, expected_objects_revision=objects_revision)
        except ConsoleError as exc:
            status = 403 if exc.code in {'not_authenticated','researcher_role_required','reviewer_not_named_on_snapshot'} else 409
            return JSONResponse({'error':exc.code,'message':ERRORS.get(exc.code,
                'De controle kon niet worden gelezen. Open de opgeslagen annotatie opnieuw.')},
                status_code=status, headers={'Cache-Control':'no-store'})
        result['findings'] = [{'code':code,'field':CHECK_FIELDS.get(code),'message':FINDINGS.get(code,
            UNKNOWN_FINDING)} for code in result.pop('codes')]
        result['signals'] = [{'code':code,'field':CHECK_FIELDS.get(code),'message':SIGNALS.get(code,
            'Metis kon een onderdeel van deze uitspraak niet vaststellen.')} for code in result.pop('signals')]
        return JSONResponse(result, headers={'Cache-Control':'no-store'})

    @app.post('/annotations/application-proposal/answer')
    async def application_answers(request: Request):
        # #1258 B5: counts of accepted and declined proposals per row, for telemetry only.
        from src.vorming.human_annotation_application_proposal_v1 import record_answers
        try:
            await asyncio.to_thread(require, request)
            record_answers(await request.json())
        except ConsoleError as exc:
            status = 403 if exc.code in {'not_authenticated','researcher_role_required','reviewer_not_named_on_snapshot'} else 422
            return JSONResponse({'error':exc.code}, status_code=status, headers={'Cache-Control':'no-store'})
        except ValueError:
            return JSONResponse({'error':'annotation_suggestion_invalid'}, status_code=422, headers={'Cache-Control':'no-store'})
        return JSONResponse({'recorded':True}, headers={'Cache-Control':'no-store'})

    @app.post('/annotations/application-proposal')
    @app.post('/annotations/suggest')
    async def suggest(request: Request):
        from starlette.concurrency import run_in_threadpool
        if request.url.path.endswith('/application-proposal'):
            from src.vorming.human_annotation_application_proposal_v1 import suggest as propose
        else:
            from src.vorming.human_annotation_suggestion_v1 import suggest as propose
        actor = await asyncio.to_thread(require, request)
        try:
            body = await request.json()
            result = await run_in_threadpool(propose, console, actor_id=actor['account_id'], request=body)
        except ConsoleError as exc:
            code = exc.code
            status = (403 if code in {'not_authenticated','researcher_role_required','reviewer_not_named_on_snapshot'}
                      else 409 if code == 'annotation_suggestion_stale'
                      else 422 if code in {'annotation_suggestion_invalid','annotation_suggestion_input_limit'} else 503)
            return JSONResponse({'error':code, 'message':
                'Het voorstel kon niet worden gemaakt. Je opgeslagen werk blijft bewaard. '
                'Probeer opnieuw of vul de betekenis zelf in.'}, status_code=status,
                headers={'Cache-Control':'no-store'})
        except ValueError:
            return JSONResponse({'error':'annotation_suggestion_invalid'}, status_code=422,
                headers={'Cache-Control':'no-store'})
        return JSONResponse(result, headers={'Cache-Control':'no-store'})

    @app.post('/annotations/api')
    async def save(request: Request):
        actor = await asyncio.to_thread(require, request)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({'error':'annotation_command_invalid','message':'Open de annotatie opnieuw.'},status_code=422)
        required = {'snapshot_id','command_id','annotation_id','expected_revision','expected_generation','extraction_hash','normalization','selection'}
        if not isinstance(body,dict) or not required <= set(body) or set(body) - required - {'expected_objects_revision'}:
            return JSONResponse({'error':'annotation_command_invalid','message':'Open de annotatie opnieuw.'},status_code=422)
        try:
            result = await asyncio.to_thread(domain.save, console, actor_id=actor['account_id'], **body)
        except ConsoleError as exc:
            code = exc.code
            status = 409 if code in {'annotation_write_conflict','annotation_command_conflict','annotation_representation_stale','annotation_client_contract_stale','annotation_objects_stale','annotation_historical_read_only','annotation_suggestion_stale'} else 422
            if code in {'not_authenticated','researcher_role_required','reviewer_not_named_on_snapshot'}:
                status = 403
            detail = {'error':code,'message':ERRORS.get(code,'Opslaan is niet gelukt. Controleer de bronselectie en probeer opnieuw.')}
            if isinstance(exc, domain.AnnotationCoreConflict):
                detail['conflicting_annotation_id'] = exc.conflicting_annotation_id
            return JSONResponse(detail,status_code=status)
        timing = request.headers.get('x-metis-annotation-timing')
        if timing:
            from src.console_performance_v1 import record_annotation_click
            record_annotation_click(timing, body['command_id'])
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.get('/annotations/original')
    def original(request: Request, document: str):
        actor = require(request)
        envelope = console._envelope(document)
        domain.authorize(console, actor['account_id'], envelope)
        _, data = console._verified_source_bytes(envelope)
        # Download rather than executing received HTML in the authenticated origin.
        return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="source"','Cache-Control':'no-store'})
