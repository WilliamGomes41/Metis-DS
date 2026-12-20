"""Literal evidence within a definition selected by the annotator."""
import re

from src.object_taxonomy_v1 import (
    has_terminal_sentence_boundary,
    normalize_visible_prose,
)
from src.vorming.human_annotation_fields_v1 import bind_fields
from src.vorming.source_bound_fields_v3 import FIELDS, IMPERATIVE_RE, TYPE_FIELDS

_LINK = re.compile(
    r'(?<!\S)(?P<verb>is|zijn|betekent|omvat|bestaat\s+uit|wordt\s+(?:gedefinieerd|omschreven)\s+als|'
    r'(?P<inverted>wordt\s+(?:verstaan|bedoeld)|(?P<active>verstaan|bedoelen)\s+(?P<subject>we|wij)))'
    r'(?=\s|:|$)|:|(?<!\S)[–—-](?=\s|$)', re.IGNORECASE,
)
_SEPARATOR = re.compile(r'[\s:]*')
_ARTICLE = re.compile(r'^(?:een|de|het)\s+', re.IGNORECASE)
_LIST_ITEM = re.compile(r'^(?:[•–—-]|\d+[.)])\s+')
_UNFINISHED = re.compile(r'\b(?:een|het|de|van|voor|met|bij|in|die|dat|waarbij|of|en|als)\b[. ]*$',
                         re.IGNORECASE)


def _span(row, start=0, end=None):
    """Trim in the original code points, before ordinary prose normalization."""
    part = row['text'][start:end]
    return {'block_id': row['block_id'], 'start': row['start'] + start + len(part) - len(part.lstrip()),
            'end': row['start'] + start + len(part.rstrip())}


def _words(text):
    return re.findall(r'\w+', text.casefold())


def _separate_description(text):
    """A second fragment could just be the rest of a compound term."""
    if _LIST_ITEM.match(text) or _ARTICLE.match(text):
        return True
    if _LINK.search(text.rstrip(':')) or re.match(r'(?:van|voor|met|bij|in)\b', text, re.IGNORECASE):
        return False
    return len(_words(text)) >= 3


def _term(first, link, end):
    start = 0
    if link and link['inverted']:
        prefix = re.match(r'\s*(?:onder|met)\s+', first['text'], re.IGNORECASE)
        if prefix:
            start = prefix.end()
    term = first['text'][start:end].strip()
    if not any(c.isalpha() for c in term) or _UNFINISHED.search(term) or has_terminal_sentence_boundary(term):
        return None, None
    return term, _span(first, start, end)


def _parts(selected):
    """A field must fit one selection. The whole ordered list stays in the core."""
    if not selected:
        return {}
    first = selected[0]
    link = _LINK.search(first['text'])
    end = link.start() if link else len(first['text'])
    index = 0 if link else 1
    if not link and len(selected) > 1:
        second = selected[1]['text']
        link = _LINK.match(second, len(second) - len(second.lstrip()))
    term, term_span = _term(first, link, end)
    if not term:
        return {}
    spans = {'defined_term': term_span}
    if index == len(selected):
        return spans
    row = selected[index]
    if not link and not _separate_description(row['text'].strip()):
        return spans
    offset = _SEPARATOR.match(row['text'], link.end() if link else 0).end()
    description = row['text'][offset:].rstrip()
    if description.casefold() in ('', 'een', 'de', 'het') and index + 1 < len(selected):
        row, offset = selected[index + 1], 0
        description = row['text'].strip()
    last = selected[-1]['text'].strip()
    meaning = _words(_ARTICLE.sub('', description))
    if (not meaning or meaning == _words(_ARTICLE.sub('', term)) or not any(c.isalpha() for c in description) or
            meaning in (['is'], ['zijn']) or
            last.endswith((':', '?', '…', '...', ',', ';')) or not _words(last) or _UNFINISHED.search(last)):
        return spans
    spans['subject_span'] = spans['defined_term']
    spans['definiens_span'] = _span(row, offset)
    if link and link['active']:
        spans['subject_span'] = _span(selected[index], *link.span('subject'))
        spans['predicate_span'] = _span(selected[index], *link.span('active'))
    elif link and link['verb']:
        spans['predicate_span'] = _span(selected[index], *link.span('verb'))
    return spans


def is_complete(selected):
    """Reject bare terms even when the caller supplied its own field positions."""
    if not selected:
        return False
    if 'definiens_span' in _parts(selected):
        return True
    # Existing manual corrections can be independent statements with another
    # verb. Preserve them without pretending to know their term or predicate.
    text = selected[0]['text'].strip()
    return bool(not _LINK.search(text) and has_terminal_sentence_boundary(text)
                and not text.endswith(('?', '...')) and len(_words(text)) >= 3
                and (IMPERATIVE_RE.match(text) or
                     re.search(r'\s\w+(?:t|en)\s+(?:de|het|een)\s+\w', text, re.IGNORECASE)))


def propose(selected):
    """Read verified core fragments only. Context remains a separate decision."""
    fields = {name: {'span': None, 'missing_reason': 'not_applicable'} for name in FIELDS}
    for name in ('predicate_span', 'subject_span', 'condition_span', *TYPE_FIELDS['definition']):
        fields[name]['missing_reason'] = 'uncertain'
    fields['type_evidence_spans'] = {'core': True}
    for name, span in _parts(selected).items():
        fields[name] = {'span': span, 'missing_reason': None}
    bound = bind_fields(fields, selected=selected, proposed_type='definition',
                        candidate_text=normalize_visible_prose(' '.join(row['text'] for row in selected)))
    missing = [] if fields['definiens_span']['span'] else [
        {'field': 'definiens_span', 'reason': 'definition_incomplete'}]
    return {'object_type': 'definition', 'field_evidence': bound['evidence'],
            'recommendation_semantics': None, 'open_points': missing}
