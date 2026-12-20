"""One exact source position may supply independently confirmed functions.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from uuid import uuid4

import pytest

from src.console_error import ConsoleError
from src.vorming import human_annotation_v1 as annotation
from src.vorming.annotation_task_bindings import (
    evidence_functions,
    missing_leading_condition,
)
from src.vorming.human_annotation_preview_v1 import _validate
from src.vorming.source_context_binding_v1 import validated_context
from tests import test_annotation_document_context_build as context_build
from tests.production_support import restart_production
from tests.test_annotation_document_context_build import (
    CHECK,
    EXCLUSION,
    LOCAL,
    RECORD,
    card,
    confirm,
    span,
)
from tests.test_human_annotation_postgres import anchor
from tests.test_human_annotation_review_postgres import execute_build

guideline = context_build.guideline


def validate(rows, kind='recommendation', status='ready'):
    source = {'core': CHECK, **{str(i): text for i, (text, *_) in enumerate(rows)}}
    blocks = {key: {'block_id': key, 'text': text} for key, text in source.items()}

    def ref(key, role):
        return {'block_id': key, 'start': 0, 'end': len(source[key]), 'quote': source[key], 'role': role}

    ranges = [ref('core', 'core')]
    for i, (_, role, tasks, function) in enumerate(rows):
        value = ref(str(i), role)
        if tasks is not None:
            value['tasks'] = tasks
        ranges.append({**value, 'evidence_function': function})
    return _validate({'status': status, 'object_type': kind, 'ranges': ranges}, blocks)


@pytest.mark.parametrize('tasks', [[], ['K08', 'K08'], ['K00'], ['K07'], ['K02'], 'K08', [{}], ['K10', 'K08']])
def test_task_is_not_an_unchecked_client_label(tasks):
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        validate([(LOCAL, 'evidence', tasks, 'explains')], status='draft')


def test_task_order_and_type_change_preserve_the_old_choice_until_correction():
    rows = [(LOCAL, 'evidence', ['K09', 'K08'], 'explains')]
    draft = validate(rows, 'definition', 'draft')
    assert draft['ranges'][1]['tasks'] == ['K08', 'K09']
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        validate(rows, 'definition')
    assert 'tasks' not in validate([(LOCAL, 'condition', None, None)])['ranges'][1]


@pytest.mark.parametrize('tasks', [['K08', 'K10'], ['K10', 'K08']])
def test_one_evidence_range_keeps_both_relations_and_a_compatible_primary_function(tasks):
    row = (LOCAL, 'evidence', tasks, 'supported_by')
    _, linked = validate([row])['ranges']
    assert linked['evidence_function'] == 'supported_by'
    assert linked['tasks'] == ['K08', 'K10']
    assert evidence_functions(linked['tasks']) == ['explains', 'supported_by']
    with pytest.raises(ConsoleError, match='annotation_task_incompatible'):
        validate([row], 'factual_finding')


@pytest.mark.parametrize(('include', 'exclude'), [
    ('Alleen bij acute brandwonden.', EXCLUSION),
    ('Rationale: Doe dit alleen bij jeuk.', 'De richtlijn geldt niet bij jeuk.'),
    ('Voor kinderen.', 'Niet voor kinderen.'),
    ('Bij huidletsel.', 'Behalve bij huidletsel.'),
])
def test_direct_contradiction_can_be_kept_for_correction_but_not_confirmed(include, exclude):
    rows = [(include, 'condition', ['K04'], None), (exclude, 'exception', None, None)]
    assert len(validate(rows, status='draft')['ranges']) == 3
    for order in (rows, rows[::-1]):
        with pytest.raises(ConsoleError, match='annotation_application_conflict'):
            validate(order)
    # A narrower exclusion does not invalidate a compatible general statement.
    validate([(include, 'condition', ['K04'], None), ('Niet bij ernstige infecties.', 'exception', None, None)])


def test_one_passage_retains_two_roles_and_independent_labels_after_build(guideline):
    console, scope, view = guideline
    request = card(view, CHECK, None, {})
    condition = dict(anchor(view, LOCAL, role='condition'), tasks=['K04'])
    evidence = dict(anchor(view, LOCAL, role='evidence', function='explains'), tasks=['K08', 'K09'])
    request['selection']['ranges'].extend([condition, evidence])
    request['selection']['field_evidence']['condition_span'] = {
        'span': span(condition), 'quote': LOCAL, 'missing_reason': None}
    result = annotation.save(console, actor_id=scope['actor_id'], **request)
    console = restart_production(console)
    assert annotation.save(console, actor_id=scope['actor_id'], **request) == result
    saved, = annotation.overview(console, **scope)['entries']
    links = saved['ranges'][1:]
    assert span(links[0]) == span(links[1]) and links[0]['relationship_id'] != links[1]['relationship_id']
    assert [a['tasks'] for a in links] == [['K04'], ['K08', 'K09']]
    stale = deepcopy(request)
    stale.update(command_id=str(uuid4()), expected_revision=result['revision'], expected_generation=result['generation'])
    del stale['selection']['ranges'][2]['tasks']
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        annotation.save(console, actor_id=scope['actor_id'], **stale)
    assert annotation.overview(console, **scope)['entries'] == [saved]
    execute_build(console, scope['actor_id'], scope['snapshot_id'])
    console = restart_production(console)
    obj, = [o for o in console.snapshot_objects(scope['snapshot_id']) if o.get('metadata', {}).get('human_annotation')]
    contexts = validated_context(obj, console.review_source_fragments(scope['snapshot_id']), obj['source']['source_checksum'])
    assert [(row['text'], row['annotation_role'], row['tasks']) for row in contexts] == [
        (LOCAL, 'condition', ['K04']), (LOCAL, 'evidence', ['K08', 'K09'])]


def test_document_exclusion_and_local_condition_remain_visible_after_refused_save(guideline):
    console, scope, view = guideline
    field = confirm(console, scope, view, 'exception', EXCLUSION)
    request = card(view, CHECK, None, {'exception': field})
    start = EXCLUSION.index('bij')
    local = dict(anchor(view, EXCLUSION, start=start, role='condition'), tasks=['K04'])
    request['selection'].update(status='draft')
    request['selection']['ranges'].append(local)
    receipt = annotation.save(console, actor_id=scope['actor_id'], **request)
    before = annotation.overview(console, **scope)
    assert [a['quote'] for a in before['entries'][0]['ranges']] == [CHECK, EXCLUSION, EXCLUSION[start:]]
    checked = annotation.check_current(console, **scope, annotation_id=request['annotation_id'])
    assert 'annotation_application_conflict' in checked['codes']
    ready = deepcopy(request)
    ready.update(command_id=str(uuid4()), expected_revision=receipt['revision'], expected_generation=receipt['generation'])
    ready['selection']['status'] = 'ready'
    with pytest.raises(ConsoleError, match='annotation_application_conflict'):
        annotation.save(console, actor_id=scope['actor_id'], **ready)
    assert annotation.overview(restart_production(console), **scope) == before

    # An explicitly declined document exception is not part of this card's application.
    ready['selection']['document_links'][0]['accepted'] = False
    ready['selection']['ranges'].pop(1)
    ready['command_id'] = str(uuid4())
    annotation.save(console, actor_id=scope['actor_id'], **ready)
    saved, = annotation.overview(restart_production(console), **scope)['entries']
    assert saved['status'] == 'ready' and saved['document_links'][0]['accepted'] is False
    assert [a['role'] for a in saved['ranges']] == ['core', 'condition']


@pytest.mark.parametrize('condition', [
    'Voorwaarde: de deelnemer heeft toestemming gegeven.',
    'Alleen bij toestemming van de deelnemer.',
])
def test_manual_confirmation_requires_the_preceding_condition(production_console, tmp_path, condition):
    from tests.test_annotation_field_search import _prepared

    core = 'Controleer het formulier.'
    html = f'<p>{condition}</p><p>{core}</p>'
    console, actor, before, _, _ = _prepared(production_console, tmp_path, html, core=core)
    scope = {'actor_id': actor, 'snapshot_id': before['snapshot_id']}
    draft, = before['entries']
    assert draft['status'] == 'draft'
    checked = annotation.check_current(console, **scope, annotation_id=draft['annotation_id'])
    assert 'annotation_condition_required' in checked['codes']
    ready = card(before, core, None, {})
    ready.update(annotation_id=draft['annotation_id'], expected_revision=draft['revision'])
    with pytest.raises(ConsoleError, match='annotation_condition_required'):
        annotation.save(console, actor_id=actor, **ready)
    console = restart_production(console)
    assert annotation.overview(console, **scope) == before

    linked = dict(anchor(before, condition, role='condition'), tasks=['K04'])
    ready['command_id'] = str(uuid4())
    ready['selection']['ranges'].append(linked)
    ready['selection']['field_evidence']['condition_span'] = {
        'span': span(linked), 'quote': condition, 'missing_reason': None}
    saved = annotation.save(console, actor_id=actor, **ready)
    console = restart_production(console)
    assert annotation.save(console, actor_id=actor, **ready) == saved
    after = annotation.overview(console, **scope)
    assert after['generation'] == before['generation'] + 1
    entry, = after['entries']
    assert entry['status'] == 'ready' and entry['revision'] == draft['revision'] + 1
    assert [a['quote'] for a in entry['ranges']] == [core, condition]
    assert entry['ranges'][1]['tasks'] == ['K04']


def test_leading_condition_respects_section_role_and_statement_boundaries():
    lead = {'block_id': 'a', 'text': LOCAL, 'section_path': ['Advies']}
    statement = {'block_id': 'b', 'text': CHECK, 'section_path': ['Advies']}
    core = {'block_id': 'b', 'role': 'core', 'start': 0, 'end': len(CHECK)}
    condition = {'block_id': 'a', 'role': 'condition', 'start': 0, 'end': len(LOCAL)}
    item = {'object_type': 'recommendation', 'ranges': [core]}
    blocks = [lead, statement]
    assert missing_leading_condition(item, 'richtlijn', blocks)
    assert missing_leading_condition({**item, 'object_type': 'factual_finding'}, 'richtlijn', blocks)
    assert not missing_leading_condition({**item, 'object_type': 'definition'}, 'richtlijn', blocks)
    assert not missing_leading_condition(item, 'protocol', blocks)
    for partial in ({**condition, 'end': 6}, {**condition, 'role': 'evidence'}, {**condition, 'block_id': 'c'}):
        assert missing_leading_condition({**item, 'ranges': [core, partial]}, 'richtlijn', blocks)
    for other in ({**lead, 'section_path': ['Ander advies']}, {**lead, 'heading': LOCAL},
                  {**lead, 'text': 'Voorwaarde: geen.'}, {**lead, 'text': 'Voorwaarde: niet van toepassing.'}):
        assert not missing_leading_condition(item, 'richtlijn', [other, statement])
    earlier = {**statement, 'block_id': 'c', 'text': RECORD}
    assert not missing_leading_condition(item, 'richtlijn', [earlier, *blocks])
    repeated = {**statement, 'text': 'Controleer dagelijks de huid alleen bij roodheid.'}
    full = {**core, 'end': len(repeated['text'])}
    assert not missing_leading_condition({**item, 'ranges': [full]}, 'richtlijn', [lead, repeated])
