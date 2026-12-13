# release-control-evidence: scope/belofte opslag toegang slop releasebewijs
from copy import deepcopy

import pytest

from src.operations_console_v1 import ConsoleError
from src.review.knowledge_path_v1 import content_reviewable
from tests.test_t12_publication_readiness_authority import _console
from tests.test_review_command_bounded_http_v1 import physical_state


def test_native_approval_requires_explicit_answers_without_domain_writes(tmp_path, production_console):
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    with pytest.raises(ConsoleError) as refused:
        console.review_object(actor_id=console._envelope(sid)['named_reviewers'][0],
            snapshot_id=sid, object_id=target['object_id'], decision='approve',
            confirmed_object_type='definition', suitability='ja', eindoordeel='goedkeuren',
            type_action='dit_klopt', expected_revision=console.objects_revision(sid))
    assert refused.value.code == 'review_assessment_required'
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


YES = {'version': 'review-assessment-v1', 'applicable': 'yes', 'complete': 'yes',
       'placed_correctly': 'yes'}


def _approval(console, sid, target, **values):
    return console.review_object(actor_id=console._envelope(sid)['named_reviewers'][0],
        snapshot_id=sid, object_id=target['object_id'], decision='approve',
        confirmed_object_type='definition', suitability='ja', eindoordeel='goedkeuren',
        type_action='dit_klopt', expected_revision=console.objects_revision(sid), **values)


@pytest.mark.parametrize('values,code', [
    ({'assessment': YES}, 'knowledge_evidence_required'),
    ({'assessment': {**YES, 'complete': 'adjust'}, 'evidence_not_applicable': True},
     'review_assessment_requires_three_yes'),
    ({'assessment': {**YES, 'applicable': 'adjust', 'complete': 'adjust', 'placed_correctly': 'adjust'},
      'evidence_not_applicable': True}, 'review_assessment_requires_three_yes'),
    ({'assessment': YES, 'evidence_not_applicable': 'false'}, 'supporting_evidence_choice_invalid'),
])
def test_approval_guards_refuse_before_any_object_binding_or_event_write(
        tmp_path, production_console, values, code):
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    with pytest.raises(ConsoleError) as refused:
        _approval(console, sid, target, **values)
    assert refused.value.code == code
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


def test_explicit_not_applicable_is_bound_to_the_saved_tuple_and_recorded_in_audit(
        tmp_path, production_console):
    from src.publication.publish_authorization_v1 import still_matches
    from src.review.ko_transitions_v1 import recorded_not_applicable
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    saved = next(row for row in console.snapshot_objects(sid) if row['object_id'] == target['object_id'])
    bindings = console.object_review_bindings(sid)
    own = [row for row in bindings if row['object_id'] == target['object_id']]
    assert len(own) == 1 and still_matches(own[0], saved)
    assert own[0]['assessment'] == YES
    assert recorded_not_applicable(saved, own)
    changed = deepcopy(saved)
    changed['content']['clean_text'] += ' Veranderd.'
    assert not recorded_not_applicable(changed, own)
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    event = next(row for row in events if row['event_type'].endswith('_review_approve'))
    assert event['details']['supporting_evidence'] == own[0]['supporting_evidence']
    before = deepcopy(physical_state(console, sid))
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


def test_negative_answers_cannot_replay_a_previous_approval(tmp_path, production_console):
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    with pytest.raises(ConsoleError) as refused:
        _approval(console, sid, target, assessment={**YES, 'complete': 'adjust'}, evidence_not_applicable=True)
    assert refused.value.code == 'review_assessment_requires_three_yes'
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


def test_renewed_same_tuple_saves_fresh_command_identity_for_exact_replay(tmp_path, production_console):
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    console._refresh_review_runtime()
    rows = console._bindings[sid]
    for row in rows:
        if row['object_id'] == target['object_id']:
            row['valid'] = False
            row['review_command_hash'] = 'old-historical-command'
    console._save_bindings()
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


def test_absent_new_facts_preserve_a_historical_exact_command_replay(tmp_path, production_console, monkeypatch):
    from src import integrity_kernel
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    original = integrity_kernel.stable_hash
    historical = []
    def capture(value):
        if isinstance(value, dict) and value.get('decision') == 'approve' and 'relation_choices' in value:
            historical.append(original({key: item for key, item in value.items()
                                        if key not in {'assessment', 'evidence_not_applicable'}}))
        return original(value)
    monkeypatch.setattr(integrity_kernel, 'stable_hash', capture)
    _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    assert historical
    console._refresh_review_runtime()
    for row in console._bindings[sid]:
        if row['object_id'] == target['object_id']:
            row['review_command_hash'] = historical[-1]
            row.pop('assessment', None)
            row.pop('supporting_evidence', None)
    console._save_bindings()
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    _approval(console, sid, target)
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


def test_actual_command_refuses_wrong_prepared_poststate_before_commit(tmp_path, production_console, monkeypatch):
    from src.review import review_workflow_v3 as module
    from tests.production_support import restart_production
    console, sid = _console(tmp_path, production_console=production_console)
    target = next(row for row in console.snapshot_objects(sid) if content_reviewable(row))
    original = module._apply_review_state
    def wrong_result(*args, **kwargs):
        rows, report = original(*args, **kwargs)
        for row in rows:
            if row['object_id'] == target['object_id']:
                row['governance']['validation_status'] = 'rejected'
        return rows, report
    monkeypatch.setattr(module, '_apply_review_state', wrong_result)
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    with pytest.raises(ConsoleError) as refused:
        _approval(console, sid, target, assessment=YES, evidence_not_applicable=True)
    assert refused.value.code == 'ko_transition_result_invalid'
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    restarted = restart_production(console)
    assert physical_state(restarted, sid) == before
    assert restarted.workflow_review_store.read_events_for_snapshots([sid]) == events


@pytest.mark.parametrize('kind', ['missing_answers', 'missing_evidence', 'explicit_conversion', 'structure'])
def test_path_to_node_enters_ko_guards_while_true_structure_remains_exempt(tmp_path, production_console, kind):
    from src.review.review_duty_v1 import authoritative_review_type
    from src.review.knowledge_object_state_v1 import is_knowledge_object
    from tests.test_v225_beslisboom_path import _console as boom_console, _accounts, _ingest_boom
    console = boom_console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = _ingest_boom(console, accounts)['snapshot_id']
    target = next(row for row in console.snapshot_objects(sid) if authoritative_review_type(row) == 'path')
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    kwargs = dict(actor_id=accounts['reviewer']['account_id'], snapshot_id=sid,
        object_id=target['object_id'], decision='approve',
        confirmed_object_type='path' if kind == 'structure' else 'node',
        type_action='type_wijzigen', expected_revision=console.objects_revision(sid))
    if kind in {'missing_evidence', 'explicit_conversion'}:
        kwargs['assessment'] = YES
    if kind == 'explicit_conversion':
        kwargs['evidence_not_applicable'] = True
    if kind.startswith('missing_'):
        with pytest.raises(ConsoleError) as refused:
            console.review_object(**kwargs)
        assert refused.value.code == ('review_assessment_required' if kind == 'missing_answers' else 'knowledge_evidence_required')
        assert physical_state(console, sid) == before
        assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    else:
        console.review_object(**kwargs)
        saved = next(row for row in console.snapshot_objects(sid) if row['object_id'] == target['object_id'])
        assert is_knowledge_object(saved, 'boom') is (kind == 'explicit_conversion')
        binding = next(row for row in console.object_review_bindings(sid)
                       if row['object_id'] == target['object_id'] and row.get('valid'))
        if kind == 'explicit_conversion':
            assert binding['assessment'] == YES
            assert binding['supporting_evidence']['applicability'] == 'not_applicable'
        else:
            assert 'assessment' not in binding and 'supporting_evidence' not in binding


@pytest.mark.parametrize('change_support', [False, True, 'contradictory_na'])
def test_real_support_repair_targets_final_versions_and_allows_approval_without_na(
        tmp_path, production_console, production_app, change_support):
    from tests.test_deterministic_review_repair_v1 import REPAIR_SUPPORT_RELATION
    from src.knowledge_relations_v1 import confirmed_knowledge_relations_of
    from src.review.knowledge_relation_review_v1 import relation_choice_value
    from tests.semantic_fixture_support import bind_fixture_selections
    console = production_console(root=tmp_path, source_store=tmp_path / 'sources',
        runtime=tmp_path / 'runtime', processing_binder=bind_fixture_selections)
    author = console.create_account(username='author', password='fixture-only', roles=('researcher',))
    reviewer = console.create_account(username='reviewer', password='fixture-only', roles=('reviewer',))
    texts = ['Oedeem is een ophoping van vocht.', 'Een observatie is een systematische waarneming.']
    bind_fixture_selections(console, [(text, 'definition') for text in texts])
    receipt = console.ingest(actor_id=author['account_id'], filename='definitions.html',
        data=('<h1>Begrippen</h1>' + ''.join('<p>' + text + '</p>' for text in texts)).encode(),
        content_type='text/html', ingest_kind='new', title='Begrippen', version='1.0',
        date='2026-11-06', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer['account_id']])
    sid = receipt['snapshot_id']
    objects = [row for row in console.snapshot_objects(sid) if content_reviewable(row)]
    support, claim = objects[:2]
    console.submit_review_resolution(actor_id=reviewer['account_id'], snapshot_id=sid,
        object_id=support['object_id'], expected_revision=console.objects_revision(sid),
        suitability='alleen_onderbouwing', comment='Deze passage onderbouwt deze claim.',
        repair_kind=REPAIR_SUPPORT_RELATION, claim_object_id=claim['object_id'])
    current = {row['object_id']: row for row in console.snapshot_objects(sid)}
    claim_now, support_now = current[claim['object_id']], current[support['object_id']]
    relations = confirmed_knowledge_relations_of(claim_now)
    supporting = next(row for row in relations if row['relation_type'] == 'supported_by')
    assert supporting['target_object_version'] == support_now['object_version']
    assert all((row.get('governance') or {}).get('validation_status') != 'revise'
               for row in console.snapshot_objects(sid))
    if change_support is True:
        console.confirm_object_type(actor_id=reviewer['account_id'], snapshot_id=sid,
            object_id=support['object_id'], confirmed_object_type='explanation',
            expected_revision=console.objects_revision(sid))
    before = deepcopy(physical_state(console, sid))
    def approve():
        return console.review_object(actor_id=reviewer['account_id'], snapshot_id=sid,
            object_id=claim['object_id'], decision='approve', confirmed_object_type='definition',
            suitability='ja', eindoordeel='goedkeuren', assessment=YES,
            relation_choices=[relation_choice_value(row) for row in relations
                              if row['relation_type'] in {'supported_by', 'explains'}],
            relation_review_ack=True, expected_revision=console.objects_revision(sid))
    if change_support == 'contradictory_na':
        before = deepcopy(physical_state(console, sid))
        events = console.workflow_review_store.read_events_for_snapshots([sid])
        with pytest.raises(ConsoleError) as refused:
            console.review_object(actor_id=reviewer['account_id'], snapshot_id=sid,
                object_id=claim['object_id'], decision='approve', confirmed_object_type='definition',
                suitability='ja', eindoordeel='goedkeuren', assessment=YES, evidence_not_applicable=True,
                relation_choices=[relation_choice_value(row) for row in relations
                                  if row['relation_type'] in {'supported_by', 'explains'}],
                relation_review_ack=True, expected_revision=console.objects_revision(sid))
        assert refused.value.code == 'supporting_evidence_choice_conflict'
        assert physical_state(console, sid) == before
        assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    elif change_support is True:
        with pytest.raises(ConsoleError) as refused:
            approve()
        assert refused.value.code in {'knowledge_relation_target_stale', 'knowledge_relation_target_version_mismatch'}
        assert physical_state(console, sid) == before
    else:
        approve()
        binding = next(row for row in console.object_review_bindings(sid)
                       if row['object_id'] == claim['object_id'] and row.get('valid'))
        assert binding['supporting_evidence']['applicability'] == 'linked'


@pytest.mark.parametrize('direction', ['outgoing', 'incoming'])
def test_explains_evidence_uses_claim_to_explanation_direction(tmp_path, production_console, direction):
    from src.knowledge_relations_v1 import build_knowledge_relation, CONFIRMED_FIELD, PROPOSED_FIELD
    from src.integrity_kernel import stamp_canonical_hashes
    from src.review.knowledge_relation_review_v1 import relation_choice_value
    from tests.semantic_fixture_support import install_fixture_history
    from tests.test_d4_3_human_relation_confirmation import _console as d4_console, _accounts, _ingest, _rows, REC, EXPL
    console = d4_console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = _ingest(console, accounts)['snapshot_id']
    objects = _rows(console, sid)
    claim, explanation = objects[REC], objects[EXPL]
    if direction == 'incoming':
        console.confirm_object_type(actor_id=accounts['reviewer']['account_id'], snapshot_id=sid,
            object_id=claim['object_id'], confirmed_object_type='explanation',
            expected_revision=console.objects_revision(sid))
        objects = _rows(console, sid)
        claim, explanation = objects[EXPL], objects[REC]
    relation = build_knowledge_relation(source_object_id=claim['object_id'],
        source_object_version=claim['object_version'], relation_type='explains',
        target_object_id=explanation['object_id'], target_object_version=explanation['object_version'])
    history = console._load_objects(sid)
    for row in history:
        if (row['object_id'], row['object_version']) == (claim['object_id'], claim['object_version']):
            row[CONFIRMED_FIELD] = [relation]
            row.pop(PROPOSED_FIELD, None)
            stamp_canonical_hashes(row)
        elif (row['object_id'], row['object_version']) == (explanation['object_id'], explanation['object_version']):
            row.pop(CONFIRMED_FIELD, None)
            row.pop(PROPOSED_FIELD, None)
            stamp_canonical_hashes(row)
    install_fixture_history(console, sid, history)
    target = claim if direction == 'outgoing' else explanation
    before = deepcopy(physical_state(console, sid))
    def approve():
        return console.review_object(actor_id=accounts['reviewer']['account_id'], snapshot_id=sid,
            object_id=target['object_id'], decision='approve', assessment=YES,
            confirmed_object_type='recommendation' if direction == 'outgoing' else 'explanation',
            relation_choices=[relation_choice_value(relation)] if direction == 'outgoing' else [],
            relation_review_ack=True, expected_revision=console.objects_revision(sid))
    if direction == 'incoming':
        with pytest.raises(ConsoleError) as refused:
            approve()
        assert refused.value.code == 'knowledge_evidence_required'
        assert physical_state(console, sid) == before
    else:
        approve()
        binding = next(row for row in console.object_review_bindings(sid)
                       if row['object_id'] == claim['object_id'] and row.get('valid'))
        assert binding['supporting_evidence']['applicability'] == 'linked'


@pytest.mark.parametrize('resolved', [False, True])
def test_existing_boom_candidate_requires_resolved_graph_before_approval(tmp_path, production_console, resolved):
    from src.review.knowledge_object_state_v1 import derive_ko_state
    from src.review.review_duty_v1 import authoritative_review_type
    from tests.test_decision_graph_chain import ingest, complete_graph, command
    from tests.test_v225_beslisboom_path import _console as boom_console, _accounts
    console = boom_console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = ingest(console, accounts)['snapshot_id']
    if resolved:
        console.update_decision_graph(**command(console, accounts, sid, 'resolve-before-review',
            graph=complete_graph(console, sid)))
    target = next(row for row in console.snapshot_objects(sid) if authoritative_review_type(row) == 'node')
    state = derive_ko_state(target, review_path='boom', bindings=console.object_review_bindings(sid),
        fragments=console.review_source_fragments(sid))
    assert state['state'] == ('Bewijs open' if resolved else 'Kandidaat')
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    def approve():
        return console.review_object(actor_id=accounts['researcher']['account_id'], snapshot_id=sid,
            object_id=target['object_id'], decision='approve', confirmed_object_type='node', type_action='dit_klopt',
            assessment=YES, evidence_not_applicable=True, expected_revision=console.objects_revision(sid))
    if resolved:
        approve()
        assert any(row['object_id'] == target['object_id'] and row.get('valid')
                   for row in console.object_review_bindings(sid))
    else:
        with pytest.raises(ConsoleError) as refused:
            approve()
        assert refused.value.code == 'ko_transition_refused'
        assert physical_state(console, sid) == before
        assert console.workflow_review_store.read_events_for_snapshots([sid]) == events


@pytest.mark.parametrize('require_second', [False, True])
def test_exact_boom_approval_replay_is_noop_and_new_facts_still_refuse(tmp_path, production_console, require_second):
    from src.review.knowledge_object_state_v1 import derive_ko_state
    from src.review.review_duty_v1 import authoritative_review_type
    from tests.test_v225_beslisboom_path import _console as boom_console, _accounts
    from tests.test_decision_graph_chain import ingest, complete_graph, command
    console = boom_console(tmp_path, production_console=production_console)
    people = _accounts(console)
    sid = ingest(console, people, 'required' if require_second else None)['snapshot_id']
    console.update_decision_graph(**command(console, people, sid, 'resolve-before-replay',
        graph=complete_graph(console, sid)))
    obj = next(row for row in console.snapshot_objects(sid) if authoritative_review_type(row) == 'node')
    values = dict(actor_id=people['researcher']['account_id'], snapshot_id=sid, object_id=obj['object_id'],
        decision='approve', confirmed_object_type='node', type_action='dit_klopt', suitability='ja',
        eindoordeel='goedkeuren', assessment=YES, evidence_not_applicable=True)
    old_revision = console.objects_revision(sid)
    console.review_object(**values, expected_revision=old_revision)
    saved = next(row for row in console.snapshot_objects(sid) if row['object_id'] == obj['object_id'])
    derived = derive_ko_state(saved, review_path='boom', bindings=console.object_review_bindings(sid))
    assert derived['invalid'] == []
    assert derived['state'] == (
        'Tweede review' if require_second else 'Goedgekeurd')
    before = deepcopy(physical_state(console, sid))
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    console.review_object(**values, expected_revision=console.objects_revision(sid))
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    for changed in [{'assessment': {**YES, 'complete': 'adjust'}}, {'comment': 'Een ander besluit.'},
                    {'interaction_evidence': {'assessment': {**YES, 'complete': 'adjust'}}}]:
        with pytest.raises(ConsoleError):
            console.review_object(**{**values, **changed}, expected_revision=console.objects_revision(sid))
        assert physical_state(console, sid) == before
        assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    with pytest.raises(ConsoleError) as stale:
        console.review_object(**values, expected_revision=old_revision)
    assert stale.value.code == 'snapshot_object_write_conflict'
    assert physical_state(console, sid) == before
