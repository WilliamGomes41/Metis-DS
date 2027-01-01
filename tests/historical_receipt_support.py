"""Seed one pre-cutover PostgreSQL receipt for explicit history and migration tests."""
from copy import deepcopy
from dataclasses import asdict
import time

from psycopg.types.json import Jsonb

from src.ingest import document_registration_v1 as registration


def seed_archive_fields(store, sid, **fields):
    """Simulate a historical import without invoking a retired application writer."""
    assert fields and fields.keys() <= {"processing_attempts", "received_source"}
    with store._connect() as con:
        result = con.execute("""UPDATE workflow.documents SET envelope_payload=envelope_payload || %s
            WHERE snapshot_id=%s AND document_storage_version=0
              AND (processing_storage_version IS NULL OR NOT %s)""",
            (Jsonb(fields), sid, "processing_attempts" in fields))
        assert result.rowcount == 1


def historical_receipt(monkeypatch, *, tasks):
    """Use the original row shape once. Further uploads use the production writer."""
    current = registration.create_registration

    def seed(console, envelope):
        monkeypatch.setattr(registration, "create_registration", current)
        row = dict(envelope)
        source = row.pop("received_source")
        if not tasks:
            row.pop("processing_storage")
        sid = row["snapshot_id"]
        if not tasks:
            _seed_first_attempt(monkeypatch, console, sid)
        console._commit_prepared_store(
            envelopes={sid: row}, objects=(sid, []), expected_revision="", snapshot_id=sid,
        )
        seed_archive_fields(console.workflow_document_store, sid, received_source=source)

    monkeypatch.setattr(registration, "create_registration", seed)


def cutover_attempts(console, sid):
    """Seed the second historical layout in a disposable PostgreSQL fixture."""
    from src.workflows.formation_task_store_v1 import FormationTaskStore

    store = console.workflow_document_store
    with store._connect() as con:
        row = con.execute("""SELECT envelope_payload FROM workflow.documents
            WHERE snapshot_id=%s AND document_storage_version=0 AND processing_storage_version IS NULL
            FOR UPDATE""", (sid,)).fetchone()
        assert row and not store._release_history_locked(con, sid)
        attempts = row["envelope_payload"].get("processing_attempts") or []
        assert all(a["state"] != "running" for a in attempts)
        FormationTaskStore.save_attempts(con, sid, attempts)
        assert FormationTaskStore.attempts(con, sid) == attempts
        con.execute("""UPDATE workflow.documents SET processing_storage_version=1,
            envelope_payload=(envelope_payload - 'processing_attempts') ||
                jsonb_build_object('processing_storage', 'task-v1')
            WHERE snapshot_id=%s""", (sid,))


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
        limits = console._processing_limits()
        attempt, fresh = reserve(row, command_id=command_id, actor_id=actor_id, revision=expected_revision,
                                 clock=now(), limits=limits, kind='ingest')
        attempt['processing_configuration'] = deepcopy(row['processing_configuration'])
        attempt['dispatch'] = {'version': 'source-dispatch-v1', 'state': 'pending'}
        store = console.workflow_document_store
        seed_archive_fields(store, sid, processing_attempts=row["processing_attempts"])
        store.write_bundle(envelope=row)
        execute = console.execute_source_selection

        def initial(**command):
            if command['attempt']['attempt_id'] != attempt['attempt_id']:
                return execute(**command)
            monkeypatch.setattr(console, 'execute_source_selection', execute)
            # Model the historical worker taking ownership before executing.
            claimed = deepcopy(console._envelope(sid))
            dispatch = claimed["processing_attempts"][-1]["dispatch"]
            dispatch.update(state="claimed", token=attempt["attempt_id"], claimed_at=now().isoformat())
            seed_archive_fields(store, sid, processing_attempts=claimed["processing_attempts"])
            # The historical receipt predates task checkpoints. Build its source
            # with synchronous extraction while retaining the real activation claim.
            from src.vorming import reextraction_v1
            build = reextraction_v1.build_formation_context

            def historical_context(kernel, **inputs):
                if kernel is console and (inputs.get("attempt") or {}).get("attempt_id") == attempt["attempt_id"]:
                    inputs['attempt'] = None
                    context = build(kernel, **inputs)
                    context["model_call_limits"] = asdict(limits)
                    context["processing_reference"] = attempt["processing_reference"]
                    return context
                return build(kernel, **inputs)

            write = store._write_envelope_locked

            def historical_write(con, envelope, **options):
                if envelope["snapshot_id"] == sid and "processing_attempts" in envelope:
                    seed_archive_fields(store, sid, processing_attempts=envelope["processing_attempts"])
                return write(con, envelope, **options)

            with monkeypatch.context() as setup:
                setup.setattr(store, "_write_envelope_locked", historical_write)
                setup.setattr(reextraction_v1, 'build_formation_context', historical_context)
                return console.reextract_unpublished(actor_id=actor_id, snapshot_id=sid,
                                                      _attempt_id=attempt['attempt_id'],
                                                      _claim_token=dispatch['token'],
                                                      _attempt_deadline=time.monotonic() + limits.attempt)

        monkeypatch.setattr(console, 'execute_source_selection', initial)
        return attempt, fresh

    monkeypatch.setattr(console, 'reserve_source_selection', seed)
