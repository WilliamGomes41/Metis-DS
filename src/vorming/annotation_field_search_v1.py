"""One guideline field at a time, using literal, already verified source blocks."""
import re
from bisect import bisect_right

from src.console_error import ConsoleError
from src.vorming import annotation_document_search_v1 as document
from src.vorming import annotation_editor_read_v1 as editor
from src.vorming import annotation_source_window_v1 as source
from src.vorming import human_annotation_suggestion_v1 as meaning
from src.vorming.annotation_task_bindings import is_advice_strength
from src.vorming.semantic_passage_v1 import annotation_strength_label
from src.vorming.source_bound_fields_v3 import IMPERATIVE_RE

# K07 uses only the existing strength binder. A model cannot establish adjacency.
INSTRUCTION = {
    'K01': 'Zoek uitsluitend de expliciete doelgroep voor deze uitspraak. Geen gebruikers of studiedeelnemers.',
    'K02': 'Zoek uitsluitend de zorgomgeving van deze uitspraak. Behoud een smallere lokale setting.',
    'K03': 'Zoek uitsluitend het moment of de omstandigheid waarin deze uitspraak geldt.',
    'K04': 'Zoek uitsluitend noodzakelijke voorwaarden die de bron aan deze uitspraak verbindt.',
    'K05': 'Zoek uitsluitend expliciete uitzonderingen op deze uitspraak. Geen negatief advies.',
    'K06': 'Zoek uitsluitend de bij deze uitspraak bedoelde klinische criteria, met aanhef en volledige lijst.',
    'K08': 'Zoek uitsluitend de afsluitende afweging die tot deze aanbeveling leidt.',
    'K09': 'Zoek uitsluitend de afzonderlijke samenhangende argumenten voor deze aanbeveling.',
    'K10': 'Zoek uitsluitend onderzoeksresultaten of literatuurconclusies die deze uitspraak onderbouwen. '
           'Een gedeeld onderwerp volstaat niet.',
    'K11': 'Zoek uitsluitend insluitingen, uitsluitingen of onderscheidende criteria van dit exacte begrip.',
    'K12': 'Zoek uitsluitend de bewijskracht van deze bevinding bij deze uitkomstmaat, geen aanbevelingssterkte.',
    'K13': 'Zoek uitsluitend het expliciet toegeschreven deskundigenoordeel dat deze bevinding ondersteunt.',
}
# Outside the paragraph, only follow relevant sections in the same module.
_HEADINGS = {
    'K01': r'doelgroep|patiënten|toepassing',
    'K02': r'setting|toepassing',
    'K03': r'situatie|toepassing',
    'K04': r'voorwaarde|toepassing|rationale|afweging',
    'K05': r'uitzondering|toepassing|rationale|afweging',
    'K06': r'criteria|kenmerken|symptomen|diagnostiek',
    'K08': r'rationale|afweging|van bewijs naar aanbeveling',
    'K09': r'overweging|voorkeuren|kosten|haalbaarheid',
    'K10': r'wetenschappelijke onderbouwing|onderzoek|literatuur|conclusies',
    'K11': r'afbakening|begrippen|definitie|criteria',
    'K12': r'bewijskracht|grade|uitkomst|conclusies',
    'K13': r'deskundigen|werkgroep|expert',
}
_TOPIC = {
    'K01': document.TOPIC['population'],
    'K02': document.TOPIC['scope'],
    'K03': re.compile(r'\b(?:situatie|eerste contact|eerste bezoek|opname|ontslag|aanvang|tijdens|moment)\b'),
    'K04': re.compile(r'\b(?:mits|indien|alleen (?:als|bij|wanneer|indien)|uitsluitend (?:als|bij)|voorwaarde)\b'),
    'K05': re.compile(r'\b(?:tenzij|behalve|uitzondering|uitgezonderd|geldt niet (?:voor|bij|in))\b'),
    'K06': re.compile(r'\b(?:criteria|criterium|kenmerken|symptomen|combinatie (?:met|van))\b'),
    'K08': re.compile(r'\b(?:rationale|alles afwegend|afweging|doorslaggevend|afgewogen)\b'),
    'K09': re.compile(r'\b(?:overweging\w*|argument\w*|weegt .+ mee|haalbaarheid|patiëntvoorkeuren|kosten)\b'),
    'K10': re.compile(r'\b(?:studie\w*|onderzoek\w*|literatuur\w*|meta-analyse|review|resultaten)\b'),
    'K11': re.compile(r'\b(?:afbakening|valt|vallen|omvat|onderscheid\w*|uitsluit\w*|insluit\w*)\b'),
    'K12': re.compile(r'\b(?:bewijskracht|grade|zekerheid van het bewijs|kwaliteit van (?:het )?bewijs)\b'),
    'K13': re.compile(r'\b(?:deskundigen\w*|werkgroep|experts?)\b'),
}
_STUDY = re.compile(r'\b(?:studie\w*|onderzoek\w*|proefpersonen|literatuurzoekactie|richtlijn)\b')
_LINK = re.compile(r'\b(?:dit (?:advies|onderzoek)|deze (?:aanbeveling|bevinding|uitspraak)|hierop|daarom)\b')
_OUTCOME = re.compile(
    r'\b(?:(?:bewijskracht|grade|(?:kwaliteit|zekerheid) van (?:het )?bewijs) (?:voor|bij)|'
    r'effect op|invloed op|verband met) (?:de uitkomst(?:maat)? )?'
    r'([^.:;!?=]+?)(?= (?:is|was|blijft|onzeker|volgens grade)\b| \(grade\)|[.:;!?=]|$)')
_BARE_GRADE = re.compile(r'(?:bewijskracht|grade)(?: \(grade\))?[: ]+(?:zeer laag|laag|matig|hoog)\.?', re.IGNORECASE)
_LIST = re.compile(r'^\s*(?:[•–—-]|(\d+)[.)])\s+')
_UNFINISHED = re.compile(r'(?:\b(?:en|of|in combinatie met)|[,:])\s*$', re.IGNORECASE)
_DIRECT = {
    'K01': r'(?:Deze (?:aanbeveling|bevinding|uitspraak)|Dit advies) geldt voor \w.+',
    'K02': r'(?:Deze (?:aanbeveling|bevinding|uitspraak)|Dit advies) geldt (?:alleen )?(?:in|binnen) \w.+',
    'K03': r'(?:Doe dit |Dit geldt )(?:bij|tijdens|na|voor) \w.+',
    'K04': r'(?:Doe dit |Dit geldt )(?:alleen|uitsluitend) (?:als|indien|bij|wanneer) \w.+',
    'K05': r'(?:Een uitzondering geldt voor |Dit geldt niet (?:voor|bij) )\w.+',
    'K06': r'(?:Dit geldt bij de combinatie van |Klinische criteria: )\w.+',
    'K08': r'Rationale: \w.+',
    'K09': r'Overweging(?:en)?: \w.+',
    'K10': r'Wetenschappelijke onderbouwing: \w.+',
}


def _sections(nav, position, task):
    """Bound by heading identity and level, including when a title is repeated."""
    headings, starts = nav['headings'], nav['section_starts']
    index = bisect_right(starts, position) - 1
    end = starts[index + 1] if index + 1 < len(starts) else nav['total']
    start = starts[index] if index >= 0 else 0
    yield max(start, position - 4), min(end, position + source.SIZE + 1), True
    if index < 0:
        return
    level = headings[index]['level']
    for direction in (1, -1):
        for i in range(index + direction, len(headings) if direction > 0 else -1, direction):
            heading = headings[i]
            # Do not cross a parent, an unrelated sibling or a new statement.
            title = heading['title']
            if (heading['level'] < level or re.match(r'(?:module|aanbeveling|bevinding)\b', title, re.IGNORECASE)
                    or heading['level'] == level and not any(re.search(p, title, re.IGNORECASE) for p in _HEADINGS.values())):
                break
            if re.search(_HEADINGS[task], title, re.IGNORECASE):
                stop = starts[i + 1] if i + 1 < len(starts) else nav['total']
                yield starts[i], min(stop, starts[i] + source.SIZE + 1), False


def table_grade(record, blocks, core):
    """Use Docling's cell coordinates, never the order or proximity of flattened text."""
    if not record:
        return None
    outcome = ' '.join(a['quote'] for a in core).casefold()
    references = {(b['item_ref'], b['table_cell']): b['fragment_id'] for b in record['bindings']
                  if b.get('table_cell') is not None}
    by_id = {fid: block for block in blocks for fid in block['source_fragment_ids']}
    results = []
    for table in record['document'].get('tables', []):
        ref = table['self_ref']
        cells = table['data']['table_cells']
        if not any(references.get((ref, i)) in by_id for i in range(len(cells))):
            continue
        headings = [c for c in cells if c.get('column_header') and
                    re.fullmatch(r'(?:bewijskracht(?: \(GRADE\))?|GRADE)', c['text'].strip(), re.IGNORECASE)]
        if not headings:
            continue
        rows = [c for c in cells if c.get('row_header') and c['text'].strip()
                and re.search(r'(?<!\w)' + re.escape(c['text'].strip().casefold()) + r'(?!\w)', outcome)]
        if (len(rows) != 1 or len(headings) != 1 or rows[0].get('row_span') != 1
                or headings[0].get('col_span') != 1):
            return 'uncertain', []
        row, col = rows[0].get('start_row_offset_idx'), headings[0].get('start_col_offset_idx')
        if type(row) is not int or type(col) is not int:
            return 'uncertain', []
        matches = [(i, c) for i, c in enumerate(cells)
                   if c.get('start_row_offset_idx') == row and c.get('start_col_offset_idx') == col]
        if len(matches) != 1:
            return 'uncertain', []
        index, cell = matches[0]
        block = by_id.get(references.get((ref, index)))
        if (not block or len(block['source_fragment_ids']) != 1 or block['text'] != cell['text'].strip()
                or cell.get('row_span') != 1 or cell.get('col_span') != 1
                or not re.fullmatch(r'(?:zeer laag|laag|matig|hoog)', block['text'], re.IGNORECASE)):
            return 'uncertain', []
        results.append({'block_id': block['block_id'], 'start': 0, 'end': len(block['text']), 'quote': block['text']})
    if results:
        return ('found', results) if len(results) == 1 else ('uncertain', [])
    return None


def read_source(console, arguments, request, entry, core):
    """Read only verified ranges. No database transaction spans provider I/O."""
    task = request['task']
    with editor.capture_source(console, arguments['actor_id'], arguments['snapshot_id']) as (con, row, nav, header):
        basis = editor.captured_basis(console, con, row, arguments['expected_objects_revision'])
        meaning.require_basis(basis, request)
        ids = {a['block_id'] for a in core}
        positions = source.ordinals(con, nav, header, ids)
        if positions.keys() != ids:
            raise ConsoleError('annotation_representation_stale')
        position = max(positions.values())
        if position != positions[core[-1]['block_id']]:
            return [], [], ('uncertain', [])
        if task == 'K07':
            following = source.read_blocks(con, nav, header, start=position,
                                           end=min(position + 1 + document.MAX_RESULTS, nav['total']))
            ids.update(b['block_id'] for b in following)
            fragments = source.exact_fragments(console.workflow_document_store, con, row, nav, header, ids)
            label = annotation_strength_label(entry, fragments=fragments)
            if not label:
                return [], [], ('empty', [])
            block = next((b for b in following if b['block_id'] == label['label']['block_id']), None)
            if not block:
                return [], [], ('uncertain', [])
            start, end = label['label']['start'], label['label']['end']
            # Keep the whole standalone stamp, including terminal punctuation.
            if not block['text'][:start].strip() and not block['text'][end:].strip(' .!?:;,'):
                end = len(block['text'].rstrip())
            anchor = {'block_id': block['block_id'], 'start': start, 'end': end, 'quote': block['text'][start:end]}
            return following, [], ('found', [anchor])
        local, related = [], []
        for start, end, nearby in _sections(nav, position, task):
            room = document.MAX_PASSAGES - len(related)
            if room <= 0:
                break
            end = min(end, start + room)
            # Inspect one extra block inside this section only. A window cut
            # through a list must never result in a proposal for a partial list.
            peek = task == 'K06' and end < nav['total'] and end not in nav['section_starts']
            blocks = source.read_blocks(con, nav, header, start=start, end=end + int(peek))
            if (peek and _LIST.match(blocks.pop()['text'])
                    and (blocks[-1]['text'].rstrip().endswith(':') or _LIST.match(blocks[-1]['text']))):
                return [], [], ('uncertain', [])
            (local if nearby else related).extend(blocks)
        if task == 'K12' and row['content_kind'] == 'pdf':
            blocks = [*local, *related]
            fragments = source.exact_fragments(console.workflow_document_store, con, row, nav, header,
                                               {b['block_id'] for b in blocks})
            grade = table_grade(getattr(fragments, 'extraction_record', None), blocks, core)
            if grade:
                return local, related, grade
        return local, related, None


def _contains(phrase, text):
    return re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text) is not None


def _matches(task, quote, heading, core, term):
    text = quote.casefold()
    if 'andere aanbeveling' in text or 'ander advies' in text:
        return False
    if task in ('K01', 'K02', 'K03', 'K04', 'K05', 'K06') and _STUDY.search(text):
        return False
    if task == 'K01' and (document.READERS.search(text) or 'geldt niet voor' in text):
        return False
    if task == 'K02' and re.match(r'dit geldt voor ', text):
        return False  # A population qualified by location is not a separate setting.
    if task == 'K11' and not re.search(r'(?<!\w)' + re.escape(term) + r'(?!\w)', quote, re.IGNORECASE):
        return False
    if task in ('K12', 'K13'):
        if 'aanbeveling' in text or 'advies' in text or is_advice_strength(text):
            return False
        # A named outcome must belong to this literal claim. A substring in
        # another outcome (e.g. pijn in hoofdpijn) is insufficient.
        for outcome in _OUTCOME.findall(text):
            if not _contains(outcome.strip(), core):
                return False
    if task == 'K10' and not (_LINK.search(text) or re.search(_HEADINGS[task], heading, re.IGNORECASE)
                              or text.startswith(('wetenschappelijke onderbouwing:', 'dit blijkt uit'))):
        return False
    if task == 'K13' and not re.search(
            r'\b(?:volgens (?:de )?(?:deskundigen|werkgroep|experts)|deskundigenoordeel|'
            r'(?:deskundigen|werkgroep|experts) (?:vind\w+|menen|meent|oordel\w+|bevestig\w+|achten|acht))\b', text):
        return False
    if task == 'K09' and _TOPIC['K08'].search(text):
        return False
    return bool(_TOPIC[task].search(text) or
                task in ('K08', 'K09', 'K10') and re.search(_HEADINGS[task], heading, re.IGNORECASE))


def _value(quote):
    """Compare only after removing an explicit applicability prefix."""
    return re.sub(r'^(?:(?:(?:deze|de) (?:richtlijn|aanbeveling|bevinding|uitspraak)|dit advies|dit) geldt '
                  r'(?:voor |in )?|voor wie: |doelpopulatie: |setting: )', '', quote.casefold()).strip(' .')


def already_known(quote, confirmed, core):
    value = _value(quote)
    return value in {_value(q) for q in confirmed} or _contains(value, ' '.join(a['quote'] for a in core).casefold())


def _criteria_list(intro, block, section):
    """Offer one numbered choice, but bind each literal at its own position."""
    anchors = [intro]
    numbered = None
    for item in section[section.index(block) + 1:]:
        marker = _LIST.match(item['text'])
        if (item.get('section_path') != block.get('section_path') or item.get('heading') == item['text']
                or not marker):
            break
        if numbered is None:
            numbered = bool(marker[1])
        if numbered != bool(marker[1]) or (numbered and marker[1] != str(len(anchors))):
            return None
        anchors.append({'block_id': item['block_id'], 'start': 0, 'end': len(item['text']), 'quote': item['text']})
    if not 2 <= len(anchors) <= document.MAX_RESULTS or _UNFINISHED.search(anchors[-1]['quote']):
        return None
    joined = '\n'.join(anchor['quote'] for anchor in anchors)
    if len(joined) > document.MAX_CHARS:
        return None
    return {'quote': joined, 'anchors': anchors}


def _candidates(task, local, related, core, confirmed, term):
    last = next(i for i, block in enumerate(local) if block['block_id'] == core[-1]['block_id'])
    literal = ' '.join(a['quote'] for a in core).casefold()
    owner = local[last]
    following = []
    if not re.search(r'\w', owner['text'][core[-1]['end']:]):
        for block in local[last + 1:]:
            text = block['text'].strip()
            if IMPERATIVE_RE.match(text) and not text.casefold().startswith('doe dit '):
                break
            following.append(block)
    nearby = local[max(0, last - 1):last] + following
    seen = set()
    for block in [*nearby, *related]:
        heading = (block.get('section_path') or [''])[-1]
        if (block.get('heading') == block['text'] or block['block_id'] in seen
                or any(block['block_id'] == a['block_id'] for a in core)):
            continue
        direct = bool(following and block is following[0])
        text = block['text']
        # A multi-sentence argument has to keep its qualifications together.
        spans = [(0, len(text))] if task in ('K08', 'K09') else document.sentence_spans(text)
        for start, end in spans:
            quote = block['text'][start:end]
            if task == 'K12' and (not direct or start) and _BARE_GRADE.fullmatch(quote):
                continue  # Flattened neighbouring rows carry no outcome identity.
            if not _matches(task, quote, heading, literal, term) or already_known(quote, confirmed, core):
                continue
            row = {'block_id': block['block_id'], 'start': start, 'end': end, 'quote': quote}
            explicit = direct and task in _DIRECT and re.fullmatch(_DIRECT[task], quote, re.IGNORECASE)
            if task == 'K06' and quote.endswith(':'):
                adjacent = block in following
                section = following if adjacent else related
                group = _criteria_list(row, block, section) if block in section else None
                if group:
                    seen.update(a['block_id'] for a in group['anchors'])
                yield adjacent, group, heading
                continue
            if task == 'K06' and _LIST.match(text):
                # A detached list item without its lead-in is not a criterion on its own.
                yield False, None, heading
                continue
            yield bool(explicit), row, heading


def search(task, core, local, related, *, kind, term=None, confirmed=()):
    if term:
        term = re.sub(r'^(?:een|de|het)\s+', '', term, flags=re.IGNORECASE)
    direct, candidates = [], []
    budget = document.MAX_CHARS
    for explicit, row, heading in _candidates(task, local, related, core, confirmed, term):
        if row is None:
            return 'uncertain', []
        if explicit:
            direct.extend(row.get('anchors', [row]))
        elif len(candidates) < document.MAX_PASSAGES:
            budget -= len(heading) + len(row['quote'])
            if budget >= 0:
                candidates.append((row, heading))
    if len(direct) > document.MAX_RESULTS or sum(len(a['quote']) for a in direct) > document.MAX_CHARS:
        return 'uncertain', []
    if direct:
        return 'found', direct
    if task == 'K12' and len(candidates) > 1:
        return 'uncertain', []
    if not candidates:
        return ('uncertain' if budget < 0 else 'empty'), []
    if (sum(len(a['quote']) for a in core) > 8000 or len(core) > 8
            or sum(map(len, confirmed)) > document.MAX_CHARS):
        return 'uncertain', []
    context = {'object_type': kind, 'core': [{k: a[k] for k in ('block_id', 'start', 'end', 'quote')} for a in core]}
    if confirmed:
        context['confirmed'] = list(confirmed)
    status, rows = document.select_passages(
        'annotation_' + task, INSTRUCTION[task] +
        ' Kies uitsluitend passages die expliciet bij deze kern horen. Geef een al bevestigde gelijke waarde niet terug.',
        candidates, context=context)
    selected = [a for row in rows for a in row.get('anchors', [row])]
    if len(selected) > document.MAX_RESULTS:
        return 'uncertain', []
    return ('empty' if status == 'not_found' else status), selected
