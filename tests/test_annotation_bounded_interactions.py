"""One saved card and a suggestion use the pinned text for their own anchors.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: opslag durable recovery concurrent stale
# release-control-evidence: metrics teller noemer score-must-drop
# release-control-evidence: releasebewijs
"""
from contextlib import nullcontext
import json
from uuid import uuid4

import pytest

from src.vorming import human_annotation_application_proposal_v1 as application
from src.vorming import human_annotation_suggestion_v1 as suggestions
from src.vorming import human_annotation_v1 as annotations
from src.workflows.workflow_transaction_v1 import workflow_transaction
from tests.test_annotation_suggestions import configure, proposal, provider, setup


@pytest.mark.parametrize("operation", ["meaning", "save", "save_in_command", "guideline"])
def test_warm_interaction_uses_only_selected_source(production_console, tmp_path, monkeypatch, operation):
    options = dict(profile="richtlijn", kind="recommendation") if operation == "guideline" else {}
    console, actor, _, sid, view, cmd, request = setup(production_console, tmp_path, **options)
    configure(monkeypatch)
    calls = []

    def full_read(*args, **kwargs):
        pytest.fail("warm interaction reconstructed the entire annotation document")

    def transport(*args):
        calls.append(True)
        return provider(proposal())

    monkeypatch.setattr(annotations, "overview", full_read)
    monkeypatch.setattr(annotations, "_read_set", full_read)
    monkeypatch.setattr("src.vorming.human_annotation_records_v1.read_extracted_set", full_read)
    if operation == "guideline":
        monkeypatch.setattr(suggestions, "logged_post_json", transport)
        query = dict(request, question="recommendation")
        result = suggestions.suggest(console, actor_id=actor, request=query)
        assert result["revision"] == 1 and result["object_type"] == "recommendation"
        result = application.suggest(console, actor_id=actor, request=dict(query, task="K04"))
        assert [row["quote"] for row in result["proposals"]] == ["Alleen bij klachten."]
    elif operation == "meaning":
        result = suggestions.suggest(console, actor_id=actor, request=request, post_json=transport)
        assert result["revision"] == 1 and result["object_type"] == proposal()["object_type"]
    else:
        cmd.update(command_id=str(uuid4()), expected_revision=1, expected_generation=view["generation"])
        cmd["selection"]["object_type"] = "condition"
        with (workflow_transaction(console.workflow_document_store) if operation == "save_in_command" else nullcontext()):
            result = annotations.save(console, actor_id=actor, **cmd)
        assert result["revision"] == 2
    assert len(calls) == int(operation == "meaning")


def test_enclosing_command_verifies_legacy_source_without_rebuilding_it(production_console, tmp_path, monkeypatch):
    from src.operations_console_v1 import ConsoleError
    from src.vorming import annotation_source_window_v1 as windows
    from tests.test_human_annotation_postgres import anchor, command, source

    with monkeypatch.context() as old_writer:
        old_writer.setattr(windows, 'prepare_index', lambda *args: None)
        console, actor, _, sid, view, _ = source(production_console, tmp_path)
    original = anchor(view, 'Controleer')
    request = command(view, ranges=[original])
    monkeypatch.setattr(windows, 'upgrade_legacy',
                        lambda *args: pytest.fail('an enclosing write attempted independent index maintenance'))
    with workflow_transaction(console.workflow_document_store):
        with pytest.raises(ConsoleError, match='annotation_representation_stale'):
            annotations.save(console, actor_id=actor, **{**request, 'extraction_hash':'other'})
        forged = {**request['selection'], 'ranges':[{**original, 'quote':'Andere tekst'}]}
        with pytest.raises(ConsoleError, match='annotation_anchor_mismatch'):
            annotations.save(console, actor_id=actor, **{**request, 'selection':forged})
        receipt = annotations.save(console, actor_id=actor, **request)
    entry, = annotations.overview(console, actor_id=actor, snapshot_id=sid)['entries']
    assert entry['revision'] == receipt['revision'] == 1
    assert entry['ranges'][0]['quote'] == original['quote']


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
    monkeypatch.setattr("src.vorming.human_annotation_records_v1.read_extracted_set", full_read)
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


def test_release_prepares_legacy_windows_before_the_first_user_click(production_console, tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    from src.vorming import annotation_editor_read_v1 as editor
    from src.vorming import annotation_source_window_v1 as windows
    from tests.test_human_annotation_postgres import source

    with monkeypatch.context() as legacy:
        legacy.setattr(windows, 'prepare_index', lambda store, record: None)
        console, actor, reviewer, sid, original, _ = source(production_console, tmp_path)
        other = console.receive_source(actor_id=actor, filename='later.html', content_type='text/html',
            data=b'<html><body><p>De tweede bron heeft een eigen passage.</p></body></html>',
            ingest_kind='new', title='Tweede bron', version='1', date='2026-11-08', live_url='',
            class_='richtlijn', family='test', named_reviewers=[reviewer['account_id']])['snapshot_id']
        annotations.prepare(console, actor_id=actor, snapshot_id=other, expected_revision=console.objects_revision(other))

    store = console.workflow_document_store
    env = {**os.environ, 'METIS_CANONICAL_DB_DSN': store.config.dsn}
    def cli(*args):
        result = subprocess.run([sys.executable, 'scripts/prepare_annotation_source_windows.py', *args],
                                env=env, capture_output=True, text=True, timeout=30)
        return result.returncode, json.loads(result.stdout)
    pending = {'status': 'pending', 'remaining': 2, 'checked': 2, 'indexed': 0}
    assert cli('--check') == (2, pending)
    assert cli() == (2, pending)

    upgrade = windows.upgrade_legacy
    def interrupt_second(store, row):
        if row['snapshot_id'] == max(sid, other):
            raise InterruptedError('test release stopped between sources')
        return upgrade(store, row)
    with monkeypatch.context() as interruption:
        interruption.setattr(windows, 'upgrade_legacy', interrupt_second)
        with pytest.raises(InterruptedError):
            windows.prepare_existing_windows(store, apply=True)
    assert cli('--check')[1]['remaining'] == 1
    assert cli('--apply', '--snapshot', max(sid, other)) == (
        0, {'status': 'ready', 'remaining': 0, 'checked': 1, 'indexed': 1})
    ready = {'status': 'ready', 'remaining': 0, 'checked': 2, 'indexed': 0}
    assert cli('--check') == cli('--apply') == (0, ready)

    def unexpected(*args, **kwargs):
        pytest.fail('the first interactive opening reconstructed a pre-existing source')
    monkeypatch.setattr(windows, 'upgrade_legacy', unexpected)
    monkeypatch.setattr(console, '_extract', unexpected)
    after = editor.overview(console, actor_id=actor, snapshot_id=sid)
    assert after['blocks'][0] == original['blocks'][0]
    assert after['generation'] == original['generation'] and after['current_build'] is None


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
