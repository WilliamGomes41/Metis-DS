"""Question-specific tasks and local evidence for the existing annotation reader.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
from pathlib import Path

import pytest

from src.vorming.annotation_recommendation_v1 import propose
from src.vorming.human_annotation_contract_v1 import card_tasks
from src.vorming.human_annotation_fields_v1 import bind_fields
from src.vorming.source_bound_fields_v3 import recommendation_codes


def test_recommendation_tasks_keep_setting_and_situation_separate_in_the_same_row():
    tasks = card_tasks('recommendation')
    assert list(tasks) == [f'K{i:02}' for i in range(1, 11)]
    assert tasks['K02'] == {'label': 'Setting', 'role': 'scope'}
    assert tasks['K03'] == {'label': 'Situatie', 'role': 'scope'}
    assert [task['role'] for task in tasks.values()] == [
        'population', 'scope', 'scope', 'condition', 'exception', 'context',
        'strength_label', 'evidence', 'evidence', 'evidence']
    assert [(task['label'], task['evidence_function']) for task in tasks.values() if task['role'] == 'evidence'] == [
        ('Rationale', 'explains'), ('Overwegingen', 'explains'), ('Wetenschappelijke onderbouwing', 'supported_by')]
    assert not card_tasks(None) and not card_tasks('explanation')


def selected(*parts):
    return [{'block_id': str(i), 'text': text, 'start': 12, 'end': 12 + len(text)} for i, text in enumerate(parts)]


def bound(rows):
    proposal = propose(rows)
    text = ' '.join(row['text'] for row in rows)
    record = bind_fields(proposal['field_evidence'], selected=rows, proposed_type=proposal['object_type'],
                         candidate_text=text)
    fields = record['values']
    assert fields['recommendation_evidence_span'] == text
    assert fields['type_evidence_spans'] == [text]
    assert 'actor_span' not in fields and 'subject_span' not in fields
    assert not recommendation_codes({**fields, 'candidate_text': text}, context=[])
    return fields, proposal['recommendation_semantics']


@pytest.mark.parametrize('text,direction', [
    ('Controleer de huid dagelijks.', 'for'),
    ('Onderzoek de huid op wondjes.', 'for'),
    ('Gebruik geen zeep.', 'against'),
    ('Gebruik geen poeders of pasta’s bij de preventie van smetten.', 'against'),
    ('Gebruik dit middel niet.', 'against'),
    ('Overweeg alleen een crème bij een droge huid, tenzij de patiënt bezwaar heeft.', 'for'),
    ('Vermijd zeep.', 'against'),
])
def test_modality_restrictions_and_negative_advice_keep_exact_offsets(text, direction):
    fields, semantics = bound(selected(text))
    assert fields['recommended_action'] == fields['predicate_span'] == text
    assert semantics == {'direction': direction, 'direction_evidence': {'block_id': '0', 'start': 12,
                         'end': 12 + len(text)}, 'strength_status': 'not_stated',
                         'strength': None, 'strength_evidence': None}


def test_leading_negative_condition_does_not_reverse_the_action_or_imply_strength():
    text = 'Als de huid niet intact is, controleer de huid.'
    fields, semantics = bound(selected(text))
    assert fields['condition_span'] == 'Als de huid niet intact is'
    assert fields['recommended_action'] == 'controleer de huid.'
    assert fields['action_object_or_goal'] == 'de huid'
    assert semantics['direction'] == 'for'


def test_only_literal_strength_label_supplies_strength_and_is_outside_the_action():
    action = 'Gebruik geen zeep.'
    label = 'Sterk – tegen'
    text = action + ' ' + label
    fields, semantics = bound(selected(text))
    assert fields['recommended_action'] == action
    assert fields['action_object_or_goal'] == 'zeep'
    assert semantics['direction'] == 'against'
    assert semantics['strength_status'] == 'explicit' and semantics['strength'] == 'strong'
    assert semantics['strength_evidence'] == {'block_id': '0', 'start': 12 + len(action) + 1,
                                              'end': 12 + len(text)}


@pytest.mark.parametrize('parts', [
    ('Gebruik geen zeep. Sterk – voor',),
    ('Gebruik geen zeep. Sterk – tegen Zwak – tegen',),
    ('Controleer de huid.', 'Gebruik geen zeep.'),
    ('Gebruik geen zeep.', 'Controleer de huid.'),
    ('Gebruik geen zeep. Controleer de huid.',),
    ('Gebruik geen zeep; gebruik water.',),
    ('Gebruik geen zeep en controleer de huid.',),
    ('Gebruik geen zeep, maar breng een zalf aan.',),
    ('Vermijd zeep. Noteer de klachten.',),
    ('Gebruik noch zeep noch alcohol.',),
    ('Gebruik nimmer zeep.',),
    ('Gebruik zeep NIMMER.',),
    ('Gebruik geenszins zeep.',),
    ('Gebruik allerminst zeep.',),
    ('Houd de behandeling achterwege.',),
    ('Gebruik in geen geval zeep.',),
    ('Controleer de huid.', 'Gebruik noch zeep noch alcohol.'),
    ('Controleer de huid.', 'Gebruik nimmer zeep.'),
    ('Gebruik nimmer zeep. Sterk – voor',),
    ('Gebruik niet alleen zeep.',),
    ('Gebruik niet-steriele handschoenen.',),
    ('Gebruik niet meer dan twee druppels.',),
    ('Gebruik nooit meer dan twee druppels.',),
    ('Gebruik nooit minder dan twee druppels.',),
    ('Was de huid schoon?',),
    ('Controleer of de wond niet bloedt.',),
    ('Gebruik van zeep is omstreden.',),
    ('Gebruik geen',),
    ('Controleer de huid. Vermijd zeep.',),
    ('Bespreek de sterke aanbeveling in de literatuur.',),
    ('De richtlijn geeft geen aanbeveling.',),
])
def test_no_guessed_direction_when_unclear_or_conflicting(parts):
    result = propose(selected(*parts))
    assert result['object_type'] == 'recommendation'
    assert result['recommendation_semantics'] is None


@pytest.mark.parametrize('text', [
    'Onderzoek toont aan dat de behandeling effectief is.',
    'Onderzoek naar deze behandeling ontbreekt.',
])
def test_research_noun_is_not_an_imperative(text):
    result = propose(selected(text))
    assert result['recommendation_semantics'] is None
    for field in ('predicate_span', 'recommended_action', 'action_object_or_goal'):
        assert result['field_evidence'][field]['span'] is None


def test_second_selection_keeps_the_whole_statement_without_inventing_a_second_direction():
    parts = selected('Controleer de huid dagelijks.', 'Noteer de bevindingen.')
    fields, semantics = bound(parts)
    assert fields['recommended_action'] == parts[0]['text']
    assert fields['action_object_or_goal'] == 'de huid'
    assert semantics['direction'] == 'for'
    assert semantics['direction_evidence']['block_id'] == '0'


def test_smetten_diagnosis_keeps_complete_lists_and_their_connection():
    source = Path(__file__).parent / 'fixtures' / 'smetten-reference.json'
    diagnosis = json.loads(source.read_text())['modules'][2]['recs'][0]
    first, second = diagnosis['toelichting'][0]['text'].split(' In combinatie met ')
    fields, semantics = bound(selected(diagnosis['text'], first, 'In combinatie met ' + second))
    assert fields['recommended_action'] == diagnosis['text']
    assert fields['action_object_or_goal'] == 'de diagnose smetten'
    assert fields['recommendation_evidence_span'] == diagnosis['text'] + ' ' + diagnosis['toelichting'][0]['text']
    assert semantics['direction'] == 'for'
    assert semantics['strength'] is None
    assert 'target_group_span' not in fields
