"""Publication registry is the single serving-eligibility authority.

# release-control-evidence: opslag
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from tests.test_ko3_publication_membership import publish

ROOT = Path(__file__).resolve().parents[1]

pytestmark = [
    pytest.mark.release_control_opslag,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


def _published_view(sql: str) -> str:
    return sql.split("CREATE OR REPLACE VIEW published_knowledge_objects AS", 1)[1].strip()


def _normalized(sql: str) -> str:
    return " ".join(sql.split())


def test_postgres_schema_and_migration_use_registry_as_only_serving_gate() -> None:
    schema = (ROOT / "db" / "schema_v2.sql").read_text(encoding="utf-8")
    migration = (ROOT / "db" / "migrations" / "007_publication_registry_serving_authority.sql").read_text(
        encoding="utf-8"
    )

    schema_view = _published_view(schema)
    migration_view = _published_view(migration)

    assert "WHERE r.state = 'active';" in schema_view
    assert "rel.status" not in schema_view
    assert "WHERE r.state = 'active';" in migration_view
    assert "rel.status" not in migration_view
    assert _normalized(schema_view) == _normalized(migration_view)


def test_active_selection_follows_registry_even_when_release_history_disagrees(complete_postgres):
    store = PostgresCanonicalPublicationStore(complete_postgres)
    obj = publish(store)
    [row] = store.active_publication_rows()
    assert row["knowledge_object"] == obj
    assert row["publication"]["release_id"] == "release-1"

    # A historical status alone cannot hide a still-active registry entry.
    with store._connect() as con:
        con.execute("UPDATE publication_releases SET status='withdrawn' WHERE release_id='release-1'")
    assert store.active_publication_rows() == [row]


def test_withdrawal_hides_object_but_preserves_published_origin(complete_postgres):
    store = PostgresCanonicalPublicationStore(complete_postgres)
    obj = publish(store)
    origin = store.release_for_snapshot("source-1")
    assert origin["release_id"] == "release-1"
    assert [item["object_id"] for item in origin["objects"]] == [obj["object_id"]]

    store.withdraw_logical_document(
        logical_document_id="logical-1", expected_release_id="release-1",
        actor="fixture-publisher", reason="Fixture withdrawal", withdrawn_at="2026-11-02T12:00:00+00:00",
    )
    assert store.active_publication_rows() == []
    assert store.release_for_snapshot("source-1") == origin

    # A matching snapshot in a different audit event is no proof of publication.
    with store._connect() as con:
        con.execute("UPDATE audit_events SET event_type='release_requested' "
                    "WHERE entity_id='release-1' AND event_type='release_published'")
    assert store.release_for_snapshot("source-1") is None
