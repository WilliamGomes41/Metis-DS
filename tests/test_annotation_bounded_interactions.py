"""One saved card and a suggestion use the pinned text for their own anchors.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: metrics teller noemer score-must-drop
# release-control-evidence: releasebewijs
"""
import json
from uuid import uuid4

import pytest

from src.vorming import human_annotation_passage_offer as offers
from src.vorming import human_annotation_suggestion_v1 as suggestions
from src.vorming import human_annotation_v1 as annotations
from tests.test_annotation_suggestions import configure, proposal, provider, setup


@pytest.mark.parametrize("operation", ["passage", "meaning", "save"])
def test_warm_interaction_uses_only_selected_source(production_console, tmp_path, monkeypatch, operation):
    console, actor, _, sid, view, cmd, request = setup(production_console, tmp_path)
    configure(monkeypatch)
    calls = []

    def full_read(*args, **kwargs):
        pytest.fail("warm interaction reconstructed the entire annotation document")

    def transport(*args):
        calls.append(True)
        return provider({"ranges": []} if operation == "passage" else proposal())

    monkeypatch.setattr(annotations, "overview", full_read)
    monkeypatch.setattr(annotations, "_read_set", full_read)
    monkeypatch.setattr(offers.meaning, "logged_post_json", transport)
    if operation == "passage":
        result = offers.suggest(console, actor_id=actor, request={
            "snapshot_id": sid, "focus": cmd["selection"]["ranges"][0]["block_id"], "basis": request["basis"],
        })
        assert result == {"ranges": []}
    elif operation == "meaning":
        result = suggestions.suggest(console, actor_id=actor, request=request, post_json=transport)
        assert result["revision"] == 1 and result["object_type"] == proposal()["object_type"]
    else:
        cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=view["generation"])
        cmd["selection"]["object_type"] = "condition"
        result = annotations.save(console, actor_id=actor, **cmd)
        assert result["revision"] == 2
    assert len(calls) == int(operation != "save")


def test_saved_card_check_matches_full_preflight_without_document_read(production_console, tmp_path, monkeypatch):
    from src.vorming import annotation_editor_read_v1 as editor
    console, actor, _, sid, _, cmd, _ = setup(production_console, tmp_path)
    args = dict(actor_id=actor, snapshot_id=sid, annotation_id=cmd['annotation_id'])
    complete = annotations.check_current(console, **args)
    expected_basis = editor.basis(console, **args)
    assert expected_basis.pop('revision') == complete['revision']

    def full_read(*args, **kwargs):
        pytest.fail("card preflight reconstructed the entire annotation document")

    monkeypatch.setattr(annotations, '_read_set', full_read)
    checked = annotations.check_current(console, expected_objects_revision=expected_basis['objects_revision'], **args)
    assert checked == {**complete, 'basis': expected_basis}


def test_1645_can_reopen_and_edit_the_same_windowed_annotation(production_console, tmp_path, monkeypatch):
    from src.vorming import annotation_editor_read_v1 as editor
    from tests import test_d5_code_rollback_postgres as rollback
    from tests.production_support import restart_production

    console, actor, _, sid, _, command, _ = setup(production_console, tmp_path / 'runtime')
    identity = dict(actor_id=actor, snapshot_id=sid, annotation_id=command['annotation_id'])
    current = editor.basis(console, **identity)
    command.update(command_id=str(uuid4()), expected_revision=1, expected_generation=current['generation'],
                   expected_objects_revision=current['objects_revision'])
    command['selection']['object_type'] = 'condition'
    assert annotations.save(console, actor_id=actor, **command)['revision'] == 2

    monkeypatch.setattr(rollback, 'ANNOTATION_ROLLBACK', '38412f799fa381eb79e35090878638b77e7fa16c')
    rollback.run_previous_annotation(console, tmp_path, """
import json
from uuid import uuid4
from src.vorming import human_annotation_v1 as annotations
command = json.loads(extra[0])
view = annotations.overview(console, **scope)
entry, = view['entries']
assert entry['revision'] == 2 and entry['object_type'] == 'condition'
assert entry['ranges'][0]['quote'] == command['selection']['ranges'][0]['quote']
command.update(command_id=str(uuid4()), expected_revision=2, expected_generation=view['generation'],
               expected_objects_revision=view['objects_revision'])
command['selection']['object_type'] = 'recommendation'
assert annotations.save(console, actor_id=actor, **command)['revision'] == 3
""", actor, sid, json.dumps(command))

    restored = editor.overview(restart_production(console), **identity)['entries'][0]
    assert restored['revision'] == 3 and restored['object_type'] == 'recommendation'
    assert restored['ranges'][0]['quote'] == command['selection']['ranges'][0]['quote']


def test_click_observation_accepts_only_two_ordered_durations_and_an_opaque_id(monkeypatch):
    from src.console_performance_v1 import record_annotation_click
    from src.telemetry import hub

    observed = []
    monkeypatch.setattr(hub, 'record_event', lambda event, **fields: observed.append((event, fields)))
    sample = str(uuid4())
    for invalid in ('prepared,900,11', 'prepared,10,-1', 'free text', 'fresh,1,600001',
                    'prepared,10,20,30', 'unbounded,10,11', '10,22'):
        record_annotation_click(invalid, sample)
    record_annotation_click('prepared,10,22', 'free text')
    for opening in ('prepared', 'preparing', 'fresh'):
        record_annotation_click(opening + ',10,22', sample)
    assert observed == [('annotation_click_observed', {
        'kind':'measurement', 'sample_id':sample, 'opening':opening, 'selectable_ms':10, 'first_selection_ms':22,
    }) for opening in ('prepared', 'preparing', 'fresh')]
