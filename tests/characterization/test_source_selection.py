"""Stored progress overview, including refresh without selecting a detail."""
import html
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from .support import console_at, command, ACTOR


@pytest.mark.parametrize('dispatch_state', ['pending', 'claimed'])
def test_source_overview_running_golden(tmp_path, production_console, golden, dispatch_state):
    from src.vorming.source_selection_ui_v1 import install
    console = console_at(tmp_path, production_console=production_console)
    from tests.test_v225_beslisboom_path import _boom_freeze_bytes
    receipt = console.receive_source(**command(class_='beslisboom', filename='boom.json',
                                               data=_boom_freeze_bytes(), content_type='application/json'))
    sid = receipt['snapshot_id']
    # A received tree runs one background step: preparing its source for annotation.
    from tests.decision_graph_native_support import reserve_tree_source
    attempt = reserve_tree_source(console, ACTOR, sid, 'golden-running')
    if dispatch_state == 'claimed':
        from src.vorming.source_processing_dispatch_v1 import claim
        attempt = claim(console, snapshot_id=sid, attempt_id=attempt['attempt_id'], actor_id=ACTOR)
    assert attempt['dispatch']['state'] == dispatch_state
    app = FastAPI()
    install(app, console, lambda request: console._account(ACTOR), lambda body: body, lambda *_: '', html.escape)
    response = TestClient(app).get('/source-selection')
    assert response.status_code == 200
    assert '/source-selection/progress' in response.text
    assert 'window.location.reload()' not in response.text
    assert 'action="/source-selection/start"' not in response.text
    golden('source_selection', dispatch_state, {'html': response.text})
