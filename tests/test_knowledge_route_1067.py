"""#1067 part C: the route line tells where a knowledge object is and what happens next, from real state."""
import re

import pytest

from src.review.knowledge_object_state_v1 import (AFGEWEZEN, GEPUBLICEERD, GOEDGEKEURD, IN_REVIEW, INGETROKKEN,
                                                  TWEEDE_REVIEW, VERVANGEN)
from src.review.knowledge_route_v1 import annotation_route, review_route, route_html


def milestones(html):
    return re.findall(r'<li[^>]*>([^<]+)</li>', html)


def current(html):
    return re.search(r'<li aria-current="step">([^<]+)</li>', html).group(1)


def following(html):
    return re.search(r'<p class="ko-route-next">([^<]+)</p>', html).group(1)


def test_the_second_review_appears_only_when_it_applies():
    assert 'Tweede review' not in milestones(annotation_route(checking=False, second_review=False))
    assert milestones(annotation_route(checking=False, second_review=True)) == [
        'Inleveren', 'Annoteren', 'Documentcontrole', 'Bouwen', 'Review', 'Tweede review', 'Publicatie']


def test_earlier_milestones_are_marked_done_and_one_is_current():
    html = annotation_route(checking=True, second_review=False)
    assert current(html) == 'Documentcontrole'
    assert html.count('data-route-done') == 2 and html.count('aria-current') == 1


@pytest.mark.parametrize('kwargs,expected_current,expected_next', [
    (dict(checking=False, second_review=False), 'Annoteren', 'Ik ben klaar met dit document'),
    (dict(checking=True, second_review=False), 'Documentcontrole', 'Afronden en bouwen'),
    (dict(checking=True, second_review=False, finalized='running'), 'Bouwen', 'Daarna gaan ze naar de review'),
    (dict(checking=True, second_review=True, finalized='succeeded'), 'Review', 'de reviewer beoordeelt'),
])
def test_annotation_pages_say_what_follows(kwargs, expected_current, expected_next):
    html = annotation_route(**kwargs)
    assert current(html) == expected_current
    assert expected_next in following(html)


@pytest.mark.parametrize('state,kwargs,expected_current,expected_next', [
    (IN_REVIEW, dict(stage_second=False, required_second=False), 'Review', 'klaar voor publicatie'),
    (IN_REVIEW, dict(stage_second=False, required_second=True), 'Review', 'beoordeelt een tweede reviewer'),
    (TWEEDE_REVIEW, dict(stage_second=True, required_second=True), 'Tweede review', 'klaar voor publicatie'),
    (IN_REVIEW, dict(stage_second=False, required_second=False, rebuilding='saved'), 'Bouwen', 'Rond Documentcontrole af'),
    (IN_REVIEW, dict(stage_second=False, required_second=False, rebuilding='building'), 'Bouwen', 'komt terug in de review'),
    (GOEDGEKEURD, dict(stage_second=False, required_second=False), 'Publicatie', 'de uitgever controleert of het document gepubliceerd kan worden'),
    # Codex P2: approved once under a four-eyes review; the second approval is still missing.
    (GOEDGEKEURD, dict(stage_second=False, required_second=True, second_pending=True), 'Tweede review',
     'een tweede reviewer beoordeelt'),
    (GEPUBLICEERD, dict(stage_second=False, required_second=False), 'Publicatie', 'is gepubliceerd'),
    (AFGEWEZEN, dict(stage_second=False, required_second=False), 'Review', 'wordt niet gepubliceerd'),
    (VERVANGEN, dict(stage_second=False, required_second=False), 'Publicatie', 'nieuwere versie'),
    (INGETROKKEN, dict(stage_second=False, required_second=False), 'Publicatie', 'niet meer uitgeleverd'),
])
def test_review_card_says_what_follows_from_real_state(state, kwargs, expected_current, expected_next):
    html = review_route(state, **kwargs)
    assert current(html) == expected_current
    assert expected_next in following(html)


def test_the_line_adds_no_control():
    html = review_route(IN_REVIEW, stage_second=False, required_second=True)
    assert not re.search(r'<(button|a|input|select|form)\b', html)


def test_unknown_milestone_is_refused():
    with pytest.raises(ValueError):
        route_html('second_review', 'x', second_review=False)


def test_document_check_route_follows_the_real_build(tmp_path, production_console):
    """The open view selects the working step until the build takes over for this revision."""
    from contextlib import closing
    from starlette.testclient import TestClient
    from src.vorming import human_annotation_build_v1 as build
    from src.vorming import human_annotation_v1 as annotation
    from src.vorming.worker_handover_v1 import native_attempt
    from tests.production_support import application_for
    from tests.test_human_annotation_build_postgres import closing as build_command, open_document_check
    from tests.test_human_annotation_postgres import anchor, command
    from tests.test_human_annotation_review_postgres import candidate, correction_request, execute_build
    console = production_console(root=tmp_path)
    actor = console.create_account(username='route', password='route-secret-1067',
                                   roles=('researcher', 'reviewer'))['account_id']
    sid = console.receive_source(actor_id=actor, filename='route.html', content_type='text/html',
        data=b'<html><body><p>De huid wordt dagelijks gecontroleerd.</p></body></html>',
        ingest_kind='new', title='Route', version='1.0', date='2026-11-14', live_url='',
        class_='richtlijn', family='test', named_reviewers=[],
        review_choice={'contract': 'review-configuration-v2', 'option': 'uploader_sole',
                       'four_eyes_required': False, 'reviewers': [], 'readers': []})['snapshot_id']
    view = annotation.prepare(console, actor_id=actor, snapshot_id=sid, expected_revision=console.objects_revision(sid))
    request = command(view, ranges=[anchor(view, 'De huid wordt dagelijks')], status='ready')
    from src.vorming.human_annotation_v1 import TYPE_CORE_FIELDS
    from src.vorming.source_bound_fields_v3 import FIELDS
    fields = {key: {'span': None, 'missing_reason': 'uncertain'} for key in FIELDS}
    fields.update(type_evidence_spans={'core': True}, **{TYPE_CORE_FIELDS['explanation']: {'core': True}})
    request['selection'].update(object_type='explanation', field_evidence=fields)
    from tests.test_human_annotation_postgres import prior_guideline_card
    prior_guideline_card(console, actor, request)
    open_document_check(console, actor, sid)
    # Drive the native worker once, from its receipt. Only the HTTP handlers run in the client.
    with closing(TestClient(application_for(console))) as client:
        client.post('/login', data={'username': 'route', 'password': 'route-secret-1067'})
        def page(**params):
            response = client.get('/annotations', params={'document': sid, **params})
            assert response.status_code == 200
            return response.text

        def refreshed_check():
            response = client.get('/annotations/api', params={'document': sid, 'source_work': 'true'})
            assert response.status_code == 200
            return current(response.json()['workplace_route_html'])

        assert current(page(view='source')) == 'Annoteren'
        assert current(page(overview='true')) == refreshed_check() == 'Documentcontrole'
        receipt = build.finalize(console, actor_id=actor, **build_command(build.overview(console, actor_id=actor, snapshot_id=sid)))
        assert current(page(overview='true')) == refreshed_check() == 'Bouwen'
        console.execute_source_selection(actor_id=actor, snapshot_id=sid, attempt=native_attempt(console, sid, receipt['attempt_id']))
        built = candidate(console, sid)
        assert built['metadata']['human_annotation']['annotation_id'] == request['annotation_id']
        after = page(overview='true')
        assert current(after) == 'Review' and 'de reviewer beoordeelt' in following(after)
        assert current(page()) == refreshed_check() == 'Review'

        correction = correction_request(console, sid, request)
        correction['selection']['field_evidence']['subject_span'] = {'span': None, 'missing_reason': 'not_stated'}
        annotation.save(console, actor_id=actor, **correction)
        assert current(page(annotation=request['annotation_id'])) == 'Annoteren'
        assert current(page(overview='true')) == refreshed_check() == 'Documentcontrole'
        execute_build(console, actor, sid)
        assert candidate(console, sid)['object_id'] == built['object_id']
        assert current(page()) == refreshed_check() == 'Review'


@pytest.mark.parametrize('entries,bindings,current_build', [
    ([{'annotation_id': 'a', 'status': 'ready'}], {'a': {'pending': False}}, True),
    ([{'annotation_id': 'a', 'status': 'ready'}, {'annotation_id': 'b', 'status': 'withdrawn'}], {'a': {}}, True),
    # A new statement started after the build is unfinished document work.
    ([{'annotation_id': 'a', 'status': 'ready'}, {'annotation_id': 'b', 'status': 'draft'}], {'a': {}}, False),
    # A correction saved but not rebuilt.
    ([{'annotation_id': 'a', 'status': 'ready'}], {'a': {'pending': True}}, False),
    # A ready statement without its object.
    ([{'annotation_id': 'a', 'status': 'ready'}], {}, False),
    # Source text that is no statement never has an object, but must be ready.
    ([{'annotation_id': 'a', 'status': 'ready'}, {'annotation_id': 'h', 'status': 'ready',
      'disposition': {'role': 'structure', 'reason': 'heading'}}], {'a': {}}, True),
    ([{'annotation_id': 'a', 'status': 'ready'}, {'annotation_id': 'h', 'status': 'draft',
      'disposition': {'role': 'structure', 'reason': 'heading'}}], {'a': {}}, False),
])
def test_a_build_is_current_only_while_nothing_changed_since(entries, bindings, current_build):
    from src.review.knowledge_route_v1 import build_is_current
    assert build_is_current(entries, bindings) is current_build


def test_review_card_route_shows_the_four_eyes_review_chosen_at_intake(production_console, tmp_path):
    """Black-box: with four-eyes chosen at intake the first reviewer sees the second review coming."""
    from starlette.testclient import TestClient
    from tests.production_support import application_for
    from tests.test_second_review_reject_1064 import four_eyes
    console, _, sid, _, first, _, oid, _ = four_eyes(production_console, tmp_path)
    with TestClient(application_for(console)) as client:
        client.post('/login', data={'username': console._account(first)['username'], 'password': 'human-build-secret'})
        page = client.get('/review', params={'document': sid, 'object': oid}).text
    assert 'Tweede review' in milestones(page) and current(page) == 'Review'
    assert 'beoordeelt een tweede reviewer' in following(page)


@pytest.mark.parametrize('contract,option,four_eyes,reviewers,second', [
    # Codex P2: v1 two_others needs both named reviewers, with or without the four-eyes flag.
    ('review-configuration-v1', 'two_others', False, ['r1', 'r2'], True),
    ('review-configuration-v1', 'one_other', False, ['r1'], False),
    ('review-configuration-v1', 'one_other', True, ['r1'], True),
    ('review-configuration-v1', 'uploader_sole', False, [], False),
    ('review-configuration-v2', 'uploader_and_other', False, ['r1'], False),
    ('review-configuration-v2', 'uploader_and_other', True, ['r1'], True),
    ('review-configuration-v2', 'two_others', False, ['r1', 'r2'], False),
    ('review-configuration-v2', 'two_others', True, ['r1', 'r2'], True),
])
def test_the_route_shows_a_second_review_exactly_when_the_configuration_needs_two_approvals(
        contract, option, four_eyes, reviewers, second):
    from src.review.four_eyes_v1 import second_approval_required
    envelope = {'uploader_account_id': 'up', 'review_configuration': {
        'contract': contract, 'option': option, 'four_eyes_required': four_eyes, 'reviewers': reviewers,
        'readers': [], 'revision': 1, 'locked_at': '2026-11-14T00:00:00Z', 'source': 'chosen'}}
    assert second_approval_required(envelope) is second


@pytest.mark.parametrize('entries,second', [
    ([{'object_type': 'explanation', 'status': 'ready'}], False),
    ([{'object_type': 'explanation', 'status': 'ready'}, {'object_type': 'exception', 'status': 'draft'}], False),
    ([{'object_type': 'exception', 'status': 'withdrawn'}], False),
])
def test_the_document_route_counts_statements_that_need_a_second_review(entries, second):
    from src.review.four_eyes_v1 import document_requires_second_review
    envelope = {'uploader_account_id': 'up', 'review_configuration': {
        'contract': 'review-configuration-v2', 'option': 'one_other', 'four_eyes_required': False,
        'reviewers': ['r1'], 'readers': [], 'revision': 1, 'locked_at': '2026-11-14T00:00:00Z', 'source': 'chosen'}}
    assert document_requires_second_review(envelope, entries) is second
