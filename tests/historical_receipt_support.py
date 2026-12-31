"""Seed one pre-cutover PostgreSQL receipt for explicit history and migration tests."""
from copy import deepcopy
import time

from src.ingest import document_registration_v1 as registration


def historical_receipt(monkeypatch, *, tasks):
    """Use the original row shape once. Further uploads use the production writer."""
    current = registration.create_registration

    def seed(console, envelope):
        monkeypatch.setattr(registration, "create_registration", current)
        row = dict(envelope)
        if not tasks:
            row.pop("processing_storage")
        sid = row["snapshot_id"]
        if not tasks:
            _seed_first_attempt(monkeypatch, console, sid)
        console._commit_prepared_store(
            envelopes={sid: row}, objects=(sid, []), expected_revision="", snapshot_id=sid,
        )

    monkeypatch.setattr(registration, "create_registration", seed)


def cutover_attempts(console, sid):
    """Continue an archived test document with the task writer."""
    from scripts.migrate_processing_attempts import migrate
    assert migrate(console.workflow_document_store, sid, apply=True)["applied"]


def _seed_first_attempt(monkeypatch, console, sid):
    """Build one archived attempt without permitting inline commands in production."""
    from src.vorming.processing_retry_v1 import now, reserve
    from src.vorming.source_processing_configuration_v1 import configuration

    original = console.reserve_source_selection

    def seed(*, actor_id, snapshot_id, command_id, expected_revision):
        if snapshot_id != sid:
            return original(actor_id=actor_id, snapshot_id=snapshot_id, command_id=command_id,
                            expected_revision=expected_revision)
        monkeypatch.setattr(console, 'reserve_source_selection', original)
        row = deepcopy(console._envelope(sid))
        row['processing_configuration'] = configuration(console)
        attempt, fresh = reserve(row, command_id=command_id, actor_id=actor_id, revision=expected_revision,
                                 clock=now(), limits=console._processing_limits(), kind='ingest')
        attempt['processing_configuration'] = deepcopy(row['processing_configuration'])
        attempt['dispatch'] = {'version': 'source-dispatch-v1', 'state': 'pending'}
        console.workflow_document_store.write_bundle(envelope=row)
        execute = console.execute_source_selection

        def initial(**command):
            if command['attempt']['attempt_id'] != attempt['attempt_id']:
                return execute(**command)
            monkeypatch.setattr(console, 'execute_source_selection', execute)
            # Model the historical worker taking ownership before executing.
            claimed = deepcopy(console._envelope(sid))
            dispatch = claimed["processing_attempts"][-1]["dispatch"]
            dispatch.update(state="claimed", token=attempt["attempt_id"], claimed_at=now().isoformat())
            console.workflow_document_store.write_bundle(envelope=claimed)
            with monkeypatch.context() as setup:
                setup.setattr(console, '_diagnostic_writer', lambda *_: None)
                return console.reextract_unpublished(actor_id=actor_id, snapshot_id=sid,
                                                      _attempt_id=attempt['attempt_id'],
                                                      _claim_token=dispatch['token'],
                                                      _attempt_deadline=time.monotonic() + console._processing_limits().attempt)

        monkeypatch.setattr(console, 'execute_source_selection', initial)
        return attempt, fresh

    monkeypatch.setattr(console, 'reserve_source_selection', seed)
