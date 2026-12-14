"""New review pages submit actual answers and show only exact durable results.

# release-control-evidence: scope/belofte opslag concurrent stale recovery
# release-control-evidence: toegang slop releasebewijs
"""
import re

import pytest
from fastapi.testclient import TestClient

from src.review.ko_receipt_ui_v1 import read_saved_review
from tests.production_support import restart_production
from tests.test_ko_receipt_ui import prepared
from tests.test_review_command_bounded_http_v1 import physical_state, bounded_post_only
from tests.test_review_command_freshness_v1 import system, participation, approve


def compact_submission(page):
    fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', page.text))
    return {**fields, 'review_action': 'approve', 'applicable': 'yes',
            'complete': 'yes', 'placed_correctly': 'yes', 'evidence_not_applicable': 'yes'}


def checked_answers(html):
    return re.findall(r'<input[^>]*name="(?:applicable|complete|placed_correctly)"[^>]* checked', html)


def test_compact_http_commit_standalone_bon_and_durable_answers(tmp_path, production_console, monkeypatch):
    console, sid, reviewer, obj, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    assert page.text.count('class="ko-question"') == 3
    assert not re.search(r'<form[^>]*\sdata-review-form', page.text)
    assert 'ko-review.css' in page.text
    assert 'data-document-assessment="not_evaluated"' in page.text
    assert f'/review?document={sid}&amp;task=contextual' in page.text
    assert not re.search(r'<input[^>]+type="radio"[^>]+checked', page.text)
    data = compact_submission(page)
    data.update(confirmed_object_type='definition', recommendation_direction='for')
    with bounded_post_only(console, sid, monkeypatch):
        saved = client.post('/review', data=data, follow_redirects=False)
    assert saved.status_code == 303, saved.text
    bon = client.get(saved.headers['location'])
    assert bon.status_code == 200
    assert 'data-review-receipt' in bon.text
    assert not re.search(r'<form[^>]*\sdata-ko-assessment-form', bon.text)
    assert 'data-ko-next-passage' in bon.text
    assert bon.text.count('data-answer="yes"') == 3
    receipt = read_saved_review(console, console._account(reviewer), sid, obj['object_id'], data['interaction_id'])
    assert receipt.object['confirmed_object_type'] == 'recommendation'
    assert receipt.object['confirmed_recommendation_semantics']['direction'] == 'against'
    answers = receipt.event['details']['review_interaction']['assessment']
    assert answers == {'version': 'review-assessment-v1', 'applicable': 'yes',
                       'complete': 'yes', 'placed_correctly': 'yes'}
    restarted = restart_production(console)
    reopened = read_saved_review(restarted, restarted._account(reviewer), sid, obj['object_id'], data['interaction_id'])
    assert reopened.event == receipt.event
    assert reopened.object == receipt.object
    stale = client.post('/review', data=data, follow_redirects=False)
    assert stale.status_code == 409
    assert 'data-review-receipt' not in stale.text
    assert 'data-ko-assessment-form' in stale.text
    assert len(checked_answers(stale.text)) == 3


@pytest.mark.parametrize('change', [{'complete': ''}, {'complete': 'adjust'}, {'applicable': 'true'}])
def test_incomplete_or_tampered_compact_http_never_mutates(tmp_path, production_console, monkeypatch, change):
    console, sid, _, _, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    before = physical_state(console, sid)
    response = client.post('/review', data={**compact_submission(page), **change}, follow_redirects=False)
    assert response.status_code == 400
    assert 'data-ko-assessment-form' in response.text
    assert 'data-review-receipt' not in response.text
    assert physical_state(console, sid) == before


def test_later_without_answers_has_no_durable_decision_or_bon(tmp_path, production_console, monkeypatch):
    console, sid, _, _, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    before = physical_state(console, sid)
    data = {key: value for key, value in compact_submission(page).items()
            if key not in {'applicable', 'complete', 'placed_correctly'}}
    result = client.post('/review', data={**data, 'review_action': 'later'}, follow_redirects=False)
    assert result.status_code == 303, result.text
    assert 'receipt_' not in result.headers['location']
    after = physical_state(console, sid)
    assert after['objects'] == before['objects']
    assert after['bindings'] == before['bindings']


def test_rejection_receipt_shows_the_saved_explanation(tmp_path, production_console, monkeypatch):
    from html import escape
    console, sid, reviewer, obj, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    comment = 'Voorwaarde ontbreekt: <script>geen uitvoerbare HTML</script> & opnieuw beoordelen.'
    data = {**compact_submission(page), 'review_action': 'reject', 'comment': comment}
    saved = client.post('/review', data=data, follow_redirects=False)
    assert saved.status_code == 303, saved.text
    receipt = read_saved_review(console, console._account(reviewer), sid, obj['object_id'], data['interaction_id'])
    assert receipt.event['details']['comment'] == comment
    bon = client.get(saved.headers['location'])
    assert bon.status_code == 200
    assert 'Besluit: <strong>afgewezen</strong>' in bon.text
    assert 'Jouw toelichting' in bon.text
    assert escape(comment) in bon.text
    assert comment not in bon.text


def test_second_review_keeps_exact_tuple_and_refuses_a_rejection_without_reason(system, production_app):
    from src.integrity_kernel import compute_canonical_object_hash
    console, _, accounts, sid, obj = system
    participation(console, accounts, sid, 'archive', accounts['reviewer']['account_id'])
    participation(console, accounts, sid, 'add_required', accounts['reviewer']['account_id'])
    approve(console, accounts, sid, obj)
    original = next(row for row in console.snapshot_objects(sid) if row['object_id'] == obj['object_id'])
    client = TestClient(production_app(console))
    client.post('/login', data={'username': 'reviewer', 'password': 'fixture-only'})
    first_client = TestClient(console._metis_test_application)
    first_client.post('/login', data={'username': 'researcher', 'password': 'fixture-only'})
    already_approved = first_client.get('/review', params={'document': sid, 'object': obj['object_id'], 'task': 'contextual'})
    assert 'Onafhankelijke tweede review' in already_approved.text
    assert re.search(r'<button[^>]+value="approve"[^>]+disabled', already_approved.text)
    page = client.get('/review', params={'document': sid, 'object': obj['object_id'], 'task': 'contextual'})
    assert 'Onafhankelijke tweede review' in page.text
    assert 'action="/review/second-review"' in page.text
    assert compact_submission(page)['return_task'] == 'second_review'
    # #1064: the second reviewer can reject, with a reason; without one nothing is stored.
    assert 'value="reject"' in page.text
    data = compact_submission(page)
    before = physical_state(console, sid)
    rejected = client.post('/review/second-review', data={**data, 'review_action': 'reject', 'comment': ''},
                           follow_redirects=False)
    assert rejected.status_code == 400
    assert physical_state(console, sid) == before
    saved = client.post('/review/second-review', data=data, follow_redirects=False)
    assert saved.status_code == 303, saved.text
    receipt = read_saved_review(console, accounts['reviewer'], sid, obj['object_id'], data['interaction_id'])
    assert receipt is not None
    assert receipt.object['object_version'] == original['object_version']
    assert compute_canonical_object_hash(receipt.object) == compute_canonical_object_hash(original)
    assert receipt.event['details']['review_interaction']['assessment']['complete'] == 'yes'


@pytest.mark.parametrize('second', [False, True])
def test_malformed_interaction_id_is_refused_without_review_or_receipt(system, production_app, second):
    console, _, accounts, sid, obj = system
    if second:
        participation(console, accounts, sid, 'archive', accounts['reviewer']['account_id'])
        participation(console, accounts, sid, 'add_required', accounts['reviewer']['account_id'])
        approve(console, accounts, sid, obj)
    client = TestClient(production_app(console))
    username = 'reviewer' if second else 'researcher'
    client.post('/login', data={'username': username, 'password': 'fixture-only'})
    page = client.get('/review', params={'document': sid, 'object': obj['object_id'], 'task': 'contextual'})
    assert page.status_code == 200
    data = compact_submission(page)
    before = physical_state(console, sid)
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    endpoint = '/review/second-review' if second else '/review'
    result = client.post(endpoint, data={**data, 'interaction_id': 'invalid'}, follow_redirects=False)
    assert result.status_code == 400
    assert 'data-ko-assessment-form' in result.text and 'data-review-receipt' not in result.text
    assert compact_submission(result)['snapshot_revision'] == data['snapshot_revision']
    assert physical_state(console, sid) == before
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    saved = client.post(endpoint, data=data, follow_redirects=False)
    assert saved.status_code == 303


def test_explicit_second_mode_does_not_invent_a_second_review_duty(tmp_path, production_console, monkeypatch):
    console, sid, _, obj, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    before = physical_state(console, sid)
    normal = compact_submission(page)
    wrong_mode = client.get('/review', params={'document': sid, 'object': obj['object_id'], 'task': 'second_review'})
    assert wrong_mode.status_code == 200
    assert '<h1>Review</h1>' in wrong_mode.text
    assert 'Onafhankelijke tweede review' not in wrong_mode.text
    assert 'action="/review/second-review"' not in wrong_mode.text
    assert 'data-can-approve="true"' in wrong_mode.text
    corrected = compact_submission(wrong_mode)
    assert corrected['return_task'] == 'contextual'
    assert corrected['snapshot_revision'] == normal['snapshot_revision']
    assert 'review_stage' not in corrected
    assert physical_state(console, sid) == before


@pytest.mark.parametrize('invalid', [dict(review_action='reject', comment=''),
    dict(review_action='unknown'), dict(complete='tampered'), dict(interaction_id='invalid')])
def test_early_validation_error_cannot_rebase_old_answers_onto_current_revision(tmp_path, production_console, monkeypatch, invalid):
    console, sid, _, obj, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    old = compact_submission(page)
    peer = next(row for row in console.snapshot_objects(sid)
        if row['object_id'] != obj['object_id'] and row.get('proposed_object_type') == 'recommendation')
    peer_page = client.get('/review', params={'document': sid, 'object': peer['object_id']})
    winner = client.post('/review', data=compact_submission(peer_page), follow_redirects=False)
    assert winner.status_code == 303, winner.text
    committed = physical_state(console, sid)
    events = console.workflow_review_store.read_events_for_snapshots([sid])
    refused = client.post('/review', data={**old, **invalid}, follow_redirects=False)
    assert refused.status_code == 409
    recovered = compact_submission(refused)
    assert recovered['snapshot_revision'] == old['snapshot_revision']
    assert len(checked_answers(refused.text)) == (2 if 'complete' in invalid else 3)
    assert re.search(r'<button[^>]+value="approve"[^>]+disabled', refused.text)
    assert 'Passage opnieuw beoordelen' in refused.text
    assert client.post('/review', data=recovered, follow_redirects=False).status_code == 409
    assert physical_state(console, sid) == committed
    assert console.workflow_review_store.read_events_for_snapshots([sid]) == events
    fresh = client.get('/review', params={'document': sid, 'object': obj['object_id']})
    assert compact_submission(fresh)['snapshot_revision'] != old['snapshot_revision']
    assert not re.search(r'<input[^>]+type="radio"[^>]+checked', fresh.text)


def test_standalone_bon_avoids_global_prefetch_but_keeps_exact_authorization(tmp_path, production_console, monkeypatch):
    from src.workflows.workflow_transaction_v1 import workflow_transaction_active
    console, sid, _, _, client, page, _ = prepared(tmp_path, production_console, monkeypatch)
    data = compact_submission(page)
    saved = client.post('/review', data=data, follow_redirects=False)
    assert saved.status_code == 303

    def no_global_prefetch():
        raise AssertionError('Standalone bon must not calculate lifecycle for all documents')

    monkeypatch.setattr(console, 'list_document_lifecycle_statuses', no_global_prefetch)
    original = console.document_release_serving_status
    canonical_reads = []

    def selected_canonical_status(snapshot_id, **kwargs):
        assert not workflow_transaction_active()
        canonical_reads.append(snapshot_id)
        return original(snapshot_id, **kwargs)

    monkeypatch.setattr(console, 'document_release_serving_status', selected_canonical_status)
    result = client.get(saved.headers['location'])
    assert result.status_code == 200
    assert result.text.count('data-answer="yes"') == 3
    assert canonical_reads == [sid]
    console.create_account(username='foreign-reviewer', password='fixture-only', roles=('reviewer',))
    login = client.post('/login', data={'username': 'foreign-reviewer', 'password': 'fixture-only'}, follow_redirects=False)
    assert login.status_code == 303

    def no_private_event_read(*args, **kwargs):
        raise AssertionError('A reviewer outside this document cannot read its event')

    monkeypatch.setattr(console.workflow_review_store, 'read_review_command_events', no_private_event_read)
    forbidden = client.get(saved.headers['location'])
    assert forbidden.status_code == 400
    assert 'data-review-receipt' not in forbidden.text
    assert canonical_reads == [sid]


@pytest.mark.parametrize('destination', ['document', 'object', 'after', 'partial_receipt', 'tree'])
def test_other_review_destinations_keep_document_status_prefetch(tmp_path, production_console, monkeypatch, destination):
    console, sid, _, obj, client, _, _ = prepared(tmp_path, production_console, monkeypatch)
    original = console.list_document_lifecycle_statuses
    calls = []

    def document_statuses(snapshot_ids=None, **options):
        result = original(snapshot_ids, **options)
        calls.append(result)
        return result

    monkeypatch.setattr(console, 'list_document_lifecycle_statuses', document_statuses)
    params = {'document': sid}
    if destination in {'object', 'after'}:
        params[destination] = obj['object_id']
    if destination == 'partial_receipt':
        params['receipt_interaction'] = 'incomplete-reference'
    response = client.get('/tree' if destination == 'tree' else '/review', params=params)
    assert response.status_code == 200
    assert calls and sid in calls[0]


@pytest.mark.parametrize("compact", [False, True])
def test_review_submit_requires_login_and_never_retries_internal_write_errors(
    tmp_path, production_console, monkeypatch, compact,
):
    console, sid, _, obj, client, page, data = prepared(tmp_path, production_console, monkeypatch)
    if compact:
        data = compact_submission(page)
    before = physical_state(console, sid)
    attempts = []

    def fail_write(**kwargs):
        attempts.append(kwargs["object_id"])
        raise TypeError("internal review write failure")

    monkeypatch.setattr(console, "review_object", fail_write)
    anonymous = TestClient(client.app)
    assert anonymous.post("/review", data=data, follow_redirects=False).status_code == 401
    assert not attempts
    with pytest.raises(TypeError, match="internal review write failure"):
        client.post("/review", data=data, follow_redirects=False)
    assert attempts == [obj["object_id"]]
    assert physical_state(console, sid) == before
