"""Literal proposals for a guideline recommendation chosen by the annotator."""
import re

from src.object_taxonomy_v1 import normalize_visible_prose
from src.vorming.human_annotation_fields_v1 import bind_fields
from src.vorming.literal_context_signals_v1 import leading_condition_cue
from src.vorming.recommendation_semantics_v1 import (
    is_source_strength_label, source_label_direction, source_literal_strength, source_strength_cues,
)
from src.vorming.source_bound_fields_v3 import FIELDS, IMPERATIVE_RE, TYPE_FIELDS


_NEGATION = re.compile(r'\b(?:geen|niet|nooit)\b', re.I)
# These cues can reverse the action. Leave their scope to the reviewer,
# both in the first instruction and in any later part of the selection.
_AMBIGUOUS = re.compile(
    r'\b(?:vermijd|ontraad|stop|voorkom|afgeraden|ontraden|noch|nimmer|geenszins|allerminst|achterwege)\b',
    re.I,
)


def _span(row, start, end):
    return {'block_id': row['block_id'], 'start': row['start'] + start, 'end': row['start'] + end}


def _direction(verb, complement):
    """A negative condition or subordinate clause is not a negative imperative."""
    if verb.casefold() in {'stop', 'voorkom'} or _AMBIGUOUS.search(complement):
        return None
    negatives = list(_NEGATION.finditer(complement))
    # A prohibition cannot supply the direction of a second instruction,
    # even when both were selected as a single source fragment.
    if negatives or verb.casefold() == 'vermijd':
        if re.search(r'[;!?]|\.\s|\bmaar\b', complement, re.I):
            return None
        clauses = re.split(r',|\b(?:en|of)\b', complement, flags=re.I)
        if any(IMPERATIVE_RE.match(clause.lstrip()) for clause in clauses[1:]):
            return None
    if not negatives:
        return 'against' if verb.casefold() == 'vermijd' else 'for'
    if len(negatives) > 1 or verb.casefold() == 'vermijd':
        return None
    if re.search(r'\b(?:niet|nooit)(?:[-‑]|\s+(?:alleen|uitsluitend|meer\s+dan|minder\s+dan|altijd)\b)',
                 complement, re.I):
        return None
    if negatives[0].start() == 0 or (
            re.fullmatch(r'[^,;.!?]+ niet', complement, re.I)
            and not re.search(r'\b(?:als|of|wanneer|indien|dat|tenzij|die)\b', complement, re.I)):
        return 'against'
    return None


def _action(first, text, fields):
    """Keep the original action and predicate intact, including split verbs and negation."""
    text = text.rstrip()
    if text.endswith('?'):
        return None
    start = len(text) - len(text.lstrip())
    if leading_condition_cue(text[start:]):
        condition = text[start:text.index(',')].rstrip()
        fields['condition_span'] = {'span': _span(first, start, start + len(condition)), 'missing_reason': None}
        start = len(text) - len(text.split(',', 1)[1].lstrip())
    action = text[start:]
    verb = IMPERATIVE_RE.match(action)
    if not verb:
        return None
    complement = action[verb.end():].lstrip().rstrip(' .!?;:')
    # “Onderzoek” is also a noun. Require an explicit object or question.
    if verb.group().casefold() == 'onderzoek' and not re.match(r'(?:de|het|een|of)\b', complement, re.I):
        return None
    goal = re.sub(r'^(?:geen|niet|nooit|alleen|dagelijks|wekelijks)\s+', '', complement, flags=re.I)
    goal = re.sub(r'\s+(?:niet|dagelijks|wekelijks|aan de hand van .+)$', '', goal, flags=re.I)
    if (not any(c.isalpha() for c in goal)
            or re.fullmatch(r'geen|niet|nooit|alleen|de|het|een', goal, re.I)
            or (verb.group().casefold() == 'gebruik' and complement.lower().startswith('van '))):
        return None
    evidence = _span(first, start, len(text))
    for field in ('predicate_span', 'recommended_action'):
        fields[field] = {'span': evidence, 'missing_reason': None}
    offset = text.index(goal, start + verb.end())
    fields['action_object_or_goal'] = {'span': _span(first, offset, offset + len(goal)), 'missing_reason': None}
    return _direction(verb.group(), complement)


def _imperative(selected, fields):
    first = selected[0]
    text = first['text']
    cues = [(row, cue) for row in selected for cue in source_strength_cues(row['text'])]
    if cues:
        # A reference to a strength elsewhere in the prose is not a label.
        row, cue = cues[0]
        if (len(cues) > 1 or row is not selected[-1] or
                not is_source_strength_label(row['text'][cue.start():])):
            return None
        if row is first:
            text = text[:cue.start()]
        elif row['text'][:cue.start()].strip():
            return None
    direction = _action(first, text, fields)
    if not direction:
        return None
    # Additional fragments stay part of the complete core. A second span may
    # contain an exception or even reverse the apparent direction of the first.
    for row in selected[1:]:
        if (_NEGATION.search(row['text']) or _AMBIGUOUS.search(row['text'])
                or direction == 'against' and IMPERATIVE_RE.match(row['text'].lstrip())):
            return None
    strength = strength_evidence = None
    if cues:
        row, cue = cues[0]
        if source_label_direction(cue.group()) not in (None, direction):
            return None
        strength = source_literal_strength(cue.group())
        strength_evidence = _span(row, cue.start(), cue.end())
    return {'direction': direction, 'direction_evidence': fields['recommended_action']['span'],
            'strength': strength, 'strength_status': 'explicit' if strength else 'not_stated',
            'strength_evidence': strength_evidence}


def propose(selected):
    """Read verified core fragments only. Separate labels remain with the existing label binder."""
    fields = {name: {'span': None, 'missing_reason': 'not_applicable'} for name in FIELDS}
    for name in ('predicate_span', 'subject_span', 'condition_span', 'actor_span',
                 'target_group_span', 'scope_span', *TYPE_FIELDS['recommendation']):
        fields[name]['missing_reason'] = 'uncertain'
    fields['type_evidence_spans'] = {'core': True}
    fields['recommendation_evidence_span'] = {'core': True}
    semantics = _imperative(selected, fields)
    bound = bind_fields(fields, selected=selected, proposed_type='recommendation',
                        candidate_text=normalize_visible_prose(' '.join(row['text'] for row in selected)))
    return {'object_type': 'recommendation', 'field_evidence': bound['evidence'],
            'recommendation_semantics': semantics, 'open_points': []}
