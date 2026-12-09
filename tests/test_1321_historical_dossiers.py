"""Frozen synthetic dossiers, read through the compatibility APIs on main 1422e47.

# release-control-evidence: slop
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from src.integrity_kernel import stable_hash
from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_contract_v1 as contract
from src.vorming import human_annotation_v1 as annotation, human_annotation_preview_v1 as preview
from src.vorming import decision_unit_construction_v1 as units
from src.vorming.source_processing_dispatch_v1 import retire_open_tree_attempts
from tests.production_support import restart_production
from tests.test_context_proposal_1060 import smetten
from tests.test_decision_graph_chain import _accounts, policy
from tests.test_v225_beslisboom_path import _boom_freeze_bytes

FIXTURES = Path(__file__).parent / "fixtures" / "1321"


def snapshot(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.mark.release_control_slop
def test_pre_042_annotation_preserves_decision_and_source():
    dossier = snapshot("historical_annotation")
    head, fragments = deepcopy(dossier["entry"]), dossier["fragments"]
    assert stable_hash(head["payload"]) == head["payload_hash"]
    assert annotation.historical_finding is contract.historical_finding
    assert annotation.validate_historical_display is preview.validate_historical_display
    assert annotation.validate_stored_selection is preview.validate_stored_selection
    preview.validate_historical_display(head["payload"], fragments=fragments, annotation_id=head["annotation_id"])
    assert preview.inspect_for_overview([head], fragments=fragments) == dossier["expected"]
    assert head == dossier["entry"]


def test_pre_cutover_tree_reconstructs_identical_source_and_decisions():
    dossier = snapshot("historical_tree")
    assert dossier["contract"] == units.CONTRACT
    objects = deepcopy(dossier["objects"])
    projection = []
    for obj in objects:
        evidence = obj["metadata"][units.KEY]
        refs = units.finalized_source_refs(obj, obj["provenance"]["source_fragments"], dossier["fragments"])
        projection.append({"role": evidence["role"], "text": units.reconstruct(evidence, dossier["fragments"]),
                           "issues": units.unit_issues(obj), "source": [ref["source_locator"] for ref in refs]})
    assert projection == dossier["expected"]
    assert objects == dossier["objects"]


def test_restart_recovers_interrupted_tree_once(production_console):
    console = production_console()
    accounts = _accounts(console)
    actor = accounts["researcher"]["account_id"]
    sid = console.receive_source(actor_id=actor, filename="old.json", data=_boom_freeze_bytes(),
        content_type="application/json", ingest_kind="new", title="Historische boom", version="1", date="2026-11-01",
        live_url="", class_="beslisboom", family="1321", named_reviewers=[], review_policy=policy(accounts))["snapshot_id"]
    revision = console.objects_revision(sid)
    fixture = snapshot("interrupted_tree")
    interrupted = fixture["running"]
    assert interrupted["state"] == "running" and interrupted["expected_revision"] == revision
    interrupted["actor_id"] = interrupted["diagnostic"]["actor_id"] = actor
    with console._reprocessing_transaction(sid):
        env = console._processing_command_envelope(sid)
        del env["received_source"]["formation_route"]
        assert interrupted["source_hash"] == env["sha256"]
        env["processing_attempts"] = [interrupted]
        console._commit_prepared_store(envelopes={sid: env}, snapshot_id=sid)
    resumed = restart_production(console)
    retire_open_tree_attempts(resumed)
    attempt, = resumed._processing_history_envelope(sid)["processing_attempts"]
    expected = fixture["recovered"]
    assert attempt["attempt_id"] == interrupted["attempt_id"]
    assert {key: attempt[key] for key in expected} == expected
    again = restart_production(resumed)
    retire_open_tree_attempts(again)
    assert again._processing_history_envelope(sid)["processing_attempts"] == [attempt]
    with pytest.raises(ConsoleError, match=expected["error_code"]):
        annotation.prepare(again, actor_id=actor, snapshot_id=sid, expected_revision=revision)


def test_retired_post_decision_reopens_with_its_source(smetten, production_app):
    _, _, _, _, env = smetten
    console, sid, actor = env['console'], env['sid'], env['actor']
    dossier = snapshot('historical_source_role')
    entry = dossier['entry']
    with console.workflow_document_store._connect() as con:
        con.execute(
            'INSERT INTO workflow.annotation_versions(snapshot_id,annotation_id,revision,status,author_id,payload,payload_hash) '
            'VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)',
            (sid, entry['annotation_id'], entry['revision'], entry['payload']['status'], actor,
             json.dumps(entry['payload']), entry['payload_hash']),
        )
        con.execute('INSERT INTO workflow.annotation_heads(snapshot_id,annotation_id,revision,position) VALUES(%s,%s,%s,1)',
                    (sid, entry['annotation_id'], entry['revision']))
        con.execute('UPDATE workflow.annotation_sets SET generation=1 WHERE snapshot_id=%s', (sid,))
    with TestClient(production_app(restart_production(console))) as client:
        assert client.post('/login', data={'username': 'voorstel', 'password': 'human-proposal-secret'},
                           follow_redirects=False).status_code == 303
        response = client.get('/annotations/api', params={'document': sid})
        assert response.status_code == 200
        head, = response.json()['entries']
    assert (head['annotation_id'], head['revision']) == (entry['annotation_id'], entry['revision'])
    assert head['disposition'] == entry['payload']['disposition']
    assert head['ranges'] == [dict(entry['payload']['ranges'][0], quote=dossier['quote'])]
