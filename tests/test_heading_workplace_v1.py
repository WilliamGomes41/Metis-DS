"""Review structure commands and the read-only guideline heading boundary.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from tests.test_a08_heading_batch_atomic import _client, _setup, _state


def test_guideline_review_cannot_confirm_headings_again(tmp_path, production_console, production_app):
    console, _, sid, ids = _setup(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    before = _state(console, sid)
    for route in ('/source-selection', '/review'):
        response = client.get(route, params={'document': sid, 'task': 'structure'}, follow_redirects=False)
        assert response.status_code == 404
    detail = client.get('/review', params={'document': sid, 'object': ids[0]})
    assert detail.status_code == 200
    assert 'action="/review/headings/batch-confirm"' not in detail.text
    assert 'name="eindoordeel" value="goedkeuren"' not in detail.text
    assert 'name="eindoordeel" value="afwijzen"' in detail.text
    post = client.post('/review/headings/batch-confirm', data={
        'snapshot_id': sid, 'object_ids': ids, 'snapshot_revision': before[3],
    }, follow_redirects=False)
    assert post.status_code == 404
    assert _state(console, sid) == before


def test_structure_commands_require_login_and_do_not_retry_internal_failures(
    tmp_path, production_console, production_app, monkeypatch,
):
    from unittest.mock import Mock
    from fastapi.testclient import TestClient
    from src.review import heading_batch_v1
    from tests.test_a08_heading_batch_atomic import _setup_paths

    console, accounts, sid, ids = _setup_paths(tmp_path, production_console=production_console)
    client = _client(console, production_app=production_app)
    anonymous = TestClient(client.app, base_url="https://console.example.test",
                           headers={"Origin": "https://console.example.test"})
    before = _state(console, sid)
    common = {"snapshot_id": sid, "snapshot_revision": before[3]}
    batch = Mock(side_effect=TypeError("internal batch failure"))
    relations = Mock(side_effect=TypeError("internal relation failure"))
    monkeypatch.setattr(heading_batch_v1, "confirm_heading_batch", batch)
    monkeypatch.setattr(console, "confirm_relations", relations)
    for route, fields, command in (
        ("/review/headings/batch-confirm", {"object_ids": ids}, batch),
        ("/review/relations", {"object_id": ids[0], "relation": ["child:" + ids[1]],
                               "parent_choice": ids[1]}, relations),
    ):
        data = {**common, **fields}
        assert anonymous.post(route, data=data, follow_redirects=False).status_code == 401
        command.assert_not_called()
        response = client.post(route, data=data, follow_redirects=False)
        assert response.status_code == 500
        assert "location" not in response.headers
        assert command.call_count == 1
        assert command.call_args.kwargs["actor_id"] == accounts["reviewer"]["account_id"]
        assert command.call_args.kwargs["expected_revision"] == before[3]
        assert _state(console, sid) == before
    assert batch.call_args.kwargs["object_ids"] == ids
    assert relations.call_args.kwargs["relations"] == [{"relation_type": "child", "target_object_id": ids[1]}]
