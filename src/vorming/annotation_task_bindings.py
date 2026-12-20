"""Validate the roles selected for exact source ranges on a finding card."""
import re

from src.vorming.human_annotation_contract_v1 import card_tasks, fail
from src.vorming.recommendation_semantics_v1 import source_strength_cues, source_verbal_strength_cues


_ADVICE_STRENGTH = re.compile(
    r'\b(?:(?:sterkte van (?:(?:deze|dit|de|het) )?(?:aanbeveling|advies)|'
    r'aanbevelingssterkte|adviessterkte)|(?:sterk|zwak) (?:aanbevolen|afgeraden|ontraden|geadviseerd)|'
    r'(?:aanbeveling|advies) (?:is )?(?:sterk|zwak))\b', re.I)


def _advice_strength(text):
    return (any(source_strength_cues(text)) or any(source_verbal_strength_cues(text))
            or _ADVICE_STRENGTH.search(text))


def checked_tasks(anchor, kind, status):
    """Retain the original label on a draft during a question change."""
    tasks = anchor['tasks']
    if (not isinstance(tasks, list) or not tasks or len(tasks) > 3
            or not all(isinstance(task, str) for task in tasks) or len(set(tasks)) != len(tasks)):
        fail('annotation_task_incompatible')
    options = card_tasks('factual_finding')
    if status == 'ready' and kind != 'factual_finding':
        fail('annotation_task_incompatible')
    for key in tasks:
        if key not in ('K06', 'K10', 'K12', 'K13'):
            fail('annotation_task_incompatible')
        task = options[key]
        if (task['role'] != anchor['role']
                or task.get('evidence_function') != anchor.get('evidence_function')):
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
        if 'K12' in anchor['tasks'] and _advice_strength(anchor['quote']):
            fail('annotation_task_incompatible')
