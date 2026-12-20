"""Validate the chosen functions of a single, already witnessed card range."""
import re

from src.vorming.human_annotation_contract_v1 import card_tasks, fail, relationship_id
from src.vorming.recommendation_semantics_v1 import (
    source_strength_cues,
    source_verbal_strength_cues,
)

_ADVICE_STRENGTH = re.compile(
    r'\b(?:(?:sterkte van (?:(?:deze|dit|de|het) )?(?:aanbeveling|advies)|'
    r'aanbevelingssterkte|adviessterkte)|(?:sterk|zwak) (?:aanbevolen|afgeraden|ontraden|geadviseerd)|'
    r'(?:aanbeveling|advies) (?:is )?(?:sterk|zwak))\b', re.IGNORECASE)

_TASKS = {key: spec for name in ('recommendation', 'definition', 'factual_finding')
          for key, spec in card_tasks(name).items()}

CONDITION_ROW = r'(?:Alleen bij |Voorwaarde: )[^\W_][^.!?;:\r\n]*\.?'

MESSAGES = {
    'annotation_condition_required': 'Selecteer de voorwaarde uit de vorige alinea en kies Toepassing → Voorwaarde.',
    'annotation_task_incompatible': 'Een eerdere koppeling past niet bij deze vraag. Controleer het label of kies de eerdere vraag.',
    'annotation_application_conflict': 'De toepassing en uitsluiting spreken elkaar tegen. Vergelijk beide passages en corrigeer de koppeling.',
}


def is_advice_strength(text):
    return (any(source_strength_cues(text)) or any(source_verbal_strength_cues(text))
            or _ADVICE_STRENGTH.search(text) is not None)


def evidence_functions(tasks):
    """Derive all relations from the recorded tasks, including a mixed rationale and study."""
    return sorted({function for key in tasks if (function := _TASKS[key].get('evidence_function'))})


def checked_tasks(anchor, kind, status):
    """Preserve distinct tasks on one relationship, regardless of arrival order."""
    tasks = anchor['tasks']
    if (not isinstance(tasks, list) or not tasks or len(tasks) > len(_TASKS)
            or not all(isinstance(task, str) for task in tasks) or len(set(tasks)) != len(tasks)):
        fail('annotation_task_incompatible')
    # A type change is saved as a draft before the worker corrects old labels.
    # Do not let such a label enter a confirmed card of another type.
    options = card_tasks(kind) if status == 'ready' else _TASKS
    if any(key not in options or options[key]['role'] != anchor['role'] for key in tasks):
        fail('annotation_task_incompatible')
    if anchor['role'] == 'evidence':
        # Older readers have one primary function. The task list retains every choice.
        functions = evidence_functions(tasks)
        expected = 'supported_by' if 'supported_by' in functions else 'explains'
        if anchor.get('evidence_function') != expected:
            fail('annotation_task_incompatible')
    elif anchor.get('evidence_function') is not None:
        fail('annotation_task_incompatible')
    return sorted(tasks)


def require_guideline_input(payload, previous, annotation_id):
    """Apply the current questions to live edits, never reclassify saved work."""
    if payload.get('disposition') is not None:
        return
    kind = payload['object_type']
    if not card_tasks(kind):
        if not previous or previous.get('object_type') != kind or previous.get('disposition') is not None:
            fail('annotation_client_contract_stale')
        if kind is None and payload['status'] != 'withdrawn':
            fail('annotation_client_contract_stale')
    if kind != 'recommendation':
        return
    # Older evidence did not distinguish rationale from considerations. Keep
    # its exact source and function until the annotator makes an explicit choice.
    def evidence(card):
        for anchor in card['ranges']:
            if anchor['role'] == 'evidence' and not anchor.get('tasks'):
                # The editor supplies the deterministic ID on first edit of a v1 card.
                yield {'relationship_id': relationship_id(annotation_id, anchor), **anchor}

    original = list(evidence(previous)) if previous else []
    if any(anchor not in original for anchor in evidence(payload)):
        fail('annotation_task_incompatible')


def validate_finding(selection):
    fields = selection.get('field_evidence')
    if not isinstance(fields, dict) or any(
            fields.get(name) != {'core': True} for name in ('type_evidence_spans', 'factual_claim_span')):
        fail('annotation_finding_incomplete')
    for anchor in selection['ranges']:
        if anchor['role'] != 'evidence':
            continue
        if not anchor.get('tasks'):
            fail('annotation_task_incompatible')
        if 'K12' in anchor['tasks'] and is_advice_strength(anchor['quote']):
            fail('annotation_task_incompatible')


# Compare explicit opposite statements about the same target. Keep narrower
# exclusions and local restrictions separate from general document context.
_PREFIX = re.compile(
    r'^(?:(?:rationale|voorwaarde|uitzondering): )?'
    r'(?:doe dit |dit |(?:deze |de )?(?:richtlijn|aanbeveling|bevinding) )?'
    r'(?:(?:geldt|is van toepassing) )?'
    r'(?P<qualifier>niet |behalve |uitgezonderd |alleen |uitsluitend )?'
    r'(?:(?:van toepassing )?(?:bij|voor|in|op) )?'
)


def check_application(ranges):
    positive, excluded = set(), set()
    for anchor in ranges:
        role = anchor['role']
        if role not in ('population', 'scope', 'condition', 'exception'):
            continue
        text = ' '.join(anchor['quote'].casefold().split()).strip(' .:;')
        prefix = _PREFIX.match(text)
        subject = text[prefix.end():]
        if not subject:
            continue
        if role == 'exception' or prefix['qualifier'] in ('niet ', 'behalve ', 'uitgezonderd '):
            excluded.add(subject)
        else:
            positive.add(subject)
    if positive & excluded:
        fail('annotation_application_conflict')


def missing_leading_condition(payload, document_class, blocks):
    """Check only a standalone K04 line introducing the first statement of a section.

    A row following another statement may belong to that statement instead.
    The live card has the original preceding blocks, even when none were selected.
    """
    if document_class != 'richtlijn' or 'K04' not in card_tasks(payload.get('object_type')):
        return False
    ranges = payload['ranges']
    first = next((a for a in ranges if a['role'] == 'core'), None)
    if not first:
        return False
    index = next((i for i, b in enumerate(blocks) if b['block_id'] == first['block_id']), -1)
    if index < 1:
        return False
    lead, statement = blocks[index - 1:index + 1]
    if (lead.get('section_path') != statement.get('section_path')
            or lead.get('heading') == lead['text'] or statement.get('heading') == statement['text']
            or statement['text'][:first['start']].strip()
            or not re.fullmatch(CONDITION_ROW, lead['text'].strip(), re.IGNORECASE)):
        return False
    if index >= 2:
        previous = blocks[index - 2]
        if previous.get('section_path') == lead.get('section_path') and previous.get('heading') != previous['text']:
            return False
    required = lead['text'].strip().rstrip('.').casefold()
    if required in ('voorwaarde: geen', 'voorwaarde: niet van toepassing'):
        return False
    for a in ranges:
        if a['role'] in ('condition', 'context') and a['block_id'] == lead['block_id']:
            linked = lead['text'][a['start']:a['end']].strip().rstrip('.').casefold()
            if linked == required:
                return False
        if a['role'] == 'core' and a['block_id'] == statement['block_id']:
            literal = statement['text'][a['start']:a['end']].casefold()
            if re.search(r'(?<!\w)' + re.escape(required) + r'(?!\w)', literal):
                return False
    return True
