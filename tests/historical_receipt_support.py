"""Seed one pre-cutover PostgreSQL receipt for explicit history and migration tests."""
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
        console._commit_prepared_store(
            envelopes={sid: row}, objects=(sid, []), expected_revision="", snapshot_id=sid,
        )

    monkeypatch.setattr(registration, "create_registration", seed)
