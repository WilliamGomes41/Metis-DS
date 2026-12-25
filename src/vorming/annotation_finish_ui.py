"""Read-only guideline confirmation on the exact, complete build projection."""
from collections import defaultdict
from html import escape
from uuid import uuid4
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi.responses import HTMLResponse

from src.vorming.human_annotation_contract_v1 import card_tasks

GROUPS = {
    'recommendation': ('Aanbevelingen', 'aanbeveling'),
    'definition': ('Begripsomschrijvingen', 'begripsomschrijving'),
    'factual_finding': ('Kennisbevindingen', 'kennisbevinding'),
}
ROLES = dict(population='Specifieke doelgroep', condition='Voorwaarde', scope='Situatie',
             evidence='Onderbouwing', exception='Uitzondering', context='Aanvullende context',
             strength_label='Sterktelabel', core='Uitspraak')
MONTHS = 'januari februari maart april mei juni juli augustus september oktober november december'.split()
STYLE = Path(__file__).with_name('annotation_finish.css').read_text(encoding='utf-8')


def response(body, script, version='', status=200):
    return HTMLResponse(
        '<!doctype html><html lang="nl"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>Annotatie afronden</title><style>{STYLE}</style>'
        f'<script defer src="{escape(script)}"></script><body><main data-version="{escape(version)}">'
        f'<h1>Annotatie afronden</h1>{body}</main></body></html>',
        status_code=status, headers={'Cache-Control': 'no-store'})


def retry(script):
    return response('<p role="alert">De selectie kon niet worden geladen.</p>'
                    '<a class="primary" href="">Opnieuw proberen</a>', script, status=503)


def url(document, **params):
    return '/annotations?' + urlencode(dict(document=document, **params))


def return_position(blocks, query):
    """Only restore a known block and an in-bounds selection in that block."""
    block = next((b for b in blocks if b['block_id'] == query.get('block')), None)
    if not block:
        return {}
    position = {'block': block['block_id']}
    start, end = query.get('start', ''), query.get('end', '')
    if all(len(value) <= 10 and value.isdecimal() for value in (start, end)):
        if 0 <= int(start) < int(end) <= len(block['text']):
            position.update(start=int(start), end=int(end))
    return position


def source(document, anchor):
    return url(document, view='source', block=anchor['block_id'], start=anchor['start'], end=anchor['end']) + (
        '#' + quote(anchor['block_id'], safe=''))


def core(item):
    return [s for s in item['ranges'] if s['role'] == 'core'] or (
        [item['pending_range']] if item.get('pending_range') else [])


def pages(blocks, spans):
    numbers = dict.fromkeys(loc['page'] for span in spans
                            for loc in blocks[span['block_id']].get('locations', ()) if loc.get('page'))
    return 'Pagina ' + ', '.join(map(str, numbers)) if numbers else ''


def details(document, item, blocks, fields, author):
    spans = list(item['ranges'])
    if item.get('pending_range'):
        spans.append(item['pending_range'])
    if strength := item.get('recommendation_strength_label'):
        spans.append(dict(strength, role='strength_label'))
    tasks = card_tasks(item['object_type'])
    rows = []
    seen = set()

    def position(span):
        return span['block_id'], span['start'], span['end']

    def field(label, span):
        key, start, end = position(span)
        text = blocks[key]['text'][start:end]
        if text:
            seen.add(position(span))
            rows.append(f'<dt>{escape(label)}</dt><dd><a href="{escape(source(document, span))}">'
                        f'{escape(text)}</a></dd>')

    for span in spans:
        role = span['role']
        shared = span.get('shared') or any(link.get('accepted') and link.get('role') == role and position(link) == position(span)
                                          for link in item.get('document_links', ()))
        if role == 'core' and not shared and len(core(item)) == 1:
            seen.add(position(span))
            continue
        labels = [tasks[k]['label'] for k in span.get('tasks', ()) if k in tasks]
        label = ', '.join(labels) or ROLES.get(role, role)
        field(label + (' (gedeeld)' if shared else ''), span)
    for name, value in (item.get('field_evidence') or {}).items():
        span = value.get('span')
        if span and name in fields and position(span) not in seen:
            field(fields[name], span)
    if item.get('evidence_not_applicable'):
        rows.append('<dt>Onderbouwing</dt><dd>Niet van toepassing</dd>')
    name, date = author
    metadata = [pages(blocks, core(item)), name, f'{date.day} {MONTHS[date.month-1]}' if date else '']
    origin = ' · '.join(escape(s) for s in metadata if s)
    return ('<dl>' + ''.join(rows) + '</dl>' if rows else '') + (f'<p class="origin">{origin}</p>' if origin else '')


def group(kind, rows):
    title, singular = GROUPS[kind]
    line = f'{title}<b>{len(rows)}</b>'
    if not rows:
        return f'<div class="empty">{line}</div>'
    more = ''
    if len(rows) > 3:
        n = len(rows)-3
        more = (f'<button type="button" class="more">Toon de overige {n} '
                f'{singular if n == 1 else title.lower()}</button>')
    return (f'<details class="group" id="{kind}"><summary>{line}</summary>'
            + ''.join(rows[:3]) + more + ''.join(rows[3:]) + '</details>')


def render(state, position, authors, controls, ready, messages, fields, script, stale):
    document = state['snapshot_id']
    back = url(document, overview='true', finish='true', **position)
    resume = url(document, view='source', **position)
    blocks = {b['block_id']: b for b in state['blocks']}
    order = {key: i for i, key in enumerate(blocks)}
    groups = defaultdict(list)
    problems = defaultdict(list)
    notices = []
    repairs = []
    earlier = []
    for finding in state['inspection']['findings']:
        code = finding['code']
        message = messages.get(code, 'Controleer de opgeslagen annotatie en het bronbewijs.')
        if finding.get('annotation_id'):
            problems[finding['annotation_id']].append(message)
        elif finding.get('section'):
            href = url(document, view='source', block=finding['section']) + '#' + quote(finding['section'], safe='')
            notices.append(f'<a href="{escape(href)}">Controleer sectie {escape(finding["title"])}</a>')
        elif code != 'annotation_knowledge_required':
            notices.append(escape(message))
    entries = [e for e in state['entries'] if e['status'] != 'withdrawn' and not e.get('disposition') and core(e)]
    entries.sort(key=lambda e: min((order[s['block_id']], s['start']) for s in core(e)))
    total = len(entries)
    drafts = sum(e['status'] == 'draft' for e in entries)
    for item in entries:
        key, kind = item['annotation_id'], item.get('object_type')
        spans = core(item)
        text = escape(' '.join(s['quote'] for s in spans))
        card = escape(url(document, annotation=key, back=back)) + '#annotation-controls'
        reasons = problems.pop(key, [])
        if kind and kind not in GROUPS and not reasons and item['status'] == 'ready':
            earlier.append(f'<a href="{card}">Eerdere annotatie · {text}</a>')
        elif reasons or item['status'] != 'ready' or kind not in GROUPS:
            label = GROUPS[kind][1].capitalize() if kind in GROUPS else 'Eerdere annotatie' if kind else 'Nog geen type'
            location = escape(' · '.join(filter(None, (label, pages(blocks, spans)))))
            if item['status'] == 'draft':
                reasons = [reason for reason in reasons if reason != messages.get('annotation_not_ready')]
            reason = escape(' '.join(dict.fromkeys(reasons)))
            repairs.append(f'<a class="repair" id="repair-{escape(key)}" href="{card}"><strong>{location}</strong>{text}'
                           f'<small>{reason}</small></a>')
        if kind in GROUPS:
            body = details(document, item, blocks, fields, authors.get((key, item['revision']), (None, None)))
            groups[kind].append(
                f'<details class="statement" id="row-{escape(key)}"><summary>{text}</summary>'
                f'<div class="detail">{body}<div class="actions">'
                f'<a href="{escape(source(document, spans[0]))}">Bekijk in bron</a>'
                f'<a href="{card}">Naar annotatie</a></div></div></details>')
    for key, reasons in problems.items():
        href = url(document, annotation=key, back=back)
        notices.append(f'<a href="{escape(href)}">{escape(" ".join(dict.fromkeys(reasons)))}</a>')
    body = f'<p class="title">{escape(state["title"])}</p>'
    if stale:
        body += '<p role="alert">De selectie is gewijzigd. Controleer de actuele gegevens en rond opnieuw af.</p>'
    if not total:
        notices.insert(0, 'Er zijn nog geen kennisobjecten vastgelegd.')
    if drafts:
        notices.insert(0, ('Er is nog 1 concept.<br>Open het concept en rond het af in de annotatiekaart.'
                           if drafts == 1 else f'Er zijn nog {drafts} concepten.<br>'
                           'Open de concepten en rond ze af in de annotatiekaart.'))
    other = total - sum(map(len, groups.values()))
    if other > len(earlier):
        notices.append(f'Buiten de drie typen meegeteld: {other-len(earlier)}. Controleer het type in de annotatiekaart.')
    if notices or repairs:
        body += ('<div class="warning" role="alert">' + '<br>'.join(dict.fromkeys(notices or [
            'Controleer de volgende annotaties.'])) + '</div>' + ''.join(repairs))
    body += '<h2>Vastgelegde kennisobjecten</h2>' + ''.join(group(k, groups[k]) for k in GROUPS)
    if earlier:
        body += f'<p>Ook meegeteld uit een eerdere versie ({len(earlier)})</p>' + ''.join(earlier)
    body += f'<div class="total">Totaal<b>{total}</b></div>'
    if ready and total and not notices and not repairs:
        status = ('Het vastgelegde kennisobject is gereed' if total == 1 else
                  f'Alle {total} vastgelegde kennisobjecten zijn gereed')
        body += (f'<div class="ready" role="status">{status} voor beoordeling.</div>'
                 '<p class="hint">Wil je nog iets toevoegen of wijzigen? Ga dan terug naar annoteren.</p>'
                 + controls + f'<a class="back" href="{escape(resume)}">← Terug naar annoteren</a>')
    else:
        body += controls if not ready else ''
        body += f'<a class="primary" href="{escape(resume)}">Terug naar annoteren</a>'
    active = state.get('current_build')
    if active:
        href = '/annotations/build?' + urlencode(dict(document=document, attempt=active['attempt_id']))
        body += f'<a class="back" href="{escape(href)}">Bouwstatus</a>'
    if (coverage := state.get('section_coverage')) and not state['already_built'] and not (active and active['state'] == 'running'):
        full = coverage['scope'] == 'full'
        label = 'Alleen selectie vastleggen' if full else 'Dekking hele richtlijn controleren'
        body += ('<form method="post" action="/annotations/coverage">'
                 f'<input type="hidden" name="document" value="{escape(document)}">'
                 f'<input type="hidden" name="basis" value="{escape(coverage["basis"])}">'
                 '<input type="hidden" name="finish" value="true">'
                 f'<button name="scope" value="{"selection" if full else "full"}">{label}</button></form>')
    return response(body, script, document + ':' + state['working_revision_id'])


def build_controls(console, state, document, actor, guideline, *, finish=False):
    body = ''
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
                             f'<input type="hidden" name="document" value="{escape(document)}">'
                             f'<input type="hidden" name="attempt" value="{escape(str(active["attempt_id"]))}">'
                             '<label>Reden voor eenmalig herstel <input name="reason" required maxlength="1000"></label>'
                             '<p><button class="btn-primary" type="submit">Sta eenmalig herstel toe</button></p></form>')
    ready = state['can_finalize'] and not grant_required
    if ready:
        fields = {'document': document, 'command_id': str(uuid4()), 'overview_hash': state['overview_hash'],
                  'expected_generation': str(state['generation']), 'expected_revision': state['objects_revision']}
        if finish:
            fields['finish'] = 'true'
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(str(value))}">' for key, value in fields.items())
        action = 'Ga door met bouwen' if guideline else 'Afronden en bouwen'
        if finish:
            action = 'Annotatie afronden'
        pending = ' disabled' if guideline and not finish else ''
        body += ('<form method="post" action="/annotations/finalize" data-confirmed-document-build>'
                 + hidden + f'<button class="btn-primary" type="submit"{pending}>{action}</button></form>')
    return body, ready
