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
    if re.match(r'(?:van|voor|met|bij|in|naar|op|onder|door|uit)\b', text, re.IGNORECASE):
        return False
    # A separate sentence may contain a relative clause. A lower-case
    # continuation needs its own cue, e.g. 'beschadiging van de huid'.
    if text[:1].isupper():
        return len(_words(text)) >= 2
    return bool(re.match(r'\w+\s+(?:van|door|met|bij|in|na)\s+\w', text))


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


def _bound_pair(selected, evidence):
    """Manual bindings remain usable outside the grammar of local suggestions."""
    term = evidence.get('defined_term', {}).get('span')
    meaning = evidence.get('definiens_span', {}).get('span')
    if not term or not meaning or (term['block_id'] == meaning['block_id']
            and term['start'] < meaning['end'] and meaning['start'] < term['end']):
        return False

    def words(span):
        for row in selected:
            if row['block_id'] != span['block_id'] or not row['start'] <= span['start'] < span['end'] <= row['end']:
                continue
            start, end = span['start'] - row['start'], span['end'] - row['start']
            text = row['text']
            if ((start and text[start - 1].isalnum() and text[start].isalnum()) or
                    (end < len(text) and text[end - 1].isalnum() and text[end].isalnum())):
                return []
            part = text[start:end].strip()
            if _UNFINISHED.search(part) or _LINK.fullmatch(part.rstrip('.')):
                return []
            return _words(_ARTICLE.sub('', part))
        return []

    name, description = words(term), words(meaning)
    return bool(name and description and name != description)


def is_complete(selected, evidence=None):
    """Check core text and any explicit, non-overlapping manual bindings."""
    if not selected:
        return False
    if 'definiens_span' in _parts(selected) or _bound_pair(selected, evidence or {}):
        return True
    # Existing manual corrections can be independent statements with another
    # verb. Preserve them without inventing fields from the sentence.
    text = selected[0]['text'].strip()
    if (_LINK.search(text) or not has_terminal_sentence_boundary(text)
            or text.endswith(('?', '...')) or len(_words(text)) < 3):
        return False
    # Legacy cards can also contain complete passive statements. A bare
    # auxiliary without a participle does not complete the selection.
    if re.search(r'\s(?:wordt|worden|werd|werden)\s+(?:\w+\s+)*\w{3,}(?:d|t|en)[.!]$', text, re.IGNORECASE):
        return True
    return bool((IMPERATIVE_RE.match(text) and re.match(r'\w+\s+(?:de|het|een)\s+', text, re.IGNORECASE))
                or re.search(r'\s(?:verklaart|beschrijft|veroorzaakt|beïnvloedt)\s+\w', text, re.IGNORECASE))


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
