"""Validate the chosen functions of a single, already witnessed card range."""
import re

from src.vorming.human_annotation_contract_v1 import card_tasks, fail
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

MESSAGES = {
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
