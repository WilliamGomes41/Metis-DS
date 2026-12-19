"""Formation offers only review work the current account can open.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src.vorming import source_selection_v1 as selection, formation_problems_v1
from src.review import review_passage_read_v1 as passage
from src.review.review_workboard_v1 import personal_review_href
from src.review.knowledge_path_v1 import content_reviewable
from tests.ko_review_fixture_support import affirmative_assessment
from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_annotation_review_postgres import approve, candidate, execute_build, save_second_claim
from tests.test_t8_materialisation_admission_integrity import _canonical, _gate


@pytest.mark.parametrize("stage", ["_selection_blocks", "validate_materialised_candidate"])
@pytest.mark.parametrize("failure", [KeyError, ValueError, TypeError])
def test_failed_validation_never_reuses_admission_or_logs_source(stage, failure, monkeypatch, caplog):
    from src.vorming import knowledge_materialisation_v1 as materialisation

    fragments, rows = _canonical("Koorts is een verhoging van de lichaamstemperatuur.", kind="definition")
    allowed = _gate(rows, fragments)
    assert allowed[0]["metadata"]["admission"]["gate_result"] == "allowed"
    before = deepcopy(allowed)
    monkeypatch.setattr(materialisation, stage, Mock(side_effect=failure("PRIVATE_SOURCE")))
    checked = _gate(allowed, fragments)
    assert "admission" not in checked[0]["metadata"]
    assert not content_reviewable(checked[0])
    assert allowed == before
    assert "formation_evidence_unverified" in caplog.text
    assert ("source_blocks" if stage == "_selection_blocks" else "candidate_validation") in caplog.text
    assert "PRIVATE_SOURCE" not in caplog.text and "Koorts" not in caplog.text


def test_invalid_materialisation_is_not_a_review_or_an_admission_refusal(monkeypatch):
    fragments, rows = _canonical()
    rows[0]['source']['source_checksum'] = 'c' * 64
    objects = _gate(rows, fragments)
    before = deepcopy(objects)
    console = Mock()
    envelope = {'snapshot_id': 's', 'class': 'richtlijn', 'named_reviewers': ['a'],
                'title': 'Fixture', 'binary_path': 'x', 'version': '1', 'sha256': 'a' * 64,
                'processing_attempts': [{'state': 'succeeded'}]}
    console._processing_envelope.return_value = console._envelope.return_value = envelope
    console._processing_history_envelope.return_value = envelope
    console.processing_status.return_value = {'state': 'succeeded', 'formation_incomplete': False,
                                               'retry_allowed': False, 'resume_allowed': False}
    console._account.return_value = {'account_id': 'a', 'roles': ['reviewer']}
    console._read_current_objects.return_value = console.snapshot_objects.return_value = objects
    console.object_review_bindings.return_value = []
    console.review_source_fragments.return_value = fragments
    console.workflow_document_store.pending_annotation_review_objects.return_value = {'s': []}
    console.document_lifecycle_status.return_value = {'workflow_status': 'processing', 'presentation_status': 'in_review'}
    monkeypatch.setattr(selection.processing_configuration, 'configuration', lambda _: {})
    report = formation_problems_v1.collect(console, actor_id='a', snapshot_id='s')
    assert [row['code'] for row in report['problems']] == ['formation_evidence_unverified']
    result = selection.projection(console, actor_id='a', snapshot_id='s', documents=[], processing=report['processing'])
    assert (result['candidates'], result['blocked']) == (1, 0)
    assert result['unverified_candidates'] == 1
    assert not result['formation_complete'] and result['state'] != 'voltooid'
    assert console.processing_status.return_value['formation_incomplete'] is False
    assert not personal_review_href(console, account=console._account.return_value, envelope=envelope)
    assert objects == before


def test_build_link_follows_current_reviewer_and_exact_approvals(tmp_path, production_console, production_app):
    console, actor, sid, _ = saved_source(production_console, tmp_path, review_option='uploader_and_other',
                                          four_eyes=True, context_function='supported_by')
    execute_build(console, actor, sid)
    oid = candidate(console, sid)['object_id']
    policy = console._envelope(sid)['review_policy']
    second = policy['assignments'][0]['reviewer_id']
    app = production_app(console)

    def check(user, available):
        client = TestClient(app, base_url='https://testserver')
        assert client.post('/login', data={'username': user, 'password': 'human-build-secret'},
                           follow_redirects=False).status_code == 303
        before = console.snapshot_objects(sid), console.object_review_bindings(sid)
        page = client.get('/annotations/build', params={'document': sid})
        assert page.status_code == 200
        assert ('Naar Review' in page.text) is available
        assert f'<dt>Klaar voor Review</dt><dd>{int(available)}</dd>' in page.text
        if available:
            review = client.get('/review', params={'document': sid})
            assert review.status_code == 200 and 'data-personal-review-action' in review.text
        assert (console.snapshot_objects(sid), console.object_review_bindings(sid)) == before

    check('builder', True)
    check('reviewer', False)
    approve(console, sid, oid, actor)
    check('builder', False)
    check('reviewer', True)
    console.approve_second_review(actor_id=second, snapshot_id=sid, object_id=oid, assessment=affirmative_assessment())
    check('reviewer', False)


def test_build_link_counts_only_actionable_current_rows(tmp_path, production_console, production_app, monkeypatch):
    console, actor, sid, _ = saved_source(production_console, tmp_path, review_option='uploader_sole',
                                          context_function='supported_by')
    save_second_claim(console, actor, sid)
    execute_build(console, actor, sid)
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': 'builder', 'password': 'human-build-secret'},
                       follow_redirects=False).status_code == 303
    captured = passage.read_review_navigation(console, console._account(actor), sid)
    built = {obj['object_id'] for obj in console.snapshot_objects(sid) if (obj.get('metadata') or {}).get('human_annotation')}
    first, second = [obj for obj in captured.objects if obj['object_id'] in built]
    fragments, rows = _canonical()
    rows[0]['source']['source_checksum'] = 'c' * 64
    invalid = _gate(rows, fragments)[0]
    invalid['object_id'] = first['object_id']
    before = console.snapshot_objects(sid), console.object_review_bindings(sid)
    blocked = deepcopy(invalid)
    blocked['metadata']['admission'] = {'gate_result': 'blocked'}
    for subset, count in [
        ([], 0), ([invalid], 0), ([invalid, second], 1), ([first, second], 2),
        ([blocked, second], 1), ([invalid, invalid, second, second], 1),
    ]:
        monkeypatch.setattr(passage, 'read_review_navigation', lambda *_: replace(captured, objects=subset))
        page = client.get('/annotations/build', params={'document': sid})
        assert page.status_code == 200
        assert ('Naar Review' in page.text) == bool(count)
        assert ('<dt>Bronbewijs niet bevestigd</dt><dd>1</dd>' in page.text) == (invalid in subset)
        assert ('<dt>Inhoudelijk geblokkeerd</dt><dd>1</dd>' in page.text) == (blocked in subset)
        assert f'<dt>Klaar voor Review</dt><dd>{count}</dd>' in page.text
    assert (console.snapshot_objects(sid), console.object_review_bindings(sid)) == before


def test_tree_keeps_its_personal_review_route(tmp_path, production_console, production_app):
    from tests.test_v225_beslisboom_path import _accounts, _console, _ingest_boom

    console = _console(tmp_path, production_console=production_console)
    accounts = _accounts(console)
    sid = _ingest_boom(console, accounts)['snapshot_id']
    envelope = console._envelope(sid)
    assert not personal_review_href(console, account=accounts['researcher'], envelope=envelope)
    href = personal_review_href(console, account=accounts['reviewer'], envelope=envelope)
    assert href.startswith('/review')
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': 'reviewer.bert', 'password': 'bert-secret'},
                       follow_redirects=False).status_code == 303
    assert client.get(href, follow_redirects=False).status_code == 200
