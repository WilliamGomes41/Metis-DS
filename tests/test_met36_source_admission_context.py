"""Native source ingress preserves the actual unlinked admission neighbours.

# release-control-evidence: scope/belofte opslag stale recovery kwaliteit slop releasebewijs
"""
from copy import deepcopy
from unittest.mock import patch

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from src.review.review_passage_read_v1 import _revision
from src.vorming import admission_gate_v1 as gate
from tests.test_source_context_review_v1 import _system


@pytest.mark.parametrize('revision_kind', ['object_set', 'generation'])
def test_source_confirmation_opens_database_connections_outside_the_store_lock(
    tmp_path, production_console, monkeypatch, revision_kind,
):
    state, _, _, _, _, command = _system(tmp_path, production_console=production_console)
    if revision_kind == 'generation':
        sid = command['snapshot_id']
        _, counters = state.workflow_document_store.review_document_input(sid, command=True)
        command['expected_revision'] = _revision(sid, counters)
    connect = psycopg.connect
    lock_depths = []

    def observed_connect(*args, **kwargs):
        lock_depths.append(state._store_lock_depth)
        return connect(*args, **kwargs)

    monkeypatch.setattr(psycopg, 'connect', observed_connect)
    assert state.confirm_source_context(**command)['idempotent'] is False
    assert lock_depths and all(depth == 0 for depth in lock_depths), lock_depths


def test_reused_release_connection_observes_publication_by_another_session(complete_postgres, monkeypatch):
    from tests.test_lifecycle_withdrawal_recovery_v1 import _kernel_publish

    reader = PostgresCanonicalPublicationStore(complete_postgres)
    publisher = PostgresCanonicalPublicationStore(complete_postgres)
    connect = reader._connect
    opened = []

    def observe():
        connection = connect()
        opened.append(connection)
        return connection

    monkeypatch.setattr(reader, '_connect', observe)
    with pytest.raises(RuntimeError, match='stop command'), reader.reuse_release_connection():
        assert reader.release_for_snapshot('s1') is None
        assert opened[0].info.transaction_status == TransactionStatus.IDLE
        with patch.object(publisher, '_connect', wraps=publisher._connect) as peer_connect:
            assert publisher.release_for_snapshot('s1') is None
            peer_connect.assert_called_once_with()
        _kernel_publish(publisher, 1)
        assert reader.release_for_snapshot('s1')['release_id'] == 'r1'
        assert len(opened) == 1 and opened[0].info.transaction_status == TransactionStatus.IDLE
        raise RuntimeError('stop command')
    assert opened[0].closed
    assert reader.release_for_snapshot('s1')['release_id'] == 'r1'
    assert len(opened) == 2 and opened[1].closed


def test_scoped_source_readmission_matches_full_bundle_with_unlinked_condition(
    tmp_path, production_console, monkeypatch,
):
    condition = 'Bij een ernstige nierfunctiestoornis is extra controle nodig.'
    html = ('<html><body><h1>Zorg</h1><h2>1 Ondersteuning</h2><p>DOEN</p><p>' + condition +
        '</p><p>Een observatie is een systematische waarneming van gedrag.</p></body></html>').encode()
    state, _, _, source, target, command = _system(tmp_path, production_console=production_console, source_html=html)
    sid = command['snapshot_id']
    whole = deepcopy(state.snapshot_objects(sid))
    original, observed = gate.apply_admission_gate, []
    store = state.workflow_document_store
    find_neighbors = store.review_command_neighbor_ids
    looked_up = set()

    def find_once(snapshot_id, object_ids):
        assert looked_up.isdisjoint(object_ids), 'incoming dependencies queried twice'
        looked_up.update(object_ids)
        return find_neighbors(snapshot_id, object_ids)

    def parity(proposed, **kwargs):
        by_id = {obj['object_id']: obj for obj in proposed}
        expected_bundle = [by_id.get(obj['object_id'], obj) for obj in whole]
        ordered = sorted(proposed, key=lambda obj: (obj.get('structure') or {}).get('sequence', 0))
        index = next(i for i, obj in enumerate(ordered) if obj['object_id'] == target['object_id'])
        assert gate._paragraph_neighbor_text(ordered, index, -1) == condition
        expected = original(expected_bundle, **kwargs)
        actual = original(proposed, **kwargs)
        expected_target = next(obj for obj in expected if obj['object_id'] == target['object_id'])
        actual_target = next(obj for obj in actual if obj['object_id'] == target['object_id'])
        assert actual_target['metadata']['admission'] == expected_target['metadata']['admission']
        observed.append(True)
        return actual
    monkeypatch.setattr(gate, 'apply_admission_gate', parity)
    monkeypatch.setattr(store, 'review_command_neighbor_ids', find_once)
    result = state.confirm_source_context(**command)
    assert result['role'] == 'label' and observed
    assert {source['object_id'], target['object_id']} <= looked_up
