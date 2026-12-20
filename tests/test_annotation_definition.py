"""Verify definition proposals against the human field binder and its reader.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

import pytest

from src.object_taxonomy_v1 import normalize_visible_prose
from src.vorming.admission_gate_v1 import literal_field_codes, split_human_signals
from src.vorming.annotation_definition_v1 import is_complete, propose
from src.vorming.human_annotation_fields_v1 import bind_fields, bound_values


def selected(*parts):
    return [{'block_id': str(i), 'text': text, 'start': 12, 'end': 12 + len(text)} for i, text in enumerate(parts)]


def reread(rows, *, subject=None):
    before = deepcopy(rows)
    proposal = propose(rows)
    assert is_complete(rows)
    assert rows == before
    assert proposal['object_type'] == 'definition'
    assert proposal['recommendation_semantics'] is None
    assert proposal['open_points'] == []
    evidence = proposal['field_evidence']
    text = normalize_visible_prose(' '.join(row['text'] for row in rows))
    record = bind_fields(evidence, selected=rows, proposed_type='definition', candidate_text=text)
    values = bound_values(record, text=text, proposed_type='definition')
    assert values['type_evidence_spans'] == [text]
    assert values['subject_span'] == (subject or values['defined_term'])
    assert not {'scope_span', 'condition_span', 'target_group_span', 'recommendation_evidence_span'} & values.keys()
    codes = literal_field_codes({**values, 'candidate_text': text, 'proposed_type': 'definition'},
                                v3=True, check_locator=False)
    assert not split_human_signals(codes)[0]
    assert 'type_contract_incomplete' not in codes
    return values, evidence


def test_first_verb_and_entire_description_keep_original_code_points():
    term = 'Patiente\u0301nkaart'
    description = 'een 📋 kaart die voor de patiënt beschikbaar is.'
    rows = selected(f'  {term}\t is\n  {description}  ')
    values, fields = reread(rows)
    assert values['defined_term'] == term
    assert values['predicate_span'] == 'is'
    assert values['definiens_span'] == description
    assert fields['defined_term']['span'] == {'block_id': '0', 'start': 14, 'end': 14 + len(term)}
    assert fields['predicate_span']['span']['start'] == 16 + len(term)
    assert fields['definiens_span']['span']['end'] == rows[0]['end'] - 2


@pytest.mark.parametrize(('parts', 'predicate'), [
    (('Het zorgplan is een overzicht van afspraken.',), 'is'),
    (('Het zorgplan', 'is een overzicht van afspraken.'), 'is'),
    (('Het zorgplan is', 'een overzicht van afspraken.'), 'is'),
    (('Het zorgplan', 'is', 'een overzicht van afspraken.'), 'is'),
    (('Het zorgplan', 'een overzicht van afspraken.'), None),
    (('Het zorgplan: een overzicht van afspraken.',), None),
    (('Het zorgplan – een overzicht van afspraken.',), None),
    (('Onder Het zorgplan wordt verstaan: een overzicht van afspraken.',), 'wordt verstaan'),
    (('Het zorgplan wordt omschreven als een overzicht van afspraken.',), 'wordt omschreven als'),
])
def test_definition_can_cross_blocks_without_a_fabricated_span(parts, predicate):
    values, fields = reread(selected(*parts))
    assert values['defined_term'] == 'Het zorgplan'
    assert values['definiens_span'] == 'een overzicht van afspraken.'
    assert values.get('predicate_span') == predicate
    assert fields['defined_term']['span']['block_id'] == '0'
    assert fields['definiens_span']['span']['block_id'] == str(len(parts) - 1)


@pytest.mark.parametrize(('parts', 'predicate', 'subject'), [
    (('Onder valrisico verstaan we de kans om te vallen.',), 'verstaan', 'we'),
    (('Met valrisico bedoelen we de kans om te vallen.',), 'bedoelen', 'we'),
    (('Onder valrisico', 'verstaan wij de kans om te vallen.'), 'verstaan', 'wij'),
])
def test_inverted_definition_separates_term_from_grammatical_subject(parts, predicate, subject):
    values, fields = reread(selected(*parts), subject=subject)
    assert values['defined_term'] == 'valrisico'
    assert values['definiens_span'] == 'de kans om te vallen.'
    assert values['predicate_span'] == predicate
    assert fields['defined_term']['span']['start'] == 12 + parts[0].index('valrisico')
    assert fields['subject_span']['span']['block_id'] == str(len(parts) - 1)


@pytest.mark.parametrize('parts', [
    ('Huidletsel is een', 'beschadiging van de huid'),
    ('Huidletsel', 'beschadiging van de huid'),
])
def test_article_alone_never_becomes_a_description(parts):
    values, fields = reread(selected(*parts))
    assert values['definiens_span'] == 'beschadiging van de huid'
    assert fields['definiens_span']['span']['block_id'] == '1'


def test_list_keeps_order_and_first_literal_description_even_in_one_discontinuous_block():
    introduction = 'Een afgebakend tijdvak met beide kenmerken:'
    rows = selected('Observatieperiode', introduction, '• De start is vastgelegd.', '• Het einde ligt vast.')
    rows[1].update(block_id='0', start=90, end=90 + len(introduction))
    values, fields = reread(rows)
    assert values['defined_term'] == 'Observatieperiode'
    assert values['definiens_span'] == introduction
    assert fields['definiens_span']['span'] == {'block_id': '0', 'start': 90, 'end': 90 + len(introduction)}
    assert fields['type_evidence_spans'] == {'core': True}
    assert 'predicate_span' not in values


def test_no_second_term_selection_for_separate_description():
    values, fields = reread(selected('Huidletsel', 'Een beschadiging van de huid.'))
    assert values['definiens_span'] == 'Een beschadiging van de huid.'
    assert fields['defined_term']['span'] == {'block_id': '0', 'start': 12, 'end': 22}


@pytest.mark.parametrize('parts', [
    ('Huidletsel',), ('Het zorgplan',), ('Het zorgplan.',), ('Een overzicht van afspraken.',),
    ('Contact met een zorgverlener.',), ('De huid wordt.',), ('Onderzoek naar de huid.',),
    ('Chronische', 'niet genezende wond.'), ('Chronische', 'pijn'), ('Chronische', 'pijn.'), ('Chronische', 'pijn is een symptoom.'),
    ('Beschadiging', 'van de huid.'), ('Smetten', 'In het verpleeghuis.'),
    ('Het zorgplan', 'Het zorgplan.'), ('Zorgplan is het zorgplan.',),
    ('Het zorgplan is',), ('Het zorgplan', 'is een'), ('Het zorgplan is ...',),
    ('Het zorgplan is een overzicht van',), ('Het zorgplan is een overzicht van afspraken?',),
    ('Observatieperiode', 'Een afgebakend tijdvak met beide kenmerken:'),
    ('is een overzicht van afspraken.',), ('...',), ('Valrisico is 1.',), ('Onder valrisico verstaan we',),
])
def test_partial_or_repeated_term_never_supplies_a_definition(parts):
    rows = selected(*parts)
    assert not is_complete(rows)
    proposal = propose(rows)
    assert proposal['open_points'] == [{'field': 'definiens_span', 'reason': 'definition_incomplete'}]
    assert proposal['field_evidence']['definiens_span'] == {'span': None, 'missing_reason': 'uncertain'}


def test_term_stays_bound_while_waiting_for_more_core_text():
    proposal = propose(selected('Huidletsel'))
    assert proposal['field_evidence']['defined_term']['span'] == {'block_id': '0', 'start': 12, 'end': 22}


@pytest.mark.parametrize('parts', [
    ('De kwetsbare huid verklaart de pijn.',),
    ('De huid wordt dagelijks gecontroleerd.',),
    ('De wond wordt verbonden.',),
    ('Controleer de huid dagelijks.', 'Bespreek de bevindingen.'),
])
def test_existing_manual_type_correction_does_not_invent_new_evidence(parts):
    rows = selected(*parts)
    assert is_complete(rows)
    proposal = propose(rows)
    assert proposal['open_points']
    assert proposal['field_evidence']['defined_term']['span'] is None
    assert proposal['field_evidence']['definiens_span']['span'] is None


def test_local_fields_still_reject_a_truncated_source_owner():
    rows = selected('Huidletsel', 'Een beschadiging van de huid.')
    rows[1]['end'] -= 1
    with pytest.raises(ValueError, match='source_bound_field_outside_candidate'):
        propose(rows)


@pytest.mark.parametrize(('term', 'description'), [
    ('Koorts', 'Verhoogde lichaamstemperatuur.'),
    ('Pijn', 'Onaangename gewaarwording die verbonden is met weefselschade.'),
])
def test_separate_description_can_be_short_or_contain_an_embedded_verb(term, description):
    values, _ = reread(selected(term, description))
    assert (values['defined_term'], values['definiens_span']) == (term, description)


def test_manual_evidence_cannot_split_a_word_repeat_a_term_or_use_context():
    def fields(term, meaning):
        return {'defined_term': {'span': term}, 'definiens_span': {'span': meaning}}

    rows = selected('Valrisico')
    term = {'block_id': '0', 'start': 12, 'end': 21}
    assert not is_complete(rows, fields(term, term))
    assert not is_complete(rows, fields(dict(term, end=15), dict(term, start=15)))
    assert not is_complete(rows, fields(term, dict(term, block_id='1')))
    assert not is_complete(selected('Valrisico', 'Valrisico'), fields(term, dict(term, block_id='1')))


@pytest.mark.parametrize('tail', ['is', 'een', 'is een', 'verwijst naar een'])
def test_manual_pair_needs_more_than_a_connector_or_article(tail):
    rows = selected('Koorts', tail)
    fields = {key: {'span': {k: row[k] for k in ('block_id', 'start', 'end')}}
              for key, row in zip(('defined_term', 'definiens_span'), rows, strict=True)}
    assert not is_complete(rows, fields)
